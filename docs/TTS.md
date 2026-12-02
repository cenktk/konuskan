# TTS choice (2026-11-21)

Researched by a subagent (read-only); nothing below is benchmarked on the M4 yet.

| Option | License | Notes |
|---|---|---|
| macOS `say -v Yelda` | system | Installed and verified on the dev Mac. Writes WAV via `-o --data-format=LEI16@22050`. macOS only. Was the MVP default; now the fallback. |
| `ema-lightning` (PyPI, Canberk Aslan) | Apache-2.0 code + weights | Turkish-only neural TTS, `EMA().say()` / `stream()`, 48 kHz, needs PyTorch. Single author. **Optional backend `ema`.** |
| Okur ONNX (`ahakan/okur-tts`) | Apache-2.0 / CC BY 4.0 | 9.8M params, ONNX CPU, author reports fast on M4. No verified Python API yet. Candidate for Windows. |
| Piper `tr_TR-dfki-medium` | voice CC BY-NC-SA, runtime GPL-3 | Non-commercial voice; the two other Turkish voices were removed upstream. Not used. |
| MMS-TTS-tur, XTTS-v2 | NC / CPML | Not used (licenses). |

Note: `balbal` is a Turkish **STT** package, not TTS (the PRD lists it under TTS).

Backend order with `tts: "auto"`: `pocket` (Pocket TTS Turkish, chosen after this table: DECISIONS 27-28), then `ema` if installed, then `say` on macOS, else text-only.

## English words (2026-11-26, DECISIONS 42)

Pocket TTS Turkish reads English words inside Turkish speech the Turkish way. `engine/konuskan/english.py` maps known words
to Turkish-letter spellings before synthesis. To add a word: write two or three candidate spellings, speak each with Pocket,
transcribe with Whisper `language="en"` and keep the first one heard as the word. Whisper makes up words for short single
words ("Thank you."), so treat a miss as a hint, not a verdict, and listen to the result.
Measured on 18 words: separate synthesis of the English word gave 8 right, inside the Turkish sentence 6, so word cutting
was not used. Not tried: the gated Kyutai English model with a custom reference voice (needs a Hugging Face login),
a macOS English voice for the words.
