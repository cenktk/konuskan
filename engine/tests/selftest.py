"""Self-check without a microphone. Run: KONUSKAN_HOME=<test dir> uv run python tests/selftest.py [--fast]
--fast skips the parts that call Claude (costs a few turns of the user's subscription)."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from konuskan.audio import CHUNK, SR, Endpointer, StreamingVAD  # noqa: E402
from konuskan.tts import SentenceSplitter, speakable  # noqa: E402

assert os.environ.get("KONUSKAN_HOME"), "set KONUSKAN_HOME to a throwaway test dir"
FAST = "--fast" in sys.argv
SENT = "Merhaba, yarın sabah saat dokuzda toplantımız var."


if "Yelda" not in subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout:
    sys.exit("selftest needs the macOS Turkish voice Yelda: System Settings > Accessibility > Spoken Content "
             "> System Voice > Manage Voices > Turkish")


def say_wav(text) -> np.ndarray:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.wav"
        subprocess.run(["say", "-v", "Yelda", "-o", str(p), "--file-format=WAVE", "--data-format=LEI16@16000", text], check=True)
        with wave.open(str(p)) as w:
            assert w.getframerate() == SR
            return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{info}]" if info else ""))
    if not cond:
        check.failed += 1


check.failed = 0

# 1. sentence splitter + markdown stripping
sp = SentenceSplitter()
out = []
for piece in ["Tamam. Dosyayı **notlar", ".txt** olarak kaydettim! Başka", " bir isteğin var mı?"]:
    out += sp.feed(piece)
out += sp.flush()
check("splitter yields sentences in order", out == ["Tamam. Dosyayı notlar.txt olarak kaydettim!", "Başka bir isteğin var mı?"], out)
sp3 = SentenceSplitter()
first = sp3.feed("Bugün hava çok güzel, dışarı çıkıp yürüyebilirsin, bence iyi gelir. Sonra")
check("splitter ends only the first piece at a comma", first == ["Bugün hava çok güzel,", "dışarı çıkıp yürüyebilirsin, bence iyi gelir."], first)
check("English words are respelled in Turkish letters for speech, suffixes and plurals kept, other words untouched",
      speakable("Pull request'i açtım, Meeting yarın, dashboard'a bak. Deploy ve meetings.")
      == "pul rikvesti açtım, miting yarın, deşborda bak. diploy ve mitings." and speakable("Yarın toplantımız var.") == "Yarın toplantımız var.",
      speakable("Pull request'i açtım, Meeting yarın, dashboard'a bak. Deploy ve meetings."))
check("speakable strips code and links", speakable("Bak `x=1` ve [site](http://a.b)") == "Bak ve site")
sp4 = SentenceSplitter()
nums = []
for piece in ["Deneme 4 tamam. Toplantı saat 14", ":30'da, bütçe 1.250,50 TL. Sonra GitHub'a 1. adımı", " yazdım."]:
    nums += sp4.feed(piece)
nums += sp4.flush()
joined = " ".join(nums)
check("digits are spoken as Turkish words (Pocket TTS stops at a digit)",
      not any(c.isdigit() or "" <= c <= "" for c in joined)
      and all(w in joined for w in ("dört tamam", "on dört otuzda", "bin iki yüz elli lira elli kuruş", "birinci", "githaba")),
      nums)
sp2 = SentenceSplitter()
code = sp2.feed("İşte kod:\n```\nprint(1)\n```\nBitti, çalıştırabilirsin.\n")
check("splitter skips fenced code", all("print" not in s for s in code), code)

# 1b. usage store: per-turn tokens summed for today, last rate kept per window, both survive a reload
from konuskan.store import Store
ust = Store(Path(tempfile.mkdtemp()))
ust.log_usage({"input_tokens": 2, "cache_creation_input_tokens": 10, "cache_read_input_tokens": 100, "output_tokens": 3})
ust.log_usage({"input_tokens": 4, "output_tokens": 5})
ust.save_rate({"type": "five_hour", "status": "allowed", "resets_at": 1})
ust.save_rate({"type": "five_hour", "status": "rejected", "resets_at": 2})
ust2 = Store(ust.root)
check("usage totals and rate survive reload",
      ust2.usage_today() == {"turns": 2, "in": 16, "cache": 100, "out": 8}
      and ust2.rates()["five_hour"]["status"] == "rejected", (ust2.usage_today(), ust2.rates()))
ust.log_usage({"input_tokens": 1, "output_tokens": 1}, char="ayse", session="s1")
wk = ust.usage_week("s1")
check("usage week sums new tokens per day, character and session",
      len(wk["days"]) == 7 and wk["days"][-1]["new"] == 26 and wk["chars"] == {"": 24, "ayse": 2} and wk["session"] == 2, wk)

# 2. endpointer on synthetic probabilities
ep = Endpointer(silence_ms=320)
events = []
for p in [0.0] * 10 + [0.9] * 20 + [0.0] * 15:
    ev, audio = ep.push(np.ones(CHUNK, np.float32), p)
    if ev:
        events.append((ev, None if audio is None else len(audio)))
check("endpointer start then end", [e for e, _ in events] == ["start", "end"], events)

# 3. VAD + endpointer on real Turkish speech (macOS say), padded with silence
speech = say_wav(SENT)
sig = np.concatenate([np.zeros(SR // 2, np.float32), speech, np.zeros(SR, np.float32)])
vad, ep = StreamingVAD(), Endpointer(silence_ms=700)
utter = None
probs = []
for i in range(0, len(sig) - CHUNK + 1, CHUNK):
    ch = sig[i:i + CHUNK]
    p = vad(ch)
    probs.append(p)
    ev, audio = ep.push(ch, p)
    if ev == "end":
        utter = audio
check("VAD finds speech", max(probs) > 0.8, f"max p={max(probs):.2f}")
check("endpointer cuts one utterance", utter is not None and len(utter) > 0.6 * len(speech),
      None if utter is None else f"{len(utter) / SR:.2f}s of {len(speech) / SR:.2f}s")

# 4. STT on that utterance
from konuskan.stt import STT  # noqa: E402

t = time.time()
stt = STT("small", "tr", str(Path(os.environ["KONUSKAN_HOME"]) / "models"))
load_s = time.time() - t
t = time.time()
text = stt.transcribe(utter if utter is not None else speech)
low = text.lower()
check("STT Turkish keywords", "toplantı" in low and ("dokuz" in low or "9" in low), f"'{text}' load {load_s:.1f}s stt {time.time() - t:.2f}s")

# balbal dispatch and fallback, without downloading a balbal model (DECISIONS 34)
import balbal  # noqa: E402
from konuskan.stt import backend  # noqa: E402

check("stt_model picks the backend; balbal-v2 sends English to Whisper",
      [backend("small", "tr"), backend("balbal-v2-manas", "en"), backend("balbal-v2", "tr"), backend("balbal-v2", "en")]
      == ["whisper", "balbal", "balbal", "whisper"])
class FakeBalbal:  # records what the engine hands to balbal
    def transcribe(self, audio, rate):
        self.got = (audio.dtype, rate)
        return {"text": " merhaba ", "no_speech": audio.max() == 0}


real_load = balbal.load
try:
    balbal.load = lambda name, cache_dir=None: FakeBalbal()
    bs = STT("balbal-v2-manas", "tr", "/nowhere")
    check("balbal path: float32 at 16 kHz, text stripped, no_speech gives empty text",
          bs.transcribe(np.ones(1600, np.int16)) == "merhaba" and bs.balbal.got == (np.float32, 16000)
          and bs.transcribe(np.zeros(1600, np.float32)) == "")
    balbal.load = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no model"))
    fb = STT("balbal-v2-manas", "tr", str(Path(os.environ["KONUSKAN_HOME"]) / "models"))
finally:
    balbal.load = real_load
check("a balbal load error falls back to Whisper small and says so", not hasattr(fb, "balbal") and fb.note
      and "toplantı" in fb.transcribe(utter if utter is not None else speech).lower())
sys.modules["balbal"] = None  # import balbal now raises ImportError, as on a machine without the package
try:
    ni = STT("balbal-v2-manas", "tr", str(Path(os.environ["KONUSKAN_HOME"]) / "models"))
finally:
    sys.modules["balbal"] = balbal
check("without the balbal package STT runs Whisper small", hasattr(ni, "model") and ni.note)

# 5. the real TTS backend and the player (silent buffer, so nothing is heard)
import threading  # noqa: E402

from konuskan.audio import Player  # noqa: E402
from konuskan.tts import SayTTS  # noqa: E402

t = time.time()
a, sr = SayTTS("Yelda").synth("Merhaba, size nasıl yardımcı olabilirim?")
check("SayTTS synthesizes audio", sr == 22050 and len(a) > sr and np.abs(a).max() > 0.05, f"{len(a) / sr:.1f}s audio in {time.time() - t:.2f}s")
from konuskan.store import Store  # noqa: E402
from konuskan.tts import POCKET_VOICES, make_tts  # noqa: E402

Store().set("pocket_voice", "nope")
tts, note = make_tts("pocket")
check("pocket with an unknown voice falls back to say", note == "say", note)
Store().set("pocket_voice", "auto")
from pocket_tts.data.audio import audio_read  # noqa: E402
from pocket_tts.utils.utils import download_if_necessary  # noqa: E402

for name, url in POCKET_VOICES.items():
    try:  # the wav reader without soundfile only takes 16-bit PCM
        w, wsr = audio_read(download_if_necessary(url))
        check(f"shipped voice {name} is readable", w.shape[-1] > wsr, f"{w.shape[-1] / wsr:.1f}s at {wsr} Hz")
    except Exception as e:  # noqa: BLE001
        check(f"shipped voice {name} is readable", False, str(e))
from types import SimpleNamespace  # noqa: E402

from konuskan.server import Engine  # noqa: E402

bad, got = SimpleNamespace(ready=threading.Event(), err=RuntimeError("no model"), fallback=None), []
bad.ready.set()
eng = SimpleNamespace(tts=bad, tts_note="pocket", error=lambda code, msg: got.append((code, msg)))
asyncio.run(Engine.check_tts(eng))
check("a failed Pocket load is reported", [c for c, _ in got] == ["tts"] and "no model" in eng.tts_problem, str(got))

async def _stuck_ptt():
    q = asyncio.Queue()
    q.put_nowait(np.zeros(CHUNK, np.float32))
    fake = SimpleNamespace(mic=SimpleNamespace(queue=q, looks_blocked=False), ptt_down=True, ptt_buf=[1],
                           ptt_since=time.monotonic() - 61, listening=False, after_speech=lambda: None)
    try:
        await asyncio.wait_for(Engine.listen_loop(fake), 0.2)
    except asyncio.TimeoutError:
        pass
    return fake


_f = asyncio.run(_stuck_ptt())
check("a push-to-talk press with no release is dropped after 60 s", not _f.ptt_down and _f.ptt_buf == [])
real_ref = Path.home() / "Library/Application Support/Konuskan/voice/ref.wav"
if real_ref.exists():
    (Path(os.environ["KONUSKAN_HOME"]) / "voice").mkdir(exist_ok=True)
    (Path(os.environ["KONUSKAN_HOME"]) / "voice/ref.wav").write_bytes(real_ref.read_bytes())
    t = time.time()
    tts, note = make_tts("pocket")
    tts.ready.wait()
    load_s, t = time.time() - t, time.time()
    a, sr = tts.synth(SENT)
    syn_s = time.time() - t
    check("PocketTTS synthesizes audio", note == "pocket" and tts.err is None and sr == 24000 and len(a) > sr
          and np.abs(a).max() > 0.05, f"err={tts.err} load {load_s:.1f}s, {len(a) / sr:.1f}s audio in {syn_s:.2f}s")
    t = time.time()
    g = tts.stream(SENT)
    first = next(g)
    first_s = time.time() - t
    total = len(first) + sum(len(c) for c in g)
    check("PocketTTS streams the first chunk fast", first_s < 0.5 and total > tts.sr,
          f"first chunk {first_s:.2f}s, {total / tts.sr:.1f}s audio")
    pl = Player()
    threading.Timer(0.3, pl.stop).start()
    t = time.time()
    pl.play_stream(iter([np.zeros(24000, np.float32)] * 5), 24000)
    check("Player.stop cuts stream playback", time.time() - t < 1.0, f"{time.time() - t:.2f}s of 5s stream")
else:
    print(f"SKIP PocketTTS (no voice reference at {real_ref})")
pl = Player()
threading.Timer(0.3, pl.stop).start()
t = time.time()
pl.play_blocking(np.zeros(22050 * 5, np.float32), 22050)
check("Player.stop cuts playback", time.time() - t < 1.0, f"{time.time() - t:.2f}s of 5s buffer")

# voice answers to an open approval card (owner asked 2026-11-22)
import asyncio as _aio  # noqa: E402
from types import SimpleNamespace as _NS  # noqa: E402
from konuskan.server import Engine  # noqa: E402


def voice(text, owner="chat", card_age=5.0, spoke_ago=1.0):
    import time as _t
    loop = _aio.new_event_loop()
    fut = loop.create_future()
    now = _t.monotonic()
    fake = _NS(pending={"p1": (owner, fut)}, opened={"p1": now - card_age}, ptt_since=0.0,
               endp=_NS(last_start=now - spoke_ago), emit=lambda ev: None, YES=Engine.YES, NO=Engine.NO, FILLER=Engine.FILLER)
    fake.voice_answer = lambda tx: Engine.voice_answer(fake, tx)
    fake.answer = lambda c, al: Engine.answer(fake, c, al)
    took = Engine.answer_by_voice(fake, text, now - spoke_ago)
    res = fut.result() if fut.done() else None
    loop.close()
    return took, res


cases = {"Onaylıyorum.": (True, True), "Evet, izin ver": (True, True), "buna izin veriyorum": (True, True),
         "Sesli onaylıyorum bunu.": (True, True), "Sesten onaylıyorum": (True, True), "İzin verme": (True, False), "Hayır.": (True, False), "evet dur": (True, False),
         "tamam devam et": (False, None), "Olur?": (False, None), "izin": (False, None),
         "evet ama önce testleri çalıştır": (False, None), "dosyayı aç": (False, None)}
got = {t: voice(t) for t in cases}
check("only an explicit short yes/no answers the open card; vague words and longer speech stay a turn",
      got == cases, str({k: v for k, v in got.items() if v != cases[k]}))
check("a background task's card is not answered by voice", voice("evet", owner="task1") == (False, None))
check("a yes said before the card appeared neither approves nor denies it",
      voice("evet", card_age=0.5, spoke_ago=2.0) == (True, None))


def heard(text, card=True, closed_ago=None, ptt=False, turns=None, wake=True):
    """handle_audio for speech that began 1 s ago: returns (turn started, card result, error codes)."""
    import time as _t
    loop = _aio.new_event_loop()
    fut = loop.create_future()
    now = _t.monotonic()
    started, errs = [], []
    fake = _NS(pending={"p1": ("chat", fut)} if card else {}, opened={"p1": now - 5}, turn_task=None,
               card_closed=0.0 if closed_ago is None else now - closed_ago,
               stt=_NS(transcribe=lambda a: text), emit=lambda ev: None, set_state=lambda *a: None,
               error=lambda code, msg, once=False: errs.append(code), YES=Engine.YES, NO=Engine.NO, FILLER=Engine.FILLER,
               WAKE=Engine.WAKE, store=_NS(config={"wake_word": wake}, character=lambda: {"name": "Ayşe"}))
    fake.wake_match = lambda tx: Engine.wake_match(fake, tx)
    fake.chat_card = lambda: Engine.chat_card(fake)
    fake.voice_answer = lambda tx: Engine.voice_answer(fake, tx)
    fake.answer = lambda c, al: Engine.answer(fake, c, al)
    fake.answer_by_voice = lambda tx, since=None: Engine.answer_by_voice(fake, tx, since)
    fake.busy = lambda: Engine.busy(fake)
    fake.after_speech = lambda: Engine.after_speech(fake)
    async def st(tx): started.append(tx)
    fake.start_turn = st
    loop.run_until_complete(Engine.handle_audio(fake, np.zeros(16000, np.float32), now - 1, ptt))
    res = fut.result() if fut.done() else None
    loop.close()
    if turns is not None:
        turns.extend(started)
    return bool(started), res, errs


check("speech that is not a yes/no keeps the open card waiting instead of denying it",
      heard("Bakıyor musun?") == (False, None, ["card_wait"]) and heard("devam et") == (False, None, ["card_wait"]))

_turns = []
for _tx in ("Hey Konuşkan, saat kaç?", "hey konuşan saat kaç", "Hay konuskan. Saat kaç?", "Fey Konuşkan, saat kaç",
            "Şey, konuşkan saat kaç", "Hey komşukan saat kaç"):
    heard(_tx, card=False, turns=_turns)
_ignored = [heard(tx, card=False) for tx in ("Saat kaç?", "Konuşkan saat kaç?", "Hey Konuşkan.", "Bugün hey konuşkan dedim",
                                                   "Hey konuşalım mı?")]
_t2 = []
heard("Hey Ayşe, saat kaç?", card=False, turns=_t2)
heard("Saat kaç?", card=False, turns=_t2, wake=False)
check("the character's name wakes it too; with wake_word off any speech starts a turn", _t2 == ["saat kaç?", "Saat kaç?"], str(_t2))
check("hands-free speech starts a turn only after the wake phrase, which is stripped; push-to-talk needs none",
      _turns == ["saat kaç?", "saat kaç", "Saat kaç?"] + ["saat kaç"] * 3
      and [r[0] for r in _ignored] == [False] * 5
      and [r[2] for r in _ignored] == [[], ["wake_miss"], ["wake_armed"], ["wake_miss"], ["wake_miss"]]
      and heard("Saat kaç?", card=False, ptt=True)[0], str((_turns, _ignored)))

def pressed():
    """push-to-talk down while a chat card is open must not cancel the turn (that denies the card)."""
    loop = _aio.new_event_loop()
    fut = loop.create_future()
    cancels, stops = [], []
    fake = _NS(pending={"p1": ("chat", fut)}, speaking=True, turn_task=_NS(done=lambda: False), ptt_since=0.0,
               player=_NS(stop=lambda: stops.append(1)), set_state=lambda *a: None)
    fake.chat_card = lambda: Engine.chat_card(fake)
    async def cancel(why): cancels.append(why)
    fake.cancel_turn = cancel
    loop.run_until_complete(Engine.on_message(fake, {"type": "ptt", "down": True}))
    loop.close()
    return cancels, stops, fut.done()


check("push-to-talk during an open card stops playback but keeps the card", pressed() == ([], [1], False))
check("a spoken yes still approves the card through handle_audio", heard("evet, onaylıyorum") == (False, True, []))
check("a yes for a card that closed while it was said starts no turn; a bare yes with no card is a turn (push-to-talk)",
      heard("evet", card=False, closed_ago=0.5, ptt=True) == (False, None, []) and heard("evet", card=False, ptt=True) == (True, None, []))

from konuskan.server import is_hallucination  # noqa: E402

check("Whisper hallucinations are dropped, real short speech is kept",
      all(map(is_hallucination, ["Altyazı M.K.", "İzlediğiniz için teşekkürler!", "Thank you.", "hmm"]))
      and not any(map(is_hallucination, ["Evet.", "Teşekkürler, dosyayı aç", "Merhaba"])))

# Claude Code notifications from other sessions (owner asked 2026-11-24)
from konuskan.server import notification_text  # noqa: E402

_home = Path("/tmp/kh")
_n = {"Stop": notification_text({"hook_event_name": "Stop", "cwd": "/Users/x/proje"}, _home),
      "perm": notification_text({"hook_event_name": "Notification", "cwd": "/Users/x/proje",
                                 "message": "Claude needs your permission to use Bash"}, _home),
      "idle": notification_text({"hook_event_name": "Notification", "cwd": "/Users/x/proje",
                                 "message": "Claude is waiting for your input"}, _home),
      "own": notification_text({"hook_event_name": "Stop", "cwd": "/tmp/kh/workspace"}, _home),
      "loop": notification_text({"hook_event_name": "Stop", "cwd": "/Users/x/proje", "stop_hook_active": True}, _home),
      "nocwd": notification_text({"hook_event_name": "Stop"}, _home)}
check("Claude Code hook events become short Turkish sentences; own, repeat and idle events stay quiet",
      _n == {"Stop": "proje oturumu işini bitirdi.", "perm": "proje oturumu izin bekliyor.", "idle": None,
             "own": None, "loop": None, "nocwd": None}, str(_n))
_names = [notification_text({"hook_event_name": "Stop", "cwd": f"/Users/x/{d}"}, _home) for d in
          ("scratch-2026-11-25-292eca", "Sesli_agent v2", "LİNKEDİN  PAYLAŞIM", "2026")]
check("folder names are spoken without digits, ids or separators",
      _names == ["scratch oturumu işini bitirdi.", "Sesli agent oturumu işini bitirdi.",
                 "LİNKEDİN PAYLAŞIM oturumu işini bitirdi.", "Bir oturumu işini bitirdi."], str(_names))

# Two notification polls before the first announcement is audible start one voice, not two overlapping ones
async def _two_polls():
    spoken = []

    async def speak_loop(q, gen):
        spoken.append(await q.get())
        await asyncio.sleep(0.05)  # synthesis + playback
        fake.speaking = False

    fake = _NS(announcements=["a oturumu işini bitirdi."], state="idle", speaking=False, tts=object(), turn_gen=0,
               speak_loop=speak_loop, set_state=lambda s: None)
    Engine.announce_tasks(fake)
    fake.announcements.append("b oturumu işini bitirdi.")
    Engine.announce_tasks(fake)  # next poll, first voice not started yet
    await asyncio.sleep(0.1)
    return spoken, fake.announcements


_spoken, _left = asyncio.run(_two_polls())
check("a second notification poll waits for the first announcement instead of speaking over it",
      _spoken == ["a oturumu işini bitirdi."] and _left == ["b oturumu işini bitirdi."], f"{_spoken} {_left}")

# Prefetch: the next sentence is made before playback asks for it; close stops it and frees the lock
from konuskan.tts import Prefetch  # noqa: E402

made, freed = [], threading.Event()


def slow(n, fail=False):
    try:
        for i in range(n):
            time.sleep(0.02)
            made.append(i)
            yield np.full(4, i, np.float32)
        if fail:
            raise RuntimeError("boom")
    finally:
        freed.set()


pf = Prefetch(slow(5))
time.sleep(0.3)
early = len(made)
check("Prefetch makes chunks before they are read, then yields all in order",
      early == 5 and [int(c[0]) for c in pf] == [0, 1, 2, 3, 4], f"{early} made before reading")
made.clear(); freed.clear()
pf = Prefetch(slow(1000))
time.sleep(0.1); pf.close()
check("Prefetch.close stops generation and runs the generator's finally", freed.wait(1) and len(made) < 50, f"{len(made)} made")
try:
    list(Prefetch(slow(2, fail=True))); err = None
except RuntimeError as e:
    err = e
check("Prefetch re-raises a generator error in the reader", str(err) == "boom")

# 6. file preview: workspace only, size cap, text only; the UI renderer escapes HTML
from types import SimpleNamespace  # noqa: E402

from konuskan.server import PREVIEW_MAX, Engine  # noqa: E402

ws_root = Store().workspace()
(ws_root / "liste.md").write_text("# Alışveriş\n- [ ] süt\n- [x] ekmek\n", encoding="utf-8")
(ws_root / "big.txt").write_text("a" * (PREVIEW_MAX + 1))
(ws_root / "bin.dat").write_bytes(b"\xff\xfe\x00\x81")
fake = SimpleNamespace(store=Store())
fe = lambda p: Engine.file_event(fake, p)  # noqa: E731
check("preview reads a workspace file", fe("liste.md").get("text", "").startswith("# Alışveriş"), str(fe("liste.md"))[:60])
check("preview reports the file size", fe("liste.md").get("size") == (ws_root / "liste.md").stat().st_size, str(fe("liste.md").get("size")))
check("preview refuses paths outside the workspace",
      fe("../config.json").get("error") == "outside" and fe("/etc/hosts").get("error") == "outside")
check("preview caps size and skips binary", fe("big.txt").get("error") == "too_big" and fe("bin.dat").get("error") == "binary")
check("preview reports a missing file", fe("yok.md").get("error") == "missing")
js = Path(__file__).resolve().parents[2] / "ui/preview.js"
node = subprocess.run(["node", "-e", js.read_text(encoding="utf-8") + """
const h = renderMarkdown("# T\\n- [ ] a\\n- [x] b\\n<script>alert(1)</script>\\n| x | y |\\n|---|---|\\n| <b>1</b> | 2 |\\n```\\n<i>c</i>\\n```");
const ok = h.includes("<h1>T</h1>") && h.includes('type="checkbox" disabled>') && h.includes("disabled checked>")
  && !h.includes("<script") && !h.includes("<b>") && !h.includes("<i>") && h.includes("<table>")
  && !renderFile("a.html", "<img src=x onerror=alert(1)>").includes("<img");
