"""Nightly lesson merge (DECISIONS 41): memory/lessons-inbox.jsonl -> characters/<id>.lessons.md.

Run as `konuskan-consolidate` (the dream job calls it). One Claude call per character with new lessons, no tools.
The inbox is moved aside first, so a `learn` call during the run lands in a fresh inbox; on any failure the moved
lessons go back to the inbox and lessons.md stays as it was.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .store import Store

MAX_LESSONS = 40
PROMPT = """You maintain the behaviour rules of a Turkish voice assistant.
Merge the CURRENT rules and the NEW lessons into one list:
- keep the user's language (Turkish) and meaning; one short rule per line;
- drop duplicates; when two rules conflict, the NEW one wins;
- at most {max} rules, most important first.
Reply with the list only, each line starting with "- ", nothing else.

CURRENT:
{current}

NEW:
{new}
"""


def claude_cli() -> str:
    """launchd's PATH has no ~/.local/bin: add the folders the shell adds (DECISIONS 15)."""
    home = Path.home()
    extra = [home / ".local/bin", home / ".claude/local", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    path = os.pathsep.join([os.environ.get("PATH", ""), *map(str, extra)])
    return os.environ.get("KONUSKAN_CLAUDE_CLI") or shutil.which("claude", path=path) or "claude"


def ask_claude(prompt: str, cwd: str) -> str:
    """Haiku, no tools, no MCP, no user settings, nothing saved. cwd = data dir: Konuskan does not announce
    notifications from sessions there (DECISIONS 37)."""
    cmd = [claude_cli(), "-p", "--model", "haiku", "--tools", "", "--strict-mcp-config",
           "--setting-sources", "", "--no-session-persistence", "--disable-slash-commands"]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=180, cwd=cwd)
    if r.returncode != 0:
        raise RuntimeError(f"claude exited {r.returncode}: {r.stderr.strip()[:300]}")
    return r.stdout


def parse(out: str) -> list[str]:
    rules = [ln[2:].strip() for ln in out.splitlines() if ln.startswith("- ") and ln[2:].strip()]
    if not rules or len(rules) > MAX_LESSONS or any(len(x) > 300 for x in rules):
        raise ValueError(f"unusable reply ({len(rules)} rules): {out[:200]!r}")
    return rules


def consolidate(store: Store, ask=ask_claude) -> dict:
    """Returns {char: number of rules written}; raises nothing for one character's failure."""
    inbox, work = store.inbox_path, store.inbox_path.with_suffix(".processing")
    if work.exists():  # a crashed earlier run: its lessons go first
        with inbox.open("a", encoding="utf-8") as f:
            f.write(work.read_text(encoding="utf-8"))
        work.unlink()
    if not inbox.exists():
        return {}
    inbox.replace(work)
    items = store._lines(work)
    done, failed = {}, []
    for cid in sorted({x.get("char") for x in items if x.get("char")}):
        new = [x for x in items if x.get("char") == cid]
        path = store.lessons_path(cid)
        current = path.read_text(encoding="utf-8").strip() if path.exists() else ""
        try:
            rules = parse(ask(PROMPT.format(max=MAX_LESSONS, current=current or "(none)",
                                            new="\n".join(f"- {x['text']}" for x in new)), str(store.root)))
            if current:
                path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}").write_text(current + "\n", encoding="utf-8")
            tmp = path.with_suffix(".tmp")
            tmp.write_text("\n".join(f"- {x}" for x in rules) + "\n", encoding="utf-8")
            tmp.replace(path)
            done[cid] = len(rules)
        except Exception as e:  # keep this character's lessons for the next run
            print(f"[konuskan-consolidate] {cid}: {e}", file=sys.stderr)
            failed += new
    for x in failed:
        store._append(inbox, x)
    work.unlink()
    return done


def main():
    done = consolidate(Store())
    print(f"[konuskan-consolidate] {time.strftime('%Y-%m-%d %H:%M')} merged: {done or 'nothing new'}")


if __name__ == "__main__":
    main()
