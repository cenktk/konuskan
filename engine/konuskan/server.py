"""Engine: owns mic, VAD, STT, brain, TTS; serves the UI and a token-protected localhost WebSocket.

Protocol (JSON, one object per message), server -> client:
  state{state, detail}            idle | loading | listening | transcribing | thinking | working | speaking | waiting
  snapshot{...}                   sent on connect and after a character switch: config, character, characters,
                                  the character's facts, recent turns, backends
  transcript{role, text}          final user / assistant text
  assistant_delta{text}           streamed reply text
  tool{id, name, summary}         Claude started a tool (summary: one line, e.g. "Read: notes.md")
  tool_end{id, ms, ok}            that tool finished (ok false = error or denied)
  permission_request{id, tool, title, input}
  permission_resolved{id, allow}
  usage{rate | result, today, week}  rate-limit window, or per-turn usage plus today's and 7-day totals
  fact{text}                      a new remembered fact
  note{kind, text}                decision | todo | memory, filed under the current Claude session
  screen{ts}                      a screen frame was sent to Claude (indicator)
  error{code, message}
  meeting{meeting}                {id, char, title, started} once the first turn starts one; null after Bitir
client -> server:
  text{text} | interrupt{} | ptt{down} | listen{on} | permission_reply{id, allow} | set{key, value}
  end_meeting{}                   Bitir: saves meetings/<id>.json and starts a fresh Claude session
  open_file{path, char?}          char: read from that character's folder (a task's files)
  save_character{id?, name, prompt, voice, workspace}   new (no id) or edit; errors come back as error{character}
  (set{key: "character", value: id} switches character: cancel_turn + brain.close, new prompt and voice)
"""
import asyncio
import json
import mimetypes
import os
import re
import secrets
import signal
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from .audio import SR, Endpointer, Mic, Player, StreamingVAD
from .brain import Brain, describe_tool, find_cli, inside
from .store import Store
from .tasks import TaskRunner
from .tts import SentenceSplitter, make_tts, speakable

UI_DIR = Path(os.environ.get("KONUSKAN_UI") or Path(__file__).resolve().parents[2] / "ui")
PREVIEW_TOOLS = {"Write", "Edit", "MultiEdit", "Read"}  # file preview (DECISIONS 21)
PREVIEW_MAX = 256 * 1024
LOGIN_HINT = "Claude Code'a giriş yapılmamış. Terminalde `claude` komutunu çalıştırıp giriş yapın."
# Whisper invents these on silence/noise (subtitle credits, video outros); never treat them as a turn
HALLUCINATIONS = {
    "altyazı m.k.", "altyazı m.k", "altyazı", "altyazılar", "teşekkürler", "çok teşekkürler",
    "teşekkür ederim", "izlediğiniz için teşekkürler", "izlediğiniz için teşekkür ederim",
    "abone olmayı unutmayın", "hıhı", "hı hı", "hmm", "mm", "thank you.", "thank you", "thanks for watching!",
    "thanks for watching", "you",
}
HALLUCINATION_PARTS = ("altyazı m.k", "abone ol", "izlediğiniz için", "subtitles by", "amara.org")


def is_hallucination(text: str) -> bool:
    # Turkish-aware lowercase: Python turns "İ" into "i" + combining dot, which breaks matching
    t = " ".join(text.replace("İ", "i").replace("I", "ı").lower().split()).strip(" .!?…,")
    return t in {h.strip(" .!?…,") for h in HALLUCINATIONS} or any(p in t for p in HALLUCINATION_PARTS)


NOTIFY_FILE = "notify.jsonl"  # Claude Code hooks append their JSON input here (DECISIONS 37)


def notification_text(ev: dict, home: Path) -> str | None:
    """One short Turkish sentence for a Claude Code hook event (Stop, Notification), or None to stay quiet."""
    cwd = ev.get("cwd")
    if not isinstance(cwd, str) or not cwd or Path(cwd).resolve().is_relative_to(home.resolve()):
        return None  # Konuşkan's own sessions run inside its data dir; they must not announce themselves
    # Pocket TTS garbles digits and ids ("scratch-2026-11-25-292eca"): speak only the plain words of the name
    name = " ".join(w for w in re.split(r"[\W_]+", Path(cwd).name) if w and not re.search(r"\d", w)) or "Bir"
    kind, msg = ev.get("hook_event_name"), str(ev.get("message") or "").lower()
    if kind == "Stop" and not ev.get("stop_hook_active"):
        return f"{name} oturumu işini bitirdi."
    if kind == "Notification":
        if "permission" in msg:
            return f"{name} oturumu izin bekliyor."
        if "waiting for your input" in msg:
            return None  # sent a minute after every Stop, which was already spoken
        return f"{name} oturumundan bildirim var."
    return None


