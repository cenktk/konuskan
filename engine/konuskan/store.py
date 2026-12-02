"""Local data directory: config, characters, memory (facts + turn log), session ids. Plain JSON/JSONL files."""
import json
import os
import re
import sys
import time
from pathlib import Path

DEFAULTS = {
    "language": "tr",            # "tr", "en" or "auto"
    "stt_model": "small",        # faster-whisper size, or "balbal-v2-manas" / "balbal-v2" (DECISIONS 34)
    "tts": "auto",               # "auto" | "pocket" | "ema" | "say" | "silent" | "none"
    "tts_voice": "Yelda",        # macOS say voice (also the Pocket fallback)
    "pocket_voice": "auto",      # "auto" (<data dir>/voice/ref.wav, else anna) | anna | eve | fantine | charles
    "listen_mode": "always",     # "always" (VAD) | "ptt" (push-to-talk only)
    "wake_word": True,           # True = hands-free turns need "hey konuşkan" / "hey <character name>" (DECISIONS 40)
    "headphones": False,         # True = full duplex, barge-in by voice
    "model": "claude-sonnet-5-5", # Claude model id or alias; None = CLI default (DECISIONS 33)
    "load_user_settings": False, # True = load ~/.claude settings, CLAUDE.md, MCP servers
    "mcp_servers": {},           # extra MCP servers by name, Claude Code format; config.json only, never set over WS
    "resume": True,              # continue the last Claude session on start
    "workspace": None,           # Claude Code cwd; None = <data dir>/workspace
    "permission_timeout_s": 60,
    "task_permission_timeout_s": 900,  # background task approvals wait in the inbox, then deny
    "silence_ms": 700,           # end-of-turn silence
    "character": "konuskan",     # id of characters/<id>.json
    "screen": False,             # True = Claude may look at the main display (DECISIONS 23)
}

DEFAULT_CHAR = "konuskan"
CHAR_ID = re.compile(r"[a-z0-9_-]{1,40}")
VOICES = {"anna", "eve", "fantine", "charles"}  # pocket voices a character may pick (tts.POCKET_VOICES)
ASCII = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def fold(s: str) -> str:
    """Case-fold with Turkish İ/I, for matching spoken names."""
    return s.replace("İ", "i").replace("I", "ı").lower().strip()


def data_dir() -> Path:
    if os.environ.get("KONUSKAN_HOME"):
        d = Path(os.environ["KONUSKAN_HOME"])
    elif sys.platform == "darwin":
        d = Path.home() / "Library/Application Support/Konuskan"
    elif sys.platform == "win32":
        d = Path(os.environ.get("APPDATA", Path.home())) / "Konuskan"
    else:
        d = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "konuskan"
    (d / "memory").mkdir(parents=True, exist_ok=True)
    return d


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


