"""Background tasks (P1 step 3, DECISIONS 19-20, 30): one Claude client per task inside the engine process.

At most MAX_RUNNING run at once; the rest wait their turn. A task's final message is its report, stored in
<data dir>/tasks/<id>.json. Tasks keep the chat permission policy; their requests wait longer (inbox).
Tasks end when the engine stops and are marked `interrupted`.
"""
import asyncio
import time
import uuid
from pathlib import Path

from .brain import Brain, inside
from .store import DEFAULT_CHAR

MAX_RUNNING = 2
ACTIVE = ("queued", "running")
WRITE_TOOLS = {"Write", "Edit", "MultiEdit"}


class TaskRunner:
    def __init__(self, store, approve, emit, deny, on_end):
        """approve(tool, input, title, owner) -> bool; deny(owner) refuses that owner's open requests;
        on_end(task) runs when a task finishes as done or failed."""
        self.store, self.approve, self.emit, self.deny, self.on_end = store, approve, emit, deny, on_end
        self.dir = store.root / "tasks"
        self.dir.mkdir(exist_ok=True)
        self.tasks: dict[str, dict] = {}
        self.runs: dict[str, asyncio.Task] = {}
        self.slots = asyncio.Semaphore(MAX_RUNNING)
        for p in self.dir.glob("*.json"):
            t = store._read_json(p, None)
            if not isinstance(t, dict) or "id" not in t:
                continue
            if t.get("status") in ACTIVE:  # the engine stopped (or crashed) while it ran
                t["status"] = "interrupted"
                self._save(t)
            self.tasks[t["id"]] = t

    def _save(self, t):
        self.store._write_json(self.dir / f"{t['id']}.json", t)

    def _event(self, t):
        self.emit({"type": "task", "task": t, "tasks_running": self.running()})

    def running(self) -> int:
        return sum(t["status"] == "running" for t in self.tasks.values())

    def listing(self, n=50) -> list[dict]:
        return sorted(self.tasks.values(), key=lambda t: t["created"], reverse=True)[:n]

    def start(self, title: str, prompt: str) -> str:
        t = {"id": uuid.uuid4().hex[:10], "title": title.strip() or prompt[:60], "prompt": prompt,
             "status": "queued", "created": time.time(), "ended": None, "result": "", "files": [],
             "char": self.store.character()["id"], "model": self.store.config["model"]}
        self.tasks[t["id"]] = t
        self._save(t)
        self._event(t)
        self.runs[t["id"]] = asyncio.create_task(self._run(t))
        return t["id"]

    async def stop(self, tid: str):
        t, run = self.tasks.get(tid), self.runs.get(tid)
        if not t or t["status"] not in ACTIVE or not run:
            return
        t["status"] = "stopped"
        self.deny(tid)
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)

    async def shutdown(self):
        """Write `interrupted` first (the shell kills us 3 s after SIGTERM), then stop the clients."""
        for tid, run in list(self.runs.items()):
            if self.tasks[tid]["status"] not in ACTIVE:  # finished, only closing its client
                continue
            self.tasks[tid]["status"] = "interrupted"
            self._save(self.tasks[tid])
            self.deny(tid)
            run.cancel()
        if self.runs:
            await asyncio.wait(list(self.runs.values()), timeout=2)

    def _rate_blocked(self) -> bool:
        now = time.time()
        return any(r.get("status") == "rejected" and (r.get("resets_at") or now + 1) > now
                   for r in self.store.rates().values())

    async def _run(self, t):
        brain = None
        try:
            async with self.slots:
                while self._rate_blocked():  # a used-up window would only fail the next task too
                    await asyncio.sleep(30)
                t["status"] = "running"
                self._save(t)
                self._event(t)
                brain = Brain(self.store, lambda name, inp, title: self.approve(name, inp, title, t["id"]), task=True)
                brain.char = self._char(t)  # the character that started it, not whoever is active when it runs
                text, files = "", []
                async for kind, val in brain.ask(t["prompt"]):
                    if kind == "delta":
                        text += val
                    elif kind == "tool":
                        name, inp, _ = val
                        if name in WRITE_TOOLS and isinstance(inp, dict) and inp.get("file_path"):
                            files.append(str(inp["file_path"]))
                    elif kind == "rate":
                        self.store.save_rate(val)
                        self.emit({"type": "usage", "rate": val})
                        if val["status"] == "rejected":
                            raise RuntimeError("Claude kullanım sınırı doldu.")
                    elif kind == "result":
                        if val.get("usage"):
                            self.store.log_usage(val["usage"], source="task", char=brain.char["id"])
                            self.emit({"type": "usage", "today": self.store.usage_today()})
                        if val["is_error"]:
                            raise RuntimeError(f"Claude hata döndürdü ({val.get('api_error_status') or val['subtype']}).")
                t.update(status="done", result=text.strip(), files=self._existing(files, brain.char))
        except asyncio.CancelledError:
            if t["status"] not in ("stopped", "interrupted"):
                t["status"] = "stopped"
        except Exception as e:  # noqa: BLE001 - a task failure is reported in its record, never raised
            t.update(status="failed", result=str(e) or type(e).__name__)
        finally:
            if brain:
                try:
                    await asyncio.wait_for(brain.close(), 2)
                except BaseException:  # noqa: BLE001 - closing a cancelled client may fail; the record matters more
                    pass
            t["ended"] = time.time()
            self._save(t)
            self.runs.pop(t["id"], None)
            self._event(t)
            if t["status"] in ("done", "failed"):
                self.on_end(t)

    def _char(self, t) -> dict:
        chars = self.store.characters()  # old records have no char; a deleted character falls back
        return chars.get(t.get("char")) or chars[DEFAULT_CHAR]

    def _existing(self, files: list[str], char: dict) -> list[str]:
        """Workspace-relative paths of the written files that exist (a denied write leaves none)."""
        root, out = self.store.workspace(char).resolve(), []
        for f in dict.fromkeys(files):
            p = Path(f).expanduser()
            p = (p if p.is_absolute() else root / p).resolve()
            if inside(root, {"file_path": str(p)}) and p.is_file():
                out.append(str(p.relative_to(root)))
        return out
