"""Mic capture, streaming Silero VAD, end-of-turn detection, interruptible playback."""
import asyncio
import os
import queue
import threading
import time

import numpy as np
import sounddevice as sd  # imported once here: a lazy import inside play could swallow an early stop()

SR = 16000
CHUNK = 512  # Silero v6 window at 16 kHz (32 ms)


class StreamingVAD:
    """Stateful Silero VAD: one 512-sample chunk in, speech probability out.
    Reuses the ONNX model that ships inside faster-whisper (no extra download)."""

    def __init__(self):
        import onnxruntime
        from faster_whisper.utils import get_assets_path

        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self.session = onnxruntime.InferenceSession(
            os.path.join(get_assets_path(), "silero_vad_v6.onnx"),
            providers=["CPUExecutionProvider"], sess_options=opts)
        self.reset()

    def reset(self):
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.ctx = np.zeros(64, dtype=np.float32)

    def __call__(self, chunk: np.ndarray) -> float:
        x = np.concatenate([self.ctx, chunk.astype(np.float32)])[None, :]
        out, self.h, self.c = self.session.run(None, {"input": x, "h": self.h, "c": self.c})
        self.ctx = chunk[-64:].astype(np.float32)
        return float(out.reshape(-1)[0])


class Endpointer:
    """Turns a stream of (chunk, prob) into utterances.
    start: >= start_ms of speech; end: >= silence_ms of non-speech after that."""

    def __init__(self, silence_ms=700, start_ms=96, threshold=0.5, preroll_ms=256, max_s=30):
        ms = CHUNK * 1000 / SR
        self.start_n = max(1, round(start_ms / ms))
        self.end_n = max(1, round(silence_ms / ms))
        self.pre_n = round(preroll_ms / ms)
        self.max_n = round(max_s * 1000 / ms)
        self.th = threshold
        self.reset()

    def reset(self):
        self.buf, self.pre, self.active, self.speech_run, self.silence_run = [], [], False, 0, 0

    def push(self, chunk: np.ndarray, prob: float):
        """Returns ("start", None), ("end", audio) or (None, None)."""
        speech = prob >= self.th
        if not self.active:
            self.pre = (self.pre + [chunk])[-(self.pre_n + self.start_n):]
            self.speech_run = self.speech_run + 1 if speech else 0
            if self.speech_run >= self.start_n:
                self.active, self.buf, self.silence_run = True, list(self.pre), 0
                self.started = time.monotonic()
                return "start", None
            return None, None
        self.buf.append(chunk)
        self.silence_run = 0 if speech else self.silence_run + 1
        if self.silence_run >= self.end_n or len(self.buf) >= self.max_n:
            audio = np.concatenate(self.buf)
            self.reset()
            self.last_start = self.started  # a voice answer may only answer a card that was open by then
            return "end", audio
        return None, None


class Mic:
    """sounddevice input -> asyncio.Queue of float32 chunks. Flags silent-zero input (no mic permission)."""

    def __init__(self, loop: asyncio.AbstractEventLoop, device=None):
        self.loop, self.device = loop, device
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=400)
        self.stream = None
        self.zero_chunks = 0

    def _cb(self, indata, frames, time_info, status):
        chunk = indata[:, 0].copy()
        self.zero_chunks = self.zero_chunks + 1 if not chunk.any() else 0
        self.loop.call_soon_threadsafe(self._put, chunk)

    def _put(self, chunk):
        if self.queue.full():
            self.queue.get_nowait()  # drop oldest rather than block the audio thread
        self.queue.put_nowait(chunk)

    def start(self):
        self.stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32",
                                     blocksize=CHUNK, callback=self._cb, device=self.device)
        self.stream.start()

    def stop(self):
        if self.stream:
            self.stream.stop(); self.stream.close(); self.stream = None

    def drain(self):
        while not self.queue.empty():
            self.queue.get_nowait()

    @property
    def looks_blocked(self) -> bool:
        # ~2 s of exact zeros: macOS returns silence when mic permission is missing
        return self.zero_chunks > 2 * SR // CHUNK


class Player:
    """Plays float32 mono audio; stop() cuts playback at once (barge-in)."""

    def __init__(self):
        self._stop = threading.Event()

    def play_blocking(self, audio: np.ndarray, sr: int):
        self._stop.clear()
        pos = 0
        block = sr // 20

        def cb(outdata, frames, t, status):
            nonlocal pos
            if self._stop.is_set():
                outdata[:] = 0
                raise sd.CallbackStop
            part = audio[pos:pos + frames]
            outdata[:len(part), 0] = part
            outdata[len(part):, 0] = 0
            pos += frames
            if pos >= len(audio):
                raise sd.CallbackStop

        done = threading.Event()
        with sd.OutputStream(samplerate=sr, channels=1, dtype="float32", blocksize=block,
                             callback=cb, finished_callback=done.set):
            done.wait()

    def play_stream(self, chunks, sr: int):
        """Plays float32 chunks from an iterator while it is still producing them (first audio after one chunk)."""
        self._stop.clear()
        q: queue.Queue = queue.Queue()

        def feed():
            try:
                for c in chunks:
                    if self._stop.is_set():
                        break
                    q.put(c)
            finally:
                if hasattr(chunks, "close"):
                    chunks.close()  # releases the TTS lock at once after a barge-in
                q.put(None)

        threading.Thread(target=feed, daemon=True).start()
        buf, ended = np.zeros(0, np.float32), False

        def cb(outdata, frames, t, status):
            nonlocal buf, ended
            if self._stop.is_set():
                outdata[:] = 0
                raise sd.CallbackStop
            while len(buf) < frames and not ended:
                try:
                    c = q.get_nowait()
                except queue.Empty:
                    break  # generator behind: play silence for this block
                if c is None:
                    ended = True
                else:
                    buf = np.concatenate([buf, c])
            n = min(frames, len(buf))
            outdata[:n, 0] = buf[:n]
            outdata[n:, 0] = 0
            buf = buf[n:]
            if ended and not len(buf):
                raise sd.CallbackStop

        done = threading.Event()
        with sd.OutputStream(samplerate=sr, channels=1, dtype="float32", blocksize=sr // 20,
                             callback=cb, finished_callback=done.set):
            done.wait()

    def stop(self):
        self._stop.set()