class Store:
    def __init__(self, root: Path | None = None):
        self.root = root or data_dir()
        (self.root / "memory").mkdir(parents=True, exist_ok=True)
        self.cfg_path = self.root / "config.json"
        self.facts_path = self.root / "memory/facts.jsonl"
        self.turns_path = self.root / "memory/turns.jsonl"
        self.work_path = self.root / "memory/work.jsonl"  # finished work steps, for the character home
        self.inbox_path = self.root / "memory/lessons-inbox.jsonl"  # `learn` calls not yet merged into lessons.md
        self.session_path = self.root / "session.json"
        self.config = {**DEFAULTS, **self._read_json(self.cfg_path, {})}

    @staticmethod
    def _read_json(p: Path, default):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return default

    def _write_json(self, p: Path, obj):
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)  # atomic, so a crash never leaves half a config

    def set(self, key: str, value):
        if key not in DEFAULTS:
            raise KeyError(key)
        self.config[key] = value
        self._write_json(self.cfg_path, self.config)

    def workspace(self, char: dict | None = None) -> Path:
        """The character's own folder if set and still there, else the shared one (config, else <data dir>/workspace)."""
        own = (char or self.character()).get("workspace")
        if own:
            try:  # checked again here: the file may have been edited by hand (or by an approved Write)
                return Path(self.check_workspace(own))
            except ValueError:
                pass
        w = Path(self.config["workspace"] or self.root / "workspace").expanduser()
        w.mkdir(parents=True, exist_ok=True)
        return w

    def check_workspace(self, path: str) -> str:
        """A typed work folder. Reads inside it run without asking (DECISIONS 5), so it must be an existing folder
        that is not the home folder, not above it, and not the data dir or above it. Never created here."""
        p = Path(path).expanduser()
        if not p.is_absolute():
            raise ValueError("Klasör tam yol olmalı (/ ile başlamalı).")
        p = p.resolve()
        if not p.is_dir():
            raise ValueError("Böyle bir klasör yok.")
        home, root = Path.home().resolve(), self.root.resolve()
        # samefile, not ==: on a case-insensitive disk /users/x is the home folder but compares unequal
        if any(_same(p, q) for q in (home, *home.parents, root, *root.parents)):
            raise ValueError("Ev klasörü, veri klasörü ya da bunların üstü çalışma klasörü olamaz.")
        ws = root / "workspace"
        # a symlinked workspace could point at memory/ or sessions; only the real folder is exempt
        if any(_same(q, root) for q in p.parents) and (ws.is_symlink() or not any(_same(q, ws) for q in (p, *p.parents))):
            raise ValueError("Veri klasörünün içi çalışma klasörü olamaz.")
        return str(p)

    def _append(self, p: Path, obj):
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def _lines(self, p: Path) -> list[dict]:
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # skip a torn last line instead of losing all memory
        return out

    # characters (P1 step 4): characters/<id>.json = {name, prompt, voice}; voice is a pocket voice or null
    def characters(self) -> dict[str, dict]:
        d = self.root / "characters"
        d.mkdir(exist_ok=True)
        if not (d / f"{DEFAULT_CHAR}.json").exists():
            self._write_json(d / f"{DEFAULT_CHAR}.json", {"name": "Konuşkan", "prompt": "", "voice": None})
        out = {}
        for p in sorted(d.glob("*.json")):
            c = self._read_json(p, None)
            if CHAR_ID.fullmatch(p.stem) and isinstance(c, dict) and isinstance(c.get("name"), str):
                out[p.stem] = {"id": p.stem, "name": c["name"], "prompt": str(c.get("prompt") or ""),
                               "voice": c.get("voice") if isinstance(c.get("voice"), str) else None,
                               "workspace": c.get("workspace") if isinstance(c.get("workspace"), str) else None}
        return out

    def save_character(self, cid: str | None, name: str, prompt: str, voice: str | None, workspace: str | None):
        """New (cid None: id made from the name, never overwriting) or edit (cid must exist; the id stays, since
        facts, sessions and usage are keyed on it). Returns (id, workspace_changed). Raises ValueError for the UI."""
        name, prompt = str(name).strip()[:40], str(prompt or "").strip()[:4000]
        if not name:
            raise ValueError("Ad boş olamaz.")
        if voice not in VOICES:
            voice = None
        ws = self.check_workspace(workspace) if workspace and str(workspace).strip() else None
        chars = self.characters()
        if cid is None:
            base = re.sub(r"[^a-z0-9]+", "-", fold(name).translate(ASCII)).strip("-")[:36] or "karakter"
            cid, n = base, 2
            while cid in chars:
                cid, n = f"{base}-{n}", n + 1
            old = {}
        elif cid in chars:
            old = self._read_json(self.root / "characters" / f"{cid}.json", {})
        else:
            raise ValueError("Bilinmeyen karakter.")
        if not CHAR_ID.fullmatch(cid):
            raise ValueError("Geçersiz karakter kimliği.")
        self._write_json(self.root / "characters" / f"{cid}.json",
                         {**old, "name": name, "prompt": prompt, "voice": voice, "workspace": ws})
        return cid, (old.get("workspace") or None) != ws

    def last_meetings(self) -> dict[str, str]:
        """Title of each character's latest meeting, for the character home."""
        out, d = {}, self.root / "meetings"
        for p in sorted(d.glob("*.json")) if d.exists() else []:  # ids sort by start time
            m = self._read_json(p, None)
            if isinstance(m, dict) and m.get("char"):
                out[m["char"]] = str(m.get("title", ""))
        return out

    def character(self) -> dict:
        chars = self.characters()
        return chars.get(self.config["character"]) or chars[DEFAULT_CHAR]

    def find_character(self, word: str) -> dict | None:
        """By id or name, case-folded; never builds a path from the input."""
        w = fold(word)
        return next((c for c in self.characters().values() if w in (c["id"], fold(c["name"]))), None)

    def add_fact(self, text: str, char: str | None = None) -> dict:
        fact = {"ts": time.time(), "text": text.strip(), **({"char": char} if char else {})}
        self._append(self.facts_path, fact)
        return fact

    def facts(self, char: str | None = None) -> list[dict]:
        """char given: that character's facts plus shared ones (no `char`)."""
        return [f for f in self._lines(self.facts_path) if char is None or f.get("char") in (None, char)]

    # lessons (DECISIONS 41): how to behave, per character; the nightly `konuskan-consolidate` merges the inbox in
    def lessons_path(self, cid: str) -> Path:
        return self.root / "characters" / f"{cid}.lessons.md"  # cid comes from the character file list, never typed

    def add_lesson(self, text: str, char: str) -> dict:
        lesson = {"ts": time.time(), "char": char, "text": text.strip()[:300]}
        self._append(self.inbox_path, lesson)
        return lesson

    def lessons(self, cid: str) -> list[str]:
        """lessons.md bullets, then inbox lessons not merged yet, so a lesson applies before the night run."""
        p = self.lessons_path(cid)
        merged = [ln.lstrip("-* ").strip() for ln in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
        return [x for x in merged if x] + [x["text"] for x in self._lines(self.inbox_path) if x.get("char") == cid]

    def log_turn(self, role: str, text: str):
        self._append(self.turns_path, {"ts": time.time(), "role": role, "text": text})

    def recent_turns(self, n: int = 20) -> list[dict]:
        return self._lines(self.turns_path)[-n:]

    def log_work(self, char: str, session: str | None, name: str, summary: str, ok: bool, ms: int):
        self._append(self.work_path, {"ts": time.time(), "char": char, "session": session, "name": name,
                                      "summary": summary, "ok": ok, "ms": ms})

    def recent_work(self, n: int = 6) -> dict[str, list[dict]]:
        """Latest finished work steps per character, newest first."""
        # shortcut: reads the whole log on every snapshot; trim or index it once it grows past a few MB
        out: dict[str, list[dict]] = {}
        for w in reversed(self._lines(self.work_path)):
            lst = out.setdefault(w.get("char") or DEFAULT_CHAR, [])
            if len(lst) < n:
                lst.append(w)
        return out

    # usage: one JSONL per local day; token counts are per turn (measured), cost is cumulative per CLI
    # process so it is not stored (the PRD card shows tokens and turns only)
    def log_usage(self, usage: dict, source: str = "chat", char: str | None = None, session: str | None = None):
        u = usage or {}
        (self.root / "usage").mkdir(exist_ok=True)
        self._append(self.root / "usage" / f"{time.strftime('%Y-%m-%d')}.jsonl", {
            "ts": time.time(), "source": source, "char": char, "session": session,
            "in": int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0),
            "cache": int(u.get("cache_read_input_tokens") or 0), "out": int(u.get("output_tokens") or 0)})

    def usage_today(self) -> dict:
        rows = self._lines(self.root / "usage" / f"{time.strftime('%Y-%m-%d')}.jsonl")
        return {"turns": len(rows), **{k: sum(r.get(k, 0) for r in rows) for k in ("in", "cache", "out")}}

    def usage_week(self, session: str | None = None, since: float = 0) -> dict:
        """New tokens (input + cache writes + output; cache reads excluded) for the last 7 local days, oldest first,
        per character over those days ("" = rows from before characters were logged) and for one Claude session."""
        days, chars, sess = [], {}, 0
        for back in range(6, -1, -1):
            day = time.strftime("%Y-%m-%d", time.localtime(time.time() - back * 86400))
            rows = self._lines(self.root / "usage" / f"{day}.jsonl")
            new = 0
            for r in rows:
                n = r.get("in", 0) + r.get("out", 0)
                new += n
                chars[r.get("char") or ""] = chars.get(r.get("char") or "", 0) + n
                if session and r.get("session") == session and r.get("ts", 0) >= since:
                    sess += n
            days.append({"day": day, "new": new})
        return {"days": days, "chars": chars, "session": sess}

    # notes: decisions, to-dos and remembered facts of one Claude session (UI notes panel)
    def add_note(self, session: str | None, kind: str, text: str):
        (self.root / "notes").mkdir(exist_ok=True)
        self._append(self.root / "notes" / f"{session or 'none'}.jsonl", {"ts": time.time(), "kind": kind, "text": text})

    def notes(self, session: str | None) -> list[dict]:
        return self._lines(self.root / "notes" / f"{session}.jsonl") if session else []

    def save_meeting(self, m: dict):
        (self.root / "meetings").mkdir(exist_ok=True)
        self._write_json(self.root / "meetings" / f"{m['id']}.json", m)

    def save_rate(self, rate: dict):
        """Keep the last rate event per window type; it does not arrive every turn."""
        p = self.root / "usage" / "rate.json"
        p.parent.mkdir(exist_ok=True)
        self._write_json(p, {**self.rates(), str(rate.get("type")): rate})

    def rates(self) -> dict:
        return self._read_json(self.root / "usage" / "rate.json", {})

    def _sessions(self) -> dict:
        s = self._read_json(self.session_path, {})
        if not isinstance(s, dict):
            return {}
        if "session_id" in s:  # old single-id file belongs to the default character
            return {DEFAULT_CHAR: s["session_id"]}
        return {k: v for k, v in s.items() if isinstance(v, str)}

    def last_session(self, char: str = DEFAULT_CHAR) -> str | None:
        return self._sessions().get(char) or None

    def save_session(self, sid: str, char: str = DEFAULT_CHAR):
        self._write_json(self.session_path, {**self._sessions(), char: sid})
