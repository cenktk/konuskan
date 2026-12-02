"""Local speech-to-text on CPU: faster-whisper, or balbal for Turkish (DECISIONS 34)."""
import sys
import threading

import numpy as np


def backend(name: str, language: str) -> str:
    """Which engine a stt_model value runs on. balbal-v2 knows only Turkish, so English goes to Whisper."""
    if not name.startswith("balbal"):
        return "whisper"
    if name == "balbal-v2" and language != "tr":
        return "whisper"
    return "balbal"


class STT:
    def __init__(self, size="small", language="tr", models_dir=None):
        self.language = None if language == "auto" else language
        self.note = None  # shown to the user when the chosen model could not run
        if backend(size, language) == "balbal":
            try:
                import balbal
                self.balbal = balbal.load(size, cache_dir=models_dir)
                self.lock = threading.Lock()  # one balbal instance must not run in two threads at once
                return
            except Exception as e:  # noqa: BLE001
                print(f"balbal '{size}' failed ({e}); using Whisper small", file=sys.stderr)
                self.note = f"{size} yüklenemedi ({e}); Whisper small kullanılıyor."
        if size.startswith("balbal"):
            self.note = self.note or f"{size} yalnız Türkçe tanır; bu dilde Whisper small kullanılıyor."
            size = "small"
        from faster_whisper import WhisperModel
        # int8 on CPU: the fastest faster-whisper path on Apple Silicon without GPU
        self.model = WhisperModel(size, device="cpu", compute_type="int8", download_root=models_dir)

    def transcribe(self, audio: np.ndarray) -> str:
        if hasattr(self, "balbal"):
            with self.lock:
                r = self.balbal.transcribe(np.ascontiguousarray(audio, dtype=np.float32), 16000)
            return "" if r.get("no_speech") else r["text"].strip()
        segments, _info = self.model.transcribe(
            audio.astype(np.float32), language=self.language, beam_size=1,
            condition_on_previous_text=False, vad_filter=False)
        return " ".join(s.text.strip() for s in segments).strip()
