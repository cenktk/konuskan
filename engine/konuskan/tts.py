"""Local TTS backends. synth(text) -> (float32 mono audio, sample_rate). None backend = text only."""
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path

import numpy as np

from .english import respell


class SayTTS:
    """macOS built-in speech (local, no download)."""
    name = "say"

    def __init__(self, voice="Yelda"):
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
        if not re.search(rf"^{re.escape(voice)}\s", out, re.M):
            raise RuntimeError(f"macOS voice '{voice}' is not installed (System Settings > Accessibility > Spoken Content)")
        self.voice = voice

    def synth(self, text: str):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "o.wav"
            subprocess.run(["say", "-v", self.voice, "-o", str(p), "--file-format=WAVE",
                            "--data-format=LEI16@22050", text], check=True, timeout=60)
            with wave.open(str(p)) as w:
                pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
                return pcm.astype(np.float32) / 32768.0, w.getframerate()


class EmaTTS:
    """ema-lightning neural Turkish TTS (optional: `uv pip install ema-lightning`)."""
    name = "ema"

    def __init__(self):
        from ema_lightning import EMA
        self.tts = EMA()

    def synth(self, text: str):
        s = self.tts.say(text)
        return np.asarray(s.audio, dtype=np.float32).reshape(-1), int(s.sample_rate)


# Shipped reference voices: VCTK via kyutai/tts-voices, CC BY 4.0 (credit: CSTR, University of Edinburgh).
# Fetched on first use, not stored in the repo.
POCKET_VOICES = {
    "anna": "hf://kyutai/tts-voices/vctk/p228_023_enhanced.wav",     # female
    "eve": "hf://kyutai/tts-voices/vctk/p361_023_enhanced.wav",      # female
    "fantine": "hf://kyutai/tts-voices/vctk/p244_023_enhanced.wav",  # female
    "charles": "hf://kyutai/tts-voices/vctk/p254_023_enhanced.wav",  # male
}


class Prefetch:
    """Runs a chunk generator in its own thread from creation, so sentence n+1 is made while sentence n
    still plays (no gap at sentence joins). close(), or dropping the object, stops it between chunks."""

    def __init__(self, gen):
        self.q, self.stop = queue.Queue(), threading.Event()
        threading.Thread(target=self._run, args=(gen,), daemon=True).start()

    def _run(self, gen):
        try:
            for c in gen:
                if self.stop.is_set():
                    break
                self.q.put(c)
        except Exception as e:  # noqa: BLE001 - re-raised in the consumer
            self.q.put(e)
        finally:
            gen.close()  # leaves the generator's `with lock` at once
            self.q.put(None)

    def __iter__(self):
        return self

    def __next__(self):
        c = self.q.get()
        if c is None:
            self.q.put(None)
            raise StopIteration
        if isinstance(c, Exception):
            raise c
        return c

    def close(self):
        self.stop.set()

    __del__ = close  # a sentence dropped by a cancelled turn must not keep the TTS lock busy


class PocketTTS:
    """Pocket TTS Turkish with a zero-shot reference voice (DECISIONS 27, 28).
    Config `pocket_voice`: a POCKET_VOICES name, or "auto" = <data dir>/voice/ref.wav (16-bit PCM,
    the owner's own voice, never committed) if present, else "anna".
    The model loads in a background thread so the engine's first stdout line is not delayed;
    synth waits for it. Any Pocket failure speaks the sentence with `say` instead."""
    name = "pocket"
    REPO = "kaanhgunay/pocket-tts-tr"
    # shortcut: one model per process, so a pocket_voice change applies after an engine restart
    # (a character's voice switches live through use())
    _shared = None

    def __new__(cls, fallback=None):
        if cls._shared is None:
            from .store import Store
            ref = cls.ref_for(Store().config["pocket_voice"])  # before importing torch: a bad name falls back at once
            self = super().__new__(cls)
            self.ref, self.err, self.ready, self.states = ref, None, threading.Event(), {}
            self.lock = threading.Lock()  # generate_audio is not thread-safe; a barged-in synth may still run
            threading.Thread(target=self._load, daemon=True).start()
            cls._shared = self
        cls._shared.fallback = fallback
        return cls._shared

    def __init__(self, fallback=None):
        pass

    @staticmethod
    def ref_for(choice: str):
        from .store import data_dir
        if choice == "auto":
            local = data_dir() / "voice" / "ref.wav"
            return local if local.exists() else POCKET_VOICES["anna"]
        if choice in POCKET_VOICES:
            return POCKET_VOICES[choice]
        raise RuntimeError(f"unknown pocket_voice '{choice}' (use auto or {', '.join(POCKET_VOICES)})")

    def use(self, choice: str | None):
        """Switch the reference voice (a character's; None = config pocket_voice). The model stays loaded;
        each voice state is computed once. Blocks, so call it off the event loop."""
        ref = self.ref if choice is None else self.ref_for(choice)
        self.ready.wait()
        if self.err:
            return
        with self.lock:
            if ref not in self.states:
                self.states[ref] = self.model.get_state_for_audio_prompt(ref, truncate=True)
            self.state = self.states[ref]

    def _load(self):
        try:
            from huggingface_hub import hf_hub_download
            from pocket_tts import TTSModel
            # the repo's config pins a revision tag that does not exist; use a copy without it
            cfg = Path(hf_hub_download(self.REPO, "config.yaml")).read_text().replace("@v0.1-base", "")
            from .store import data_dir
            local = data_dir() / "models" / "pocket-tts-tr.yaml"
            local.parent.mkdir(exist_ok=True)
            local.write_text(cfg)
            self.model = TTSModel.load_model(config=local)
            self.state = self.states[self.ref] = self.model.get_state_for_audio_prompt(self.ref, truncate=True)
            self.model.generate_audio(self.state, "Merhaba.")  # warm-up: the first real sentence is not slower
        except Exception as e:  # noqa: BLE001 - reported once, then every synth falls back
            self.err = e
        finally:
            self.ready.set()

    @property
    def sr(self):
        self.ready.wait()
        return self.model.sample_rate if not self.err else 24000

    def stream(self, text: str):
        """Float32 chunks (80 ms each), made from the moment of the call; the first is ready in ~0.1 s on M4."""
        return Prefetch(self._chunks(text))

    def _chunks(self, text: str):
        """Fails over to the fallback voice only before the first chunk, resampled to keep one stream rate."""
        self.ready.wait()
        sent = False
        try:
            if self.err:
                raise self.err
            with self.lock:
                for c in self.model.generate_audio_stream(self.state, text):
                    sent = True
                    yield c.numpy().astype(np.float32).reshape(-1)
        except Exception:
            if sent or not self.fallback:
                raise
            a, fsr = self.fallback.synth(text)
            n = int(len(a) * self.sr / fsr)
            yield np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)

    def synth(self, text: str):
        self.ready.wait()
        try:
            if self.err:
                raise self.err
            with self.lock:
                a = self.model.generate_audio(self.state, text)
            return a.numpy().astype(np.float32).reshape(-1), self.model.sample_rate
        except Exception:
            if not self.fallback:
                raise
            return self.fallback.synth(text)