class Engine:
    def __init__(self, store: Store, use_mic=True):
        self.store, self.use_mic = store, use_mic
        self.clients = set()
        self.state = "loading"
        self.brain = Brain(store, self.approve, on_fact=self.on_fact,
                           on_task=lambda title, prompt: self.tasks.start(title, prompt),
                           on_switch=self.request_switch, on_screen=self.on_screen,
                           on_note=self.on_note)
        self.stt = None
        self.tts, self.tts_note = make_tts(store.config["tts"], store.config["tts_voice"])
        self.tts_problem = None
        self.player = Player()
        self.vad = self.endp = self.mic = None
        self.listening = True
        self.ptt_down, self.ptt_buf = False, []
        self.speaking = False
        self.turn_task: asyncio.Task | None = None
        self.turn_gen = 0
        self.next_char: str | None = None  # set by the switch_character tool, applied after the turn
        self.meeting: dict | None = None  # starts with the first turn after Bitir (or app start)
        self.pending: dict[str, tuple[str, asyncio.Future]] = {}  # id -> (owner: "chat" or task id, answer)
        self.opened: dict[str, float] = {}  # id -> monotonic time the card was shown
        self.card_closed = 0.0  # monotonic time the last chat card was answered or timed out
        self.ptt_since = 0.0
        self.errors_sent = set()
        self.tasks = TaskRunner(store, self.approve, self.emit, self.deny_pending, self.on_task_end)
        self.announcements: list[str] = []


    # ---------- events ----------
    def emit(self, ev: dict):
        data = json.dumps(ev, ensure_ascii=False, default=str)
        for c in list(self.clients):
            asyncio.ensure_future(self._send(c, data))

    async def _send(self, c, data):
        try:
            await c.send(data)
        except Exception:  # noqa: BLE001 - a dead client must not break the engine
            self.clients.discard(c)

    def set_state(self, state, detail=None):
        self.state = state
        self.emit({"type": "state", "state": state, "detail": detail, "tasks_running": self.tasks.running()})
        if state == "idle":
            self.announce_tasks()


    def error(self, code, message, once=False):
        if once and code in self.errors_sent:
            return
        self.errors_sent.add(code)
        self.emit({"type": "error", "code": code, "message": message})

    async def check_tts(self):
        """Tell the user when there is no voice, or when the Pocket model failed to load: it loads in a
        thread and every sentence then falls back to `say`, which nobody saw. The message also stays in
        `tts_problem` for a page that connects later."""
        tts, self.tts_problem = self.tts, None
        if tts is None:
            if self.store.config["tts"] == "none":  # the user's own choice is not a problem
                return
            self.tts_problem = f"Ses çıkışı kullanılamıyor, yalnız yazı gösterilecek ({self.tts_note})."
        elif hasattr(tts, "ready"):
            while not tts.ready.is_set():
                await asyncio.sleep(0.5)
            if tts is not self.tts or not tts.err:
                return
            self.tts_problem = (f"Pocket TTS yüklenemedi, "
                                f"{'yedek ses kullanılıyor' if tts.fallback else 'ses çıkışı yok'} ({tts.err}).")
        else:
            return
        self.error("tts", self.tts_problem)

    def on_note(self, kind: str, text: str):
        self.store.add_note(self.brain.session_id, kind, text)
        self.emit({"type": "note", "kind": kind, "text": text})

    def on_fact(self, fact: str):
        self.emit({"type": "fact", "text": fact})
        self.on_note("memory", fact)  # the notes panel's "Hafızaya" list

    def snapshot(self):
        char = self.store.character()
        return {"type": "snapshot", "state": self.state, "config": self.store.config, "character": char,
                "characters": list(self.store.characters().values()),
                "facts": [f["text"] for f in self.store.facts(char["id"])], "turns": self.store.recent_turns(30),
                "notes": self.store.notes(self.store.last_session(char["id"])), "meeting": self.meeting,
                "last_meetings": self.store.last_meetings(), "recent_work": self.store.recent_work(),
                "tts": self.tts.name if self.tts else None, "tts_note": self.tts_note, "tts_problem": self.tts_problem,
                "stt_note": self.stt.note if self.stt else None,
                "listening": self.listening, "data_dir": str(self.store.root),
                "usage": {"today": self.store.usage_today(), "rates": self.store.rates(),
                          "week": self.store.usage_week(self.store.last_session(char["id"]))},
                "tasks": self.tasks.listing(), "tasks_running": self.tasks.running()}

    # ---------- startup ----------
    async def start(self):
        if not find_cli():
            self.error("claude_cli", "Claude Code CLI bulunamadı; uygulamanın içindeki sürüm kullanılacak. "
                       "Sorun olursa Claude Code'u kurup giriş yapın: https://claude.com/claude-code")
        asyncio.create_task(self.check_tts())
        self.set_state("loading", "Ses tanıma modeli hazırlanıyor (ilk açılışta indirilir)")
        try:
            from .stt import STT
            models = os.environ.get("KONUSKAN_MODELS") or str(self.store.root / "models")
            self.stt = await asyncio.to_thread(STT, self.store.config["stt_model"],
                                               self.store.config["language"], models)
            if self.stt.note:
                self.error("stt", self.stt.note)
        except Exception as e:  # noqa: BLE001
            self.error("stt", f"Ses tanıma modeli yüklenemedi: {e}. Yazarak konuşabilirsiniz.")
        if self.use_mic and self.stt:
            try:
                self.vad = StreamingVAD()
                self.endp = Endpointer(silence_ms=self.store.config["silence_ms"])
                self.mic = Mic(asyncio.get_running_loop())
                self.mic.start()
                asyncio.create_task(self.listen_loop())
            except Exception as e:  # noqa: BLE001
                self.error("mic", f"Mikrofon açılamadı: {e}")
        if self.store.character()["voice"]:
            await self.apply_voice()
        (self.store.root / NOTIFY_FILE).unlink(missing_ok=True)  # do not speak what piled up while closed
        asyncio.create_task(self.notify_loop())
        self.set_state("idle")

    async def notify_loop(self):
        """Speak Claude Code notifications (other sessions finished or wait for approval) when idle."""
        path = self.store.root / NOTIFY_FILE
        while True:
            await asyncio.sleep(1)
            if not path.exists():
                continue
            reading = path.with_suffix(".reading")
            try:  # move it aside first: a hook writing now starts a new file instead of being lost
                os.replace(path, reading)
                lines = reading.read_text(encoding="utf-8", errors="replace").splitlines()
                reading.unlink()
            except OSError:
                continue
            for line in lines:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                text = notification_text(ev, self.store.root) if isinstance(ev, dict) else None
                if text and text not in self.announcements:
                    self.announcements.append(text)
            self.announce_tasks()

    # ---------- listening ----------
    async def listen_loop(self):
        while True:
            chunk = await self.mic.queue.get()
            if self.mic.looks_blocked:
                self.error("mic_permission", "Mikrofon sessiz geliyor. Sistem Ayarları > Gizlilik ve Güvenlik > "
                           "Mikrofon bölümünden bu uygulamaya izin verin.", once=True)
            if self.ptt_down and time.monotonic() - self.ptt_since > 60:
                # a release that never arrived (page closed, lost key-up) kept every chunk here: hands-free went deaf
                self.ptt_down, self.ptt_buf = False, []
                self.after_speech()
            if self.ptt_down:
                self.ptt_buf.append(chunk)
                continue
            if not self.listening or self.store.config.get("listen_mode") == "ptt":
                continue
            if self.speaking and not self.store.config["headphones"]:
                continue  # half duplex on speakers: never hear our own voice
            ev, audio = self.endp.push(chunk, self.vad(chunk))
            if ev == "start":
                if self.chat_card():
                    self.player.stop()  # an open card waits: the speech may be its answer, so do not cancel the turn
                elif self.speaking:  # while thinking/working, wait for the transcript: noise must not kill the turn
                    await self.cancel_turn("barge-in")
                if not self.busy():
                    self.set_state("listening")
            elif ev == "end":  # the start time is taken now: a later utterance must not re-date this one
                asyncio.create_task(self.handle_audio(audio, self.endp.last_start))

    # STT spellings of the wake phrase, seen in tests: "Hey konuşkan,", "Fey/Fee/Feyy Konuşkan" (Whisper small),
    # "Şey, konuşkan" (balbal), "Hey komşukan" (Whisper small, Pocket voice), plus "hay", "konuşan", "konuskan"
    WAKE = re.compile(r"^\W*(?:[hfş]?e+y*|ha+y|hi)\W+ko\w{0,3}[sş]\s?\w{0,2}[aâ]n\w{0,3}\b\W*", re.I)

    def wake_match(self, text: str):
        """The wake phrase at the start: "hey konuşkan" or "hey <active character's name>"."""
        m = self.WAKE.match(text)
        name = self.store.character()["name"].strip()
        if not m and name:
            m = re.match(r"^\W*(?:[hfş]?e+y*|ha+y)\W+" + re.escape(name) + r"\b\W*", text, re.I)
        return m

    def after_speech(self):
        """Speech that starts no turn: back to the card, the running turn, or idle."""
        self.set_state("waiting" if self.chat_card() else "working" if self.busy() else "idle")

    def busy(self):
        return bool(self.turn_task and not self.turn_task.done())

    async def handle_audio(self, audio: np.ndarray, since: float, ptt: bool = False):
        """since = monotonic time the utterance began. Hands-free speech starts a turn only after the wake phrase."""
        if len(audio) < 0.3 * SR or not self.stt:
            self.after_speech()
            return
        if not self.busy():
            self.set_state("transcribing")
        text = await asyncio.to_thread(self.stt.transcribe, audio)
        if not text or len(text) < 2 or is_hallucination(text):
            self.after_speech()
            return
        if self.chat_card():
            if not self.answer_by_voice(text, since):
                # other speech must not cancel the turn and deny the card; typed text still can (a deliberate new turn)
                self.error("card_wait", f"Duydum: \"{text}\". Onay bekleniyor: \"evet\" ya da \"hayır\" deyin "
                           "veya karta tıklayın.")
            self.after_speech()
            return
        if since <= self.card_closed and self.voice_answer(text) is not None:
            self.after_speech()  # an answer to a card that closed while it was said (click, timeout) is not a turn
            return
        if not ptt and self.store.config["wake_word"]:
            original, m = text, self.wake_match(text)
            text = text[m.end():].strip() if m else ""
            if m and not text:  # the phrase alone: the next utterance is the command
                self.armed_until = time.monotonic() + 10
                self.error("wake_armed", "Dinliyorum, komutu söyleyin.")
                self.after_speech()
                return
            if not m and time.monotonic() < getattr(self, "armed_until", 0):
                text, self.armed_until = original, 0
            if not text:  # not addressed to us: ignore
                if re.search(r"ko\w*[sş]|\bhey\b|\bhay\b", original, re.I):  # near miss: show what was heard
                    self.error("wake_miss", f"Duydum: \"{original}\". \"hey konuşkan\" ile başlayın.")
                self.after_speech()
                return
        await self.start_turn(text)

    # ---------- turns ----------
    async def start_turn(self, text: str):
        if self.answer_by_voice(text):
            return
        if self.turn_task and not self.turn_task.done():
            await self.cancel_turn("new turn")
        if not self.meeting:
            now = time.time()  # milliseconds in the id: two meetings in one second must not share a file
            self.meeting = {"id": time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}", "char": self.store.character()["id"],
                            "title": re.split(r"(?<=[.!?])\s", text)[0][:60], "started": now}
            self.emit({"type": "meeting", "meeting": self.meeting})
        self.emit({"type": "transcript", "role": "user", "text": text})
        self.store.log_turn("user", text)
        self.turn_task = asyncio.create_task(self.run_turn(text))

    async def run_turn(self, text: str):
        self.turn_gen += 1
        gen = self.turn_gen
        self.set_state("thinking")
        sentences: asyncio.Queue = asyncio.Queue()
        speaker = asyncio.create_task(self.speak_loop(sentences, gen))
        splitter, reply, touched, started, steps = SentenceSplitter(), "", {}, {}, {}
        try:
            async for kind, val in self.brain.ask(text):
                if kind == "tool_done":  # preview what the finished tools touched
                    for i, err in val:
                        if i in started:
                            ms = round((time.monotonic() - started.pop(i)) * 1000)
                            self.emit({"type": "tool_end", "id": i, "ms": ms, "ok": not err})
                            if i in steps:
                                self.store.log_work(self.brain.char["id"], self.brain.session_id, *steps.pop(i), not err, ms)
                    self.preview([touched.pop(i) for i, _ in val if i in touched], self.brain.char)
                if kind == "delta":
                    reply += val
                    self.emit({"type": "assistant_delta", "text": val})
                    for s in splitter.feed(val):
                        sentences.put_nowait(s)
                elif kind == "tool":
                    name, inp, tool_id = val
                    started[tool_id] = time.monotonic()
                    summary = describe_tool(name, inp if isinstance(inp, dict) else {})
                    summary = summary.replace(str(self.store.workspace(self.brain.char).resolve()) + "/", "")  # workspace-relative
                    if name != "ToolSearch" and not name.startswith("mcp__konuskan__"):  # app plumbing is not work
                        steps[tool_id] = (name, summary)
                    self.emit({"type": "tool", "id": tool_id, "name": name, "summary": summary})
                    if name in PREVIEW_TOOLS and isinstance(inp, dict) and inp.get("file_path"):
                        touched[tool_id] = str(inp["file_path"])
                    if not self.speaking:
                        self.set_state("working", name)
                elif kind == "rate":
                    self.store.save_rate(val)
                    self.emit({"type": "usage", "rate": val})
                    if val["status"] == "rejected":
                        self.error("rate_limit", "Claude kullanım limiti doldu; pencere yenilenince tekrar deneyin.")
                elif kind == "result":
                    sid = self.brain.session_id
                    self.store.log_usage(val["usage"], char=self.brain.char["id"], session=sid)
                    self.emit({"type": "usage", "result": val, "today": self.store.usage_today(),
                               "week": self.store.usage_week(sid)})
                    if val["is_error"] and gen == self.turn_gen:  # a cancelled turn ends as an error; not news
                        code = val.get("api_error_status")
                        msg = LOGIN_HINT if code == 401 else f"Claude hata döndürdü ({code or val['subtype']})."
                        self.error("brain", msg)
        except Exception as e:  # noqa: BLE001 - surface every brain failure, never fail silently
            low = str(e).lower()
            self.error("brain", LOGIN_HINT if ("login" in low or "auth" in low) else f"Claude Code hatası: {e}")
            await self.brain.close()  # reconnect cleanly on the next turn
        finally:
            if gen == self.turn_gen:  # a cancelled turn must not speak its leftovers
                for s in splitter.flush():
                    sentences.put_nowait(s)
            sentences.put_nowait(None)
            await speaker
            if reply.strip():
                self.emit({"type": "transcript", "role": "assistant", "text": reply.strip()})
                self.store.log_turn("assistant", reply.strip())
            if self.state not in ("listening", "transcribing"):
                self.set_state("idle")
            if self.next_char:  # after the goodbye, spoken in the old voice
                cid, self.next_char = self.next_char, None
                asyncio.ensure_future(self.switch(cid))

    def file_event(self, path: str, char: dict | None = None) -> dict:
        """file{path, char, size, text} for a text file inside the character's workspace (default: the active one),
        else file{path, error}. Never reads outside it."""
        char = char or self.store.character()
        root = self.store.workspace(char).resolve()
        p = Path(path).expanduser()
        p = (p if p.is_absolute() else root / p).resolve()
        if not inside(root, {"file_path": str(p)}):
            return {"type": "file", "path": path, "error": "outside"}
        ev = {"type": "file", "path": str(p.relative_to(root)), "char": char["id"]}
        if not p.is_file():
            return {**ev, "error": "missing"}
        ev["size"] = p.stat().st_size  # bytes, shown on the preview tab
        if ev["size"] > PREVIEW_MAX:
            return {**ev, "error": "too_big"}
        try:
            return {**ev, "text": p.read_text(encoding="utf-8")}
        except UnicodeDecodeError:
            return {**ev, "error": "binary"}

    def preview(self, paths: list, char: dict | None = None):
        for path in dict.fromkeys(paths):  # once per file, in order
            ev = self.file_event(path, char)
            if ev.get("error") != "outside":  # Claude may read outside the workspace; that is not previewed
                self.emit(ev)

    async def speak_loop(self, sentences: asyncio.Queue, gen: int):
        """Two stages: synthesize sentence n+1 while sentence n plays. Stops as soon as the turn is cancelled."""
        audio_q: asyncio.Queue = asyncio.Queue(maxsize=2)

        async def synth():
            while (s := await sentences.get()) is not None:
                if self.tts and gen == self.turn_gen:
                    try:
                        if hasattr(self.tts, "stream"):  # Prefetch: synthesis starts now, playback reads it
                            sr = await asyncio.to_thread(lambda: self.tts.sr)  # waits for the model load
                            await audio_q.put((self.tts.stream(s), sr))
                        else:
                            await audio_q.put(await asyncio.to_thread(self.tts.synth, s))
                    except Exception as e:  # noqa: BLE001
                        self.error("tts", f"Seslendirme hatası: {e}", once=True)
            await audio_q.put(None)

        producer = asyncio.create_task(synth())
        try:
            while (item := await audio_q.get()) is not None:
                if gen != self.turn_gen:
                    break
                audio, sr = item
                self.speaking = True
                self.set_state("speaking")
                play = self.player.play_blocking if isinstance(audio, np.ndarray) else self.player.play_stream
                await asyncio.to_thread(play, audio, sr)
                if gen != self.turn_gen:
                    break
                if audio_q.empty():  # nothing queued: the reply paused (a tool or an approval card), so listen again
                    self.speaking = False
                    if self.mic:
                        await asyncio.sleep(0.25)  # echo tail, as below
                        self.mic.drain(); self.endp.reset(); self.vad.reset()
                    self.after_speech()
        finally:
            producer.cancel()
            self.speaking = False
            if self.mic:  # drop audio captured while speaking (echo tail), start clean
                await asyncio.sleep(0.25)
                self.mic.drain(); self.endp.reset(); self.vad.reset()

    async def cancel_turn(self, why: str):
        self.turn_gen += 1  # every speak/flush check of the old turn now fails
        self.player.stop()
        task = self.turn_task
        if not task or task.done():
            return
        self.deny_pending("chat")  # background tasks keep their requests
        try:
            await self.brain.interrupt()
            await asyncio.wait_for(asyncio.shield(task), timeout=8)
        except Exception:  # noqa: BLE001 - interrupt failed or timed out: drop the session, reconnect later
            task.cancel()
            await self.brain.close()
        self.emit({"type": "state", "state": self.state, "detail": f"interrupted: {why}"})

    def on_screen(self, ok: bool):
        if ok:
            self.emit({"type": "screen", "ts": time.time()})
        else:
            self.error("screen_permission", "Ekran kaydı izni yok: Sistem Ayarları > Gizlilik ve Güvenlik > Ekran Kaydı "
                       "bölümünden bu uygulamaya izin verip yeniden başlatın.", once=True)

    # ---------- characters ----------
    def request_switch(self, word: str) -> str:
        """switch_character tool: only records the target; switching inside the turn would cancel the tool's own turn."""
        c = self.store.find_character(word)
        if not c:
            names = ", ".join(x["name"] for x in self.store.characters().values())
            return f"Unknown character '{word}'. Available: {names}."
        if c["id"] == self.brain.char["id"]:
            return f"You already are {c['name']}."
        self.next_char = c["id"]
        return f"Switching to {c['name']} after this reply. Say one short goodbye sentence."

    # ---------- meetings ----------
    def close_meeting(self, sid: str | None):
        m, self.meeting = self.meeting, None
        if m:
            # shortcut: tokens counted from the last 7 days of usage rows; a meeting longer than that undercounts
            # a switch back reuses the session, so count only what came after this meeting started
            self.store.save_meeting({**m, "ended": time.time(), "session_id": sid,
                                     "tokens": self.store.usage_week(sid, m["started"])["session"],
                                     "notes": [n for n in self.store.notes(sid) if n.get("ts", 0) >= m["started"]]})

    async def end_meeting(self):
        """Bitir: the record is saved and the character's next turn starts a fresh Claude session."""
        await self.cancel_turn("meeting end")
        sid = self.brain.session_id
        await self.brain.close()
        self.brain.session_id = None
        self.store.save_session("", self.store.character()["id"])
        self.close_meeting(sid)
        self.emit(self.snapshot())  # clears the notes and the session usage card

    async def save_character(self, msg: dict):
        """Character home form. Editing the active character reconnects it like a switch (prompt, folder, voice)."""
        cid = msg.get("id") if isinstance(msg.get("id"), str) else None
        try:
            str_or_none = lambda k: msg[k] if isinstance(msg.get(k), str) else None  # noqa: E731
            cid, moved = self.store.save_character(cid, msg["name"], str_or_none("prompt") or "", str_or_none("voice"),
                                                   str_or_none("workspace"))
        except ValueError as e:
            self.error("character", str(e))
            return
        if cid == self.brain.char["id"]:
            await self.cancel_turn("character edit")  # first, so the cut turn cannot save the old session again
            if moved:  # the fresh session is a new meeting
                self.close_meeting(self.brain.session_id)
            await self.brain.close()
            await self.apply_voice()
        if moved:  # Claude Code keeps sessions per folder; a resume would not find it
            self.store.save_session("", cid)
        self.emit(self.snapshot())

    async def switch(self, cid: str):
        if cid not in self.store.characters():
            self.error("character", f"Bilinmeyen karakter: {cid}")
            return
        await self.cancel_turn("character switch")
        self.close_meeting(self.brain.session_id)  # a meeting belongs to one character's session
        self.store.set("character", cid)
        await self.brain.close()  # the next turn connects with the new prompt, facts and session
        await self.apply_voice()
        self.emit(self.snapshot())

    async def apply_voice(self):
        if self.tts and hasattr(self.tts, "use"):
            try:
                await asyncio.to_thread(self.tts.use, self.store.character()["voice"])
            except Exception as e:  # noqa: BLE001 - a bad voice name keeps the current voice
                self.error("tts", f"Karakter sesi yüklenemedi: {e}")

    # ---------- permissions ----------
    async def approve(self, tool: str, tool_input: dict, title: str, owner: str = "chat") -> bool:
        """owner "chat" sets the waiting state; a task's request (owner = task id) leaves it alone and waits longer."""
        pid = uuid.uuid4().hex[:12]
        fut = asyncio.get_running_loop().create_future()
        self.pending[pid] = (owner, fut)
        self.opened[pid] = time.monotonic()
        chat = owner == "chat"
        prev = self.state
        if chat:
            self.set_state("waiting", title)
        self.emit({"type": "permission_request", "id": pid, "tool": tool, "title": title,
                   "input": {k: str(v)[:2000] for k, v in tool_input.items()},
                   **({} if chat else {"task": owner, "task_title": self.tasks.tasks[owner]["title"]})})
        try:
            allow = await asyncio.wait_for(fut, timeout=self.store.config[
                "permission_timeout_s" if chat else "task_permission_timeout_s"])
        except asyncio.TimeoutError:
            allow = False
            if chat:
                self.card_closed = time.monotonic()
        finally:
            self.pending.pop(pid, None)
            self.opened.pop(pid, None)
        self.emit({"type": "permission_resolved", "id": pid, "allow": allow})
        if chat:
            self.set_state(prev if prev not in ("waiting", "listening", "transcribing") else "working")
        return allow

    YES = {"evet", "onaylıyorum", "onayla", "onaylıyoruz"}
    NO = {"hayır", "reddet", "reddediyorum", "iptal", "vazgeç", "dur", "yapma", "verme"}
    FILLER = {"izin", "ver", "veriyorum", "lütfen", "bu", "bunu", "buna", "işleme", "et", "ediyorum", "sesli", "sesle", "sesten"}

    def voice_answer(self, text: str) -> bool | None:
        """True/False for a short, explicit yes/no; None for a question, a vague word (tamam, olur) or longer speech."""
        words = re.sub(r"[^\w\s]", " ", text.replace("I", "ı").replace("İ", "i").lower()).split()
        if not words or len(words) > 5 or "?" in text:
            return None
        if any(w in self.NO for w in words):
            return False
        if all(w in self.YES | self.FILLER for w in words) and (
                any(w in self.YES for w in words) or ("izin" in words and ({"ver", "veriyorum"} & set(words)))):
            return True
        return None

    def answer_by_voice(self, text: str, since: float | None = None) -> bool:
        """A yes/no answers the open chat card instead of starting a turn (which would deny it).
        Only a card already shown when the speech began (since; typed text: now) counts, so a late answer
        to a closed card cannot approve the next one."""
        cards = [pid for pid, (o, fut) in self.pending.items() if o == "chat" and not fut.done()]
        allow = self.voice_answer(text)
        if not cards or allow is None:
            return False
        since = time.monotonic() if since is None else since
        ok = [pid for pid in cards if self.opened.get(pid, since) <= since]
        if ok:
            self.emit({"type": "transcript", "role": "user", "text": text})
            self.answer(self.pending[min(ok, key=lambda p: self.opened[p])], allow)
        return True  # a yes/no said before this card appeared answers nothing, and must not deny it either

    def chat_card(self) -> bool:
        return any(o == "chat" and not fut.done() for o, fut in self.pending.values())

    def answer(self, card: tuple, allow: bool):
        if card[0] == "chat":  # stamped now, before approve() resumes: a transcript arriving in between sees it
            self.card_closed = time.monotonic()
        card[1].set_result(allow)

    def deny_pending(self, owner: str):
        for o, fut in list(self.pending.values()):
            if o == owner and not fut.done():
                self.answer((o, fut), False)

    # ---------- background tasks ----------
    def on_task_end(self, t: dict):
        word = "bitti" if t["status"] == "done" else "başarısız oldu"
        self.announcements.append(f"Arka plan görevi {word}: {t['title']}.")
        self.announce_tasks()

    def announce_tasks(self):
        """Speak finished tasks in one sentence, only when nothing else is going on."""
        if not self.announcements or self.state != "idle" or self.speaking or not self.tts:
            return
        q: asyncio.Queue = asyncio.Queue()
        q.put_nowait(speakable(" ".join(self.announcements)))
        q.put_nowait(None)
        self.announcements.clear()
        # claim the speaker now: synthesis takes a moment, and a poll meanwhile must not start a second voice
        self.speaking = True

        async def say():
            await self.speak_loop(q, self.turn_gen)  # speak_loop owns barge-in, mute and mic drain
            if self.state == "speaking":
                self.set_state("idle")
        asyncio.ensure_future(say())

    # ---------- client messages ----------
    async def on_message(self, msg: dict):
        t = msg.get("type")
        if t == "text" and str(msg.get("text", "")).strip():
            await self.start_turn(str(msg["text"]).strip())
        elif t == "open_file" and isinstance(msg.get("path"), str):
            char = self.store.characters().get(msg["char"]) if isinstance(msg.get("char"), str) else None  # a task's files
            self.emit({**self.file_event(msg["path"], char), "open": True})
        elif t == "save_character" and isinstance(msg.get("name"), str):
            await self.save_character(msg)
        elif t == "interrupt":
            await self.cancel_turn("user stop")
        elif t == "end_meeting":
            await self.end_meeting()
        elif t == "permission_reply":
            owner, fut = self.pending.get(msg.get("id"), (None, None))
            if fut and not fut.done():
                self.answer((owner, fut), bool(msg.get("allow")))
        elif t == "start_task" and str(msg.get("prompt", "")).strip():
            prompt = str(msg["prompt"]).strip()
            self.tasks.start(str(msg.get("title") or prompt[:60]), prompt)
        elif t == "stop_task" and isinstance(msg.get("id"), str):
            await self.tasks.stop(msg["id"])
        elif t == "listen":
            self.listening = bool(msg.get("on"))
            self.emit({"type": "listening", "on": self.listening})
        elif t == "ptt":
            if msg.get("down"):
                if self.chat_card():
                    self.player.stop()  # an open card waits: the press may be a spoken answer
                elif self.speaking or (self.turn_task and not self.turn_task.done()):
                    await self.cancel_turn("push-to-talk")
                self.ptt_buf, self.ptt_down, self.ptt_since = [], True, time.monotonic()
                self.set_state("listening")
            elif self.ptt_down:
                self.ptt_down = False
                audio = np.concatenate(self.ptt_buf) if self.ptt_buf else np.zeros(0, np.float32)
                asyncio.create_task(self.handle_audio(audio, self.ptt_since, ptt=True))
        elif t == "set" and msg.get("key") == "character":
            await self.switch(str(msg.get("value")))
        elif t == "set":
            try:
                if msg.get("key") == "mcp_servers":  # a server entry can run any command: config.json only
                    raise KeyError(msg["key"])
                self.store.set(msg["key"], msg["value"])
                if msg["key"] in ("tts", "tts_voice"):
                    self.tts, self.tts_note = make_tts(self.store.config["tts"], self.store.config["tts_voice"])
                    asyncio.create_task(self.check_tts())
                if msg["key"] == "silence_ms" and self.endp:
                    self.endp = Endpointer(silence_ms=int(msg["value"]))
                if msg["key"] in ("model", "load_user_settings"):
                    await self.brain.close()  # new options apply on the next turn
                if msg["key"] == "screen" and msg["value"]:
                    from . import screen  # ask now: macOS lists the app under Screen Recording only after a request
                    if not await asyncio.to_thread(screen.permitted):
                        self.on_screen(False)
                self.emit(self.snapshot())
            except KeyError:
                self.error("config", f"Bilinmeyen ayar: {msg.get('key')}")