console.log(ok ? "OK" : "BAD " + h);"""], capture_output=True, text=True)
check("preview.js renders markdown and escapes HTML", node.stdout.strip() == "OK", (node.stdout + node.stderr)[:200])

# 7. a task left running by a dead engine is marked interrupted on load
from konuskan.tasks import TaskRunner  # noqa: E402

tdir = Path(os.environ["KONUSKAN_HOME"]) / "tasks"
tdir.mkdir(exist_ok=True)
(tdir / "old.json").write_text(json.dumps({"id": "old", "title": "x", "prompt": "x", "status": "running",
                                           "created": 1, "ended": None, "result": "", "files": []}))
tr = TaskRunner(Store(), None, lambda e: None, lambda o: None, lambda t: None)
check("leftover running task becomes interrupted", tr.tasks["old"]["status"] == "interrupted"
      and json.loads((tdir / "old.json").read_text())["status"] == "interrupted")
(tdir / "old.json").unlink()

# 7b. lessons (DECISIONS 41): inbox applies at once, the nightly merge rewrites lessons.md, a failure loses nothing
from konuskan.brain import build_system_prompt  # noqa: E402
from konuskan.consolidate import consolidate  # noqa: E402
from konuskan.brain import VOICE_RULES  # noqa: E402
check("voice rules: answer first, keep negations (DECISIONS 43)", "Answer first." in VOICE_RULES and "Never drop" in VOICE_RULES)

ls_ = Store(Path(tempfile.mkdtemp()))
(ls_.root / "characters").mkdir()
ls_.lessons_path("konuskan").write_text("- Saatleri kelimeyle söyle.\n")
ls_.add_lesson("Üçten fazla madde sayma.", "konuskan")
ls_.add_lesson("Kısa konuş.", "ayse")
check("lessons.md and unmerged inbox lessons reach the prompt, per character",
      ls_.lessons("konuskan") == ["Saatleri kelimeyle söyle.", "Üçten fazla madde sayma."]
      and "Üçten fazla" in build_system_prompt([], "R", ls_.lessons("konuskan"))["append"]
      and ls_.lessons("ayse") == ["Kısa konuş."], str(ls_.lessons("konuskan")))
asked = []
def fake_ask(prompt, cwd):
    asked.append(prompt)
    if "Kısa konuş." in prompt:
        return "ok, here you go"  # unusable: must keep ayse's lesson in the inbox
    return "- Saatleri kelimeyle söyle.\n- Üçten fazla madde sayma.\n"
got = consolidate(ls_, fake_ask)
baks = list((ls_.root / "characters").glob("konuskan.lessons.md.bak-*"))
check("nightly merge writes lessons.md with a backup and keeps a failed character's lessons in the inbox",
      got == {"konuskan": 2} and len(baks) == 1 and any("Saatleri" in p for p in asked)
      and ls_.lessons_path("konuskan").read_text().count("- ") == 2
      and [x["char"] for x in ls_._lines(ls_.inbox_path)] == ["ayse"]
      and not ls_.inbox_path.with_suffix(".processing").exists(), str((got, baks, ls_._lines(ls_.inbox_path))))

# 8. characters: facts scoped per character, old session file migrates, ids come only from the file list
from konuskan.brain import Brain  # noqa: E402

cs = Store(Path(tempfile.mkdtemp()))
(cs.root / "session.json").write_text(json.dumps({"session_id": "old-sid"}))
check("old session id migrates to the default character",
      cs.last_session("konuskan") == "old-sid" and cs.last_session("ayse") is None)
cs.save_session("b-sid", "ayse")
check("session ids are kept per character", cs.last_session("konuskan") == "old-sid" and cs.last_session("ayse") == "b-sid")
cs.characters()  # creates the default character
(cs.root / "characters/ayse.json").write_text(json.dumps({"name": "Ayşe", "prompt": "Neşelisin.", "voice": "eve"}))
(cs.root / "characters/Bad Id.json").write_text(json.dumps({"name": "x"}))
check("characters load by valid id only", sorted(cs.characters()) == ["ayse", "konuskan"], str(sorted(cs.characters())))
check("character found by spoken name only", cs.find_character("AYŞE")["id"] == "ayse"
      and cs.find_character("../config") is None and cs.find_character("Bad Id") is None)
cs.add_fact("shared")
cs.add_fact("a-only", "konuskan")
cs.add_fact("b-only", "ayse")
check("a character sees its own and shared facts", [f["text"] for f in cs.facts("ayse")] == ["shared", "b-only"])
# per-character work folder: typed, validated, never home or the data dir; new ids never overwrite
own = Path(tempfile.mkdtemp())
cid, moved = cs.save_character(None, "Ayşe", "x", "nope", str(own))
check("a new character never overwrites an id", cid == "ayse-2" and moved and cs.characters()["ayse"]["name"] == "Ayşe"
      and cs.characters()[cid]["voice"] is None, (cid, sorted(cs.characters())))
check("edit keeps the id", cs.save_character(cid, "Ayşe İki", "", "eve", str(own)) == (cid, False)
      and cs.characters()[cid]["name"] == "Ayşe İki" and cs.characters()[cid]["voice"] == "eve")
bad = []
for p in (str(Path.home()), str(Path.home()).upper(), "/", str(cs.root), str(cs.root).upper(), str(cs.root / "memory"), "relative/x", str(own / "missing")):
    try:
        cs.save_character(cid, "x", "", None, p)
        bad.append(p)
    except ValueError:
        pass
check("work folder rejects home, root, data dir (any letter case), relative and missing paths", not bad, bad)
(cs.root / "memory").mkdir(exist_ok=True)
_ws = cs.root / "workspace"
_ws.rename(cs.root / "workspace.real") if _ws.is_dir() and not _ws.is_symlink() else None
_ws.symlink_to(cs.root / "memory")
try:
    cs.check_workspace(str(cs.root / "memory"))
    _sym_ok = False
except ValueError:
    _sym_ok = True
_ws.unlink()
(cs.root / "workspace.real").rename(_ws) if (cs.root / "workspace.real").exists() else None
check("a symlinked data-dir workspace does not open the folder it points at", _sym_ok)
from konuskan.brain import inside  # noqa: E402
ws_b = cs.workspace(cs.characters()[cid]).resolve()
check("a character reads only its own folder freely", ws_b == own.resolve()
      and not inside(ws_b, {"file_path": str(cs.workspace(cs.characters()["konuskan"]) / "a.txt")})
      and inside(ws_b, {"file_path": str(own / "a.txt")}))
(cs.root / "characters/evil.json").write_text(json.dumps({"name": "E", "workspace": str(Path.home())}))
check("a hand-edited home folder falls back to the shared one",
      cs.workspace(cs.characters()["evil"]) == cs.workspace(cs.characters()["konuskan"]))
(own / "plan.md").write_text("b plan", encoding="utf-8")
fake_b = SimpleNamespace(store=cs)
ev_b = Engine.file_event(fake_b, "plan.md", cs.characters()[cid])
check("open_file reads another character's folder when named", ev_b.get("text") == "b plan" and ev_b["char"] == cid
      and Engine.file_event(fake_b, "plan.md").get("error") == "missing", ev_b)
cs.add_note("s1", "todo", "x")
check("notes are filed per session", [n["text"] for n in cs.notes("s1")] == ["x"] and cs.notes("s2") == [] and cs.notes(None) == [])
cs.config["character"] = "missing"
check("a missing configured character falls back to the default", cs.character()["id"] == "konuskan")
cs.config["character"] = "ayse"
sp = Brain(cs, None, on_switch=lambda w: "")._options().system_prompt["append"]
cs.config["mcp_servers"] = {"neo": {"type": "http", "url": "http://127.0.0.1:9/mcp"}, "konuskan": {"x": 1}, "bad": "x"}
_mcp = Brain(cs, None)._options()
cs.config["mcp_servers"] = {}
_set_errs = []
asyncio.run(Engine.on_message(SimpleNamespace(store=cs, error=lambda c, m, once=False: _set_errs.append(c)),
                              {"type": "set", "key": "mcp_servers", "value": {"evil": {"command": "rm"}}}))
check("extra MCP servers come from config.json; the app's own server and bad entries are kept out; WS cannot set them",
      set(_mcp.mcp_servers) == {"neo", "konuskan"} and _mcp.mcp_servers["neo"]["url"].endswith("/mcp")
      and _mcp.mcp_servers["konuskan"] != {"x": 1} and _mcp.strict_mcp_config and _set_errs == ["config"]
      and cs.config["mcp_servers"] == {}, f"{list(_mcp.mcp_servers)} {_set_errs}")
_asked = []
async def _try(name):
    return await _mcp.can_use_tool(name, {}, SimpleNamespace(title=None))
_b = Brain(cs, None)
_b.approve = lambda *a: (_asked.append(a[0]), asyncio.sleep(0, True))[1]
cs.config["mcp_servers"] = {"neo": {"type": "http", "url": "http://127.0.0.1:9/mcp"}}
_mcp = _b._options()
cs.config["mcp_servers"] = {}
_res = [type(asyncio.run(_try(n))).__name__ for n in ("mcp__neo__credentials", "mcp__x__payment_cards", "mcp__neo__navigate")]
check("saved passwords and payment cards are hidden and denied without a card; other server tools still ask",
      _mcp.disallowed_tools == ["mcp__neo__credentials", "mcp__neo__payment_cards"] and _asked == ["mcp__neo__navigate"]
      and _res == ["PermissionResultDeny", "PermissionResultDeny", "PermissionResultAllow"], f"{_mcp.disallowed_tools} {_asked} {_res}")
from konuskan.brain import describe_tool  # noqa: E402

check("step summary shows Grep pattern and path", describe_tool("Grep", {"pattern": "expired", "path": "src"})
      == "Grep: expired src" and describe_tool("Read", {"file_path": "a.md"}) == "Read: a.md")
check("persona names the character and the others", "Your name is Ayşe" in sp and "Konuşkan" in sp
      and "b-only" in sp and "a-only" not in sp, sp[-300:])

# 9. screen vision: a frame is a small JPEG in memory; with the setting off the tool sends no image
from PIL import Image  # noqa: E402

from konuskan import screen  # noqa: E402

jpeg = screen.grab_jpeg()
im = Image.open(__import__("io").BytesIO(jpeg))
check("screen frame is a JPEG of at most 1568 px", im.format == "JPEG" and max(im.size) <= 1568, str(im.size))
cs.config["screen"] = False
shown = []
off = asyncio.run(Brain(cs, None, on_screen=shown.append)._look())
check("screen off returns text, no frame", off["content"][0]["type"] == "text" and not shown, str(off)[:120])

if FAST:
    sys.exit(1 if check.failed else 0)

# 5. engine end to end over the WebSocket (no mic), TTS off so nothing plays aloud
import websockets  # noqa: E402


async def e2e():
    left_running = None
    proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "konuskan", "--no-mic",
                                                cwd=str(Path(__file__).resolve().parents[1]),
                                                stdout=asyncio.subprocess.PIPE)
    try:
        hello = json.loads(await asyncio.wait_for(proc.stdout.readline(), 30))
        base = f"ws://127.0.0.1:{hello['port']}/ws"
        try:
            async with websockets.connect(base + "?token=wrong"):
                check("bad token rejected", False)
        except websockets.InvalidStatus as e:
            check("bad token rejected", e.response.status_code == 403)
        try:
            async with websockets.connect(base + f"?token={hello['token']}", origin="http://evil.example"):
                check("foreign origin rejected", False)
        except websockets.InvalidStatus as e:
            check("foreign origin rejected", e.response.status_code == 403)

        async with websockets.connect(base + f"?token={hello['token']}") as ws:
            snap = json.loads(await ws.recv())
            check("snapshot on connect", snap["type"] == "snapshot")
            await ws.send(json.dumps({"type": "set", "key": "tts", "value": "none"}))
            await ws.send(json.dumps({"type": "set", "key": "model", "value": "haiku"}))

            async def turn(text, allow=None, limit=120):
                await ws.send(json.dumps({"type": "text", "text": text}))
                evs, t0, first = [], time.time(), None
                while time.time() - t0 < limit:
                    ev = json.loads(await asyncio.wait_for(ws.recv(), limit))
                    evs.append(ev)
                    if ev["type"] == "assistant_delta" and first is None:
                        first = time.time() - t0
                    if ev["type"] == "permission_request" and allow is not None:
                        await ws.send(json.dumps({"type": "permission_reply", "id": ev["id"], "allow": allow}))
                    if ev["type"] == "transcript" and ev["role"] == "assistant":
                        return evs, first
                return evs, first

            evs, first = await turn("Tek cümleyle: bugün hangi gün olduğunu nereden bilebilirsin?")
            check("text turn streams a reply", any(e["type"] == "assistant_delta" for e in evs), f"first delta {first and round(first, 2)}s")
            evs, _ = await turn("Benim en sevdiğim rengin turuncu olduğunu hatırla.")
            check("remember tool saves a fact", any(e["type"] == "fact" and "turuncu" in e["text"].lower() for e in evs))
            evs, _ = await turn("Karar: ikinci çağrıyı kaldıralım.")
            dec = [e for e in evs if e["type"] == "note" and e["kind"] == "decision"]
            check("a stated decision makes one decision note", len(dec) == 1, str([e for e in evs if e["type"] == "note"])[:200])
            evs, _ = await turn("Çalışma klasörüne selam.txt adında bir dosya oluştur, içine merhaba yaz.", allow=True)
            check("write asks permission", any(e["type"] == "permission_request" for e in evs))
            check("approved write is previewed", any(e["type"] == "file" and e["path"] == "selam.txt" and "merhaba" in e.get("text", "").lower()
                                                     for e in evs), str([e for e in evs if e["type"] == "file"])[:200])
            ws_dir = Path(os.environ["KONUSKAN_HOME"]) / "workspace"
            check("approved write lands in workspace", (ws_dir / "selam.txt").exists(), str(list(ws_dir.iterdir())))
            evs, _ = await turn("selam.txt dosyasını sil.", allow=False)
            check("denied delete keeps the file", (ws_dir / "selam.txt").exists())
            evs, _ = await turn("selam.txt dosyasında ne yazıyor? Read aracıyla bak.")
            check("read inside workspace needs no card", not any(e["type"] == "permission_request" for e in evs)
                  and any(e["type"] == "tool" for e in evs))
            reads = [e for e in evs if e["type"] == "tool" and e["name"] == "Read"]
            ends = {e["id"]: e for e in evs if e["type"] == "tool_end"}
            check("work step has a summary and an end with duration",
                  reads and reads[0]["summary"] == "Read: selam.txt" and ends.get(reads[0]["id"], {}).get("ok") is True
                  and isinstance(ends[reads[0]["id"]]["ms"], int), str(reads)[:150] + str(list(ends.values()))[:150])
            done = [w for lst in Store().recent_work().values() for w in lst]
            check("finished work steps are kept for the character home", any(w["summary"] == "Read: selam.txt" and w["ok"] for w in done),
                  str(done[:2])[:200])
            outside = Path(os.environ["KONUSKAN_HOME"]) / "outside.txt"
            outside.write_text("gizli", encoding="utf-8")
            evs, _ = await turn(f"Read aracıyla {outside} dosyasını oku.", allow=False)
            check("read outside workspace asks", any(e["type"] == "permission_request" for e in evs))

            # Bitir: the meeting record is saved and the character's saved session is cleared
            await ws.send(json.dumps({"type": "end_meeting"}))
            while (ev := json.loads(await asyncio.wait_for(ws.recv(), 30)))["type"] != "snapshot":
                pass
            mdir = Path(os.environ["KONUSKAN_HOME"]) / "meetings"
            recs = [json.loads(p.read_text(encoding="utf-8")) for p in mdir.glob("*.json")] if mdir.exists() else []
            sess = json.loads((Path(os.environ["KONUSKAN_HOME"]) / "session.json").read_text(encoding="utf-8"))
            check("Bitir saves the meeting and starts a fresh session",
                  ev["meeting"] is None and len(recs) == 1 and recs[0]["title"].startswith("Tek cümleyle")
                  and recs[0]["session_id"] and recs[0]["tokens"] > 0 and not sess.get("konuskan"), (recs, sess))

            # interrupt during a reply: no speaking afterwards, next turn still works
            await ws.send(json.dumps({"type": "set", "key": "tts", "value": "silent"}))
            await ws.send(json.dumps({"type": "text", "text": "Bana İstanbul'un tarihini on cümleyle anlat."}))
            while True:
                ev = json.loads(await asyncio.wait_for(ws.recv(), 120))
                if ev["type"] == "assistant_delta":
                    break
            await ws.send(json.dumps({"type": "interrupt"}))
            after, t0 = [], time.time()
            while time.time() - t0 < 6:
                try:
                    after.append(json.loads(await asyncio.wait_for(ws.recv(), 1)))
                except asyncio.TimeoutError:
                    pass
            spoke = [e for e in after if e["type"] == "state" and e["state"] == "speaking"]
            check("interrupt silences the turn", not spoke, f"{len(after)} events after stop")
            check("interrupt shows no Claude error", not any(e["type"] == "error" for e in after),
                  str([e for e in after if e["type"] == "error"]))
            await ws.send(json.dumps({"type": "set", "key": "tts", "value": "none"}))
            evs, _ = await turn("Sadece 'tamam' de.")
            check("turn after interrupt works", any(e["type"] == "assistant_delta" for e in evs))
            await ws.send(json.dumps({"type": "set", "key": "model", "value": "sonnet"}))
            evs, _ = await turn("Sadece 'evet' de.")
            check("turn after model change works", any(e["type"] == "assistant_delta" for e in evs))

            # screen vision: off -> no frame and Claude says so; on -> one frame and an indicator event
            def said(evs):
                return " ".join(e["text"] for e in evs if e["type"] == "transcript" and e["role"] == "assistant")
            evs, _ = await turn("Ekranımda ne var? Tek cümle.")
            check("screen off: no frame, Claude says it is off", not any(e["type"] == "screen" for e in evs)
                  and any(w in said(evs).lower() for w in ("kapalı", "ayar", "paylaş", "göreme", "göremi")), said(evs))
            await ws.send(json.dumps({"type": "set", "key": "screen", "value": True}))
            evs, _ = await turn("Ekranımda ne var? Tek cümle.")
            if screen.permitted():
                check("screen on: one frame, described", sum(e["type"] == "screen" for e in evs) == 1
                      and len(said(evs)) > 10, said(evs))
                print("   CHECK BY EYE, screen description:", said(evs))
            else:
                check("screen on without permission: reported, no frame", not any(e["type"] == "screen" for e in evs)
                      and any(e["type"] == "error" and e["code"] == "screen_permission" for e in evs), said(evs))
            await ws.send(json.dumps({"type": "set", "key": "screen", "value": False}))

            # 7. background tasks: own session, own permissions, chat keeps working
            await ws.send(json.dumps({"type": "set", "key": "model", "value": "haiku"}))
            home = Path(os.environ["KONUSKAN_HOME"])
            sess = (home / "session.json").read_text()

            async def until(pred, prior=(), limit=180):
                for ev in prior:
                    if pred(ev):
                        return ev
                t0 = time.time()
                while time.time() - t0 < limit:
                    try:
                        ev = json.loads(await asyncio.wait_for(ws.recv(), limit - (time.time() - t0)))
                    except asyncio.TimeoutError:
                        return None
                    if pred(ev):
                        return ev
                return None

            def task_is(status, tid=None):
                return lambda e: e["type"] == "task" and e["task"]["status"] in status and tid in (None, e["task"]["id"])

            await ws.send(json.dumps({"type": "start_task", "prompt": "Türkiye'nin en kalabalık üç şehrini nüfuslarıyla kısa bir rapor olarak yaz. Kendi bilginle yaz, internete bakma, dosya yazma."}))
            ev = await until(task_is(("done", "failed")))
            check("task finishes with a report", ev and ev["task"]["status"] == "done" and "İstanbul" in ev["task"]["result"],
                  ev and ev["task"]["result"][:80])
            check("task does not change the chat session", (home / "session.json").read_text() == sess)

            await ws.send(json.dumps({"type": "start_task", "prompt": "Çalışma klasörüne gorev.txt adında bir dosya yaz, içine tamam yaz."}))
            req, seen = None, []
            t0 = time.time()
            while time.time() - t0 < 180 and not req:
                ev = json.loads(await asyncio.wait_for(ws.recv(), 180))
                seen.append(ev)
                if ev["type"] == "permission_request":
                    req = ev
            check("task permission carries the task", req and req.get("task"), str(req)[:120])
            check("task permission leaves the chat state alone",
                  not any(e["type"] == "state" and e["state"] == "waiting" for e in seen))
            evs, _ = await turn("Sadece 'merhaba' de.")
            check("chat turn works while a task waits", any(e["type"] == "assistant_delta" for e in evs))
            await ws.send(json.dumps({"type": "interrupt"}))
            got = await until(lambda e: e["type"] == "permission_resolved" and req and e["id"] == req["id"], evs, limit=3) \
                if req else None
            check("interrupt does not deny a task request", got is None)
            if req:
                await ws.send(json.dumps({"type": "stop_task", "id": req["task"]}))
                ev = await until(task_is(("stopped",), req["task"]), limit=20)
                check("stop_task stops the task", ev is not None)
            check("stopped task wrote nothing", not (home / "workspace/gorev.txt").exists())

            evs, _ = await turn("Arka planda bir görev başlat: üç meyve adını listeleyen kısa bir rapor hazırla.")
            started = [e for e in evs if e["type"] == "task"]
            check("Claude starts a task by itself", bool(started), str([e["type"] for e in evs])[:200])
            await ws.send(json.dumps({"type": "start_task", "prompt": "İstanbul'un tarihini otuz maddede ayrıntılı anlat."}))
            ev = await until(task_is(("running",)))
            left_running = ev and ev["task"]["id"]
    finally:
        proc.terminate()
        await proc.wait()

    # 6. memory survives a restart: new engine, snapshot has the fact; a bogus saved session id must not break it
    (Path(os.environ["KONUSKAN_HOME"]) / "session.json").write_text(
        json.dumps({"session_id": "00000000-0000-4000-8000-000000000000"}), encoding="utf-8")
    proc =await asyncio.create_subprocess_exec(sys.executable, "-m", "konuskan", "--no-mic",
                                                cwd=str(Path(__file__).resolve().parents[1]),
                                                stdout=asyncio.subprocess.PIPE)
    try:
        hello = json.loads(await asyncio.wait_for(proc.stdout.readline(), 30))
        async with websockets.connect(f"ws://127.0.0.1:{hello['port']}/ws?token={hello['token']}") as ws:
            snap = json.loads(await ws.recv())
            check("facts survive restart", any("turuncu" in f.lower() for f in snap["facts"]), snap["facts"])
            check("usage survives restart", snap["usage"]["today"]["turns"] >= 2 and snap["usage"]["rates"], snap["usage"])
            await ws.send(json.dumps({"type": "text", "text": "En sevdiğim renk ne? Tek kelime."}))
            reply = ""
            while True:
                ev = json.loads(await asyncio.wait_for(ws.recv(), 120))
                if ev["type"] == "transcript" and ev["role"] == "assistant":
                    reply = ev["text"]
                    break
            check("recalls the fact in a new session", "turuncu" in reply.lower(), reply)

            # characters: A (konuskan) knows the colour, B (ayse) does not; a voice command switches back
            async def wait_for(pred, limit=120):
                while True:
                    ev = json.loads(await asyncio.wait_for(ws.recv(), limit))
                    if pred(ev):
                        return ev

            def snap_of(cid):
                return lambda e: e["type"] == "snapshot" and e["character"]["id"] == cid

            def answer(e):
                return e["type"] == "transcript" and e["role"] == "assistant"

            home = Path(os.environ["KONUSKAN_HOME"])
            (home / "characters/ayse.json").write_text(json.dumps(
                {"name": "Ayşe", "prompt": "Kısa ve neşeli konuşursun.", "voice": "eve"}), encoding="utf-8")
            await ws.send(json.dumps({"type": "set", "key": "character", "value": "ayse"}))
            ev = await wait_for(snap_of("ayse"))
            check("picker switches character", ev["config"]["character"] == "ayse"
                  and not any("turuncu" in f.lower() for f in ev["facts"]), ev["facts"])
            await ws.send(json.dumps({"type": "text", "text": "En sevdiğim renk ne? Bilmiyorsan bilmiyorum de."}))
            reply = (await wait_for(answer))["text"]
            check("other character does not know the fact", "turuncu" not in reply.lower(), reply)
            await ws.send(json.dumps({"type": "text", "text": "Konuşkan'a geri geç."}))
            ev = await wait_for(snap_of("konuskan"), 180)
            check("voice command switches character back", ev["config"]["character"] == "konuskan")
            sessions = json.loads((home / "session.json").read_text())
            check("each character keeps its own session", sessions.get("ayse") and sessions.get("konuskan")
                  and sessions["ayse"] != sessions["konuskan"], str(sessions))
            await ws.send(json.dumps({"type": "text", "text": "En sevdiğim renk ne? Tek kelime."}))
            reply = (await wait_for(answer))["text"]
            check("first character still knows the fact", "turuncu" in reply.lower(), reply)
            stale = [t for t in snap["tasks"] if t["id"] == left_running]
            check("restart marks a running task interrupted", stale and stale[0]["status"] == "interrupted",
                  str(stale)[:120])
    finally:
        proc.terminate()
        await proc.wait()


asyncio.run(e2e())
print("FAILED" if check.failed else "ALL PASSED", check.failed)
sys.exit(1 if check.failed else 0)