class SilentTTS:
    """Plays silence of speech-like length; for tests and quiet debugging."""
    name = "silent"

    def synth(self, text: str):
        return np.zeros(int(22050 * max(0.5, len(text) / 15)), np.float32), 22050


def make_tts(kind: str = "auto", voice: str = "Yelda"):
    """Returns (backend or None, note). Never raises: missing TTS degrades to text-only (PRD 6.4)."""
    if kind == "silent":
        return SilentTTS(), "silent"
    errors = []
    order = {"auto": ["pocket", "ema", "say"], "pocket": ["pocket", "say"], "ema": ["ema"], "say": ["say"],
             "none": []}.get(kind, ["say"])
    for k in order:
        try:
            if k == "pocket":
                try:
                    fallback = SayTTS(voice) if sys.platform == "darwin" and shutil.which("say") else None
                except Exception:  # noqa: BLE001 - Pocket still works without a fallback voice
                    fallback = None
                return PocketTTS(fallback), "pocket"
            if k == "ema":
                return EmaTTS(), "ema"
            if k == "say" and sys.platform == "darwin" and shutil.which("say"):
                return SayTTS(voice), "say"
        except Exception as e:  # noqa: BLE001 - any backend failure means try the next one
            errors.append(f"{k}: {e}")
    return None, "; ".join(errors) or "no TTS backend"


_MD = re.compile(r"```.*?```|`[^`]*`|[*_#>|]+|\[([^\]]*)\]\([^)]*\)", re.S)


def speakable(text: str) -> str:
    """Strip markdown so the voice does not read symbols; keep link text. Digits become Turkish words:
    Pocket TTS stops at a digit ("deneme 4 ..." was spoken as "Deneme")."""
    text = respell(_MD.sub(lambda m: m.group(1) or " ", text))
    if any(c.isdigit() for c in text):  # only digit sentences: the normalizer also respells capitals and apostrophes
        try:
            from .clarvia import rules
            text = rules.normalize(text)
        except Exception:  # noqa: BLE001 - vendored code must never silence a reply; speak the text as it was
            pass
        else:
            text = text.replace(rules.SPELL_OPEN, " ").replace(rules.SPELL_CLOSE, " ").replace(rules.ROOT, "")
    return re.sub(r"\s+", " ", text).strip()


class SentenceSplitter:
    """Feeds streamed text deltas, yields whole sentences as soon as they end (low first-word latency)."""
    # "1. adım" is an ordinal, not a sentence end: a dot after a digit ends a sentence only before a non-lowercase word
    _DOT = r"(?:\.(?<!\d\.)|\.(?=\s+[^\sa-zçğıöşü]))"
    _END = re.compile(r"(.+?(?:[!?…:;]|" + _DOT + r")(?=\s)|.+?\n)", re.S)
    _FIRST = re.compile(r"(.+?(?:[!?…:;,]|" + _DOT + r")(?=\s)|.+?\n)", re.S)  # first piece may end at a comma: voice starts sooner

    def __init__(self, min_len=12):
        self.buf, self.min_len, self.in_code, self.started = "", min_len, False, False

    def feed(self, delta: str):
        self.buf += delta
        out = []
        while True:
            end = self._END if self.started else self._FIRST
            m = end.match(self.buf)
            if not m:
                break
            piece = m.group(1)
            if len(piece.strip()) < self.min_len and not piece.endswith("\n"):
                # too short (e.g. "Dr."), wait for more unless it is the only thing left
                nxt = end.match(self.buf, m.end())
                if not nxt:
                    break
                piece = self.buf[:nxt.end()]
            self.buf = self.buf[len(piece):]
            if piece.count("```") % 2:
                self.in_code = not self.in_code
                continue
            if not self.in_code:
                s = speakable(piece)
                if s:
                    out.append(s)
                    self.started = True
        return out

    def flush(self):
        s = "" if self.in_code else speakable(self.buf)
        self.buf = ""
        return [s] if s else []