# ---------- transport ----------
def make_handlers(engine: Engine, token: str, port_ref: list):
    def allowed_origin(origin):
        if origin is None:
            return True  # non-browser client; still needs the token
        return origin in (f"http://127.0.0.1:{port_ref[0]}", "tauri://localhost", "http://tauri.localhost")

    def process_request(connection, request):
        url = urlparse(request.path)
        if url.path == "/ws":
            if not secrets.compare_digest(parse_qs(url.query).get("token", [""])[0], token):
                return connection.respond(403, "bad token\n")
            if not allowed_origin(request.headers.get("Origin")):
                return connection.respond(403, "bad origin\n")
            return None  # continue the WebSocket handshake
        name = "index.html" if url.path in ("", "/") else url.path.lstrip("/")
        f = (UI_DIR / name).resolve()
        if UI_DIR.resolve() not in f.parents or not f.is_file():
            return connection.respond(404, "not found\n")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        headers = Headers([("Content-Type", ctype), ("Cache-Control", "no-store"),
                           ("Content-Security-Policy", "default-src 'self'; connect-src 'self' ws://127.0.0.1:*")])
        return Response(200, "OK", headers, f.read_bytes())

    async def handler(ws):
        engine.clients.add(ws)
        await ws.send(json.dumps(engine.snapshot(), ensure_ascii=False, default=str))
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(msg, dict):
                    await engine.on_message(msg)
        finally:
            engine.clients.discard(ws)

    return process_request, handler


