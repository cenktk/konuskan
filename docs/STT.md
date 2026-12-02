# STT choice: Whisper small vs balbal (2026-11-22)

Question: speech is misheard in conversation. Is it the mic or the model?

## Test

6 Turkish sentences made with `say -v Yelda` (16 kHz), each also with white noise at 10 dB SNR
to stand in for a poor mic: 12 clips. Same clips for every model. Whisper ran with Konuskan's
settings (`small`, int8, CPU, beam 1, language tr). balbal 0.6.9 ran on CPU (onnxruntime).
Scripts and clips were in the session scratchpad (not kept).

Sentences: "Ama ben bunları istemedim ki, listeyi sıfırdan yazalım." / "Toplantıyı bitir ve
notları kaydet." / "Konuşkan, yarın sabah dokuzda bana hatırlat." / "Bu dosyayı commit et ve
pull request aç." / "Sonnet beş nokta beş modelini varsayılan yap." / "Mikrofon kalitesiz
olduğu için yanlış anlaşılma oluyor mu?"

## Result (sentences fully right, digits for numbers accepted)

| Model | Clean | Noisy | Time per clip | Download |
|---|---|---|---|---|
| Whisper `small` | 4/6 | 0/6, most clips garbled | ~1 s | ~460 MB |
| balbal-v2 (45M) | 3/6 | 2/6, errors stay small | 0.02-0.03 s | ~590 MB |
| balbal-v2-manas (313M) | 4/6 (5/6 with hotwords) | 2/6, errors stay small | 0.05-0.08 s | ~1.1 GB |

- Whisper falls apart with noise ("şoflantıyı bir sirde noktaları kaybettik"); balbal keeps the
  sentence and misses one or two words ("bitirme notları kaydet", "Arma ben ...").
- English terms break in all models ("commit et ve pull request aç"). balbal `hotwords` fixed
  "Sonnet" on clean audio, not "commit"/"pull request".
- balbal is 12-40x faster per clip on M4 CPU.

## Real mic (owner, 2026-11-22)

The owner read the same 6 sentences into the default input, a **Konftel Cam10** webcam mic
(90 s, 16 kHz, peak 0.40). Split at pauses; sentences 1-3 came out as one clip because the pauses
were short. Speakers were not playing, so echo is not covered.

| Sentence | Whisper `small` | balbal-v2 | balbal-v2-manas |
|---|---|---|---|
| 1-3 | right except "0'dan" for "sıfırdan" | right | right |
| commit et ve pull request aç | "komitet ve pu request aç" | "committed the pool, request" | right |
| Sonnet beş nokta beş modelini varsayılan yap | "Sonet 5.5 modeli varsa yapan" | "modeli" for "modelini" | "modeli" for "modelini" |
| Mikrofon kalitesiz ... | right | right | "anlaşma" for "anlaşılma" |

- With the owner's mic in a quiet room all three get the plain Turkish sentences; the webcam mic
  is not the main problem there. The gap is mixed Turkish/English and fast speech, where
  balbal-v2-manas was best.
- Not tested: speech while the app is talking (echo from the speakers), room noise, a headset.
  Misheard turns in the log happened during conversation, so echo is still a suspect.
- Whisper times from this run are not valid (the timer stopped before decoding).

## Echo test (2026-11-24, paused)

The owner read the 6 sentences into the Konftel Cam10 while the Mac mini speaker looped an 18.7 s
reply in the app's own voice (Pocket TTS, `voice/ref.wav`), at the owner's usual volume. One clip per
sentence, Enter to start and stop. The clips are private recordings and are not part of the repository.

| Model | Mean WER | What came out |
|---|---|---|
| Whisper `small` | 317% | mostly the app's reply; clip 4 was a hallucinated number list |
| balbal-v2-manas | 295% | almost word for word the app's reply |

- In every clip both models wrote the speaker's sentence, not the owner's. The app's own voice
  reached the mic louder than the owner. So when the mic is open during playback, echo alone can
  explain misheard turns, whatever the model.
- Not checked: how loud the owner spoke compared to the speaker (no level split), and whether the
  app keeps the mic shut during playback in every mode. Rounds with the iPhone mic and a quiet
  Konftel were not recorded: the owner paused the test until a new mic arrives.
- `large-v3-turbo` was not run (download not approved).

## Limits

- The first table is synthetic voice and synthetic noise; the owner's mic run is under "Real mic" above.
- 12 clips; no WER over a real set. Model-card numbers (FLEURS tr 4.06% WER, Mu-Bench tr 8.2%)
  were not reproduced.

## License (balbal)

Code Apache 2.0. Weights: balbal Community License 1.1. Non-commercial use is free; commercial
use is free only below US$1M revenue, 25 people and US$250k outside funding, and a speech
product must show "Powered by balbal" (linked to github.com/erayyap/balbal) and credit the model.
Konuskan is MIT; adding balbal means README and in-app attribution, and the weights stay a
first-run download (not in the repo).

## Decision

balbal was added as an STT option; Whisper `small` stays the default and the fallback (DECISIONS 34).