async def run(port=0, use_mic=True, token=None, open_browser=False, watch_stdin=False):
    store = Store()
    engine = Engine(store, use_mic=use_mic)
    token = token or secrets.token_urlsafe(24)
    port_ref = [port]
    process_request, handler = make_handlers(engine, token, port_ref)
    async with serve(handler, "127.0.0.1", port, process_request=process_request, max_size=2**20) as server:
        port_ref[0] = server.sockets[0].getsockname()[1]
        # first stdout line is the contract with the parent shell
        url = f"http://127.0.0.1:{port_ref[0]}/?token={token}"
        print(json.dumps({"port": port_ref[0], "token": token, "url": url}), flush=True)
        if open_browser:  # dev mode, without the shell
            import webbrowser
            webbrowser.open(url)
        asyncio.create_task(engine.start())
        loop = asyncio.get_running_loop()
        stop = loop.create_future()
        # own handlers: a parent started in the background may have left SIGINT ignored
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: stop.done() or stop.set_result(None))
        if watch_stdin:  # the shell holds our stdin open; EOF means it died, so do not live on as an orphan
            def wait_eof():
                sys.stdin.buffer.read()
                loop.call_soon_threadsafe(lambda: stop.done() or stop.set_result(None))
            threading.Thread(target=wait_eof, daemon=True).start()
        try:
            await stop
        finally:
            await engine.tasks.shutdown()
            if engine.mic:
                engine.mic.stop()
            await engine.brain.close()


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="konuskan-engine")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-mic", action="store_true", help="text only (tests)")
    ap.add_argument("--open", action="store_true", help="open the UI in the default browser")
    ap.add_argument("--watch-stdin", action="store_true", help="exit when stdin closes (set by the shell)")
    a = ap.parse_args()
    try:
        asyncio.run(run(a.port, use_mic=not a.no_mic, token=os.environ.get("KONUSKAN_TOKEN"), open_browser=a.open,
                        watch_stdin=a.watch_stdin))
    except KeyboardInterrupt:
        sys.exit(0)
