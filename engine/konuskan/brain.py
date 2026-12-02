"""The brain: the user's own Claude Code, driven through claude-agent-sdk.

Permissions: never bypass. Read-only tools and the local `remember` tool are auto-allowed;
every other tool call goes to `approve()` (the shell asks the user). See docs/DECISIONS.md §5.
"""
import asyncio
import base64
import os
import shutil
import warnings
from pathlib import Path
from typing import Awaitable, Callable

from claude_agent_sdk import CanUseToolShadowedWarning

# expected: read-only tools are auto-allowed on purpose, only the rest reaches can_use_tool
warnings.filterwarnings("ignore", category=CanUseToolShadowedWarning)

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, PermissionResultAllow,
                              PermissionResultDeny, RateLimitEvent, ResultMessage, StreamEvent, SystemMessage, TextBlock,
                              ToolResultBlock, ToolUseBlock, UserMessage, create_sdk_mcp_server, tool)

# Always free. Read/Glob/Grep are free only inside the workspace (see can_use_tool);
# WebFetch always asks, so a fetched page cannot make it read a key file and send it out unapproved.
AUTO_ALLOW = ["WebSearch", "TodoWrite"]
WORKSPACE_READS = {"Read", "Glob", "Grep"}
SECRET_TOOLS = ("credentials", "payment_cards")  # BrowserOS neo: a misheard "evet" must not hand these out (owner, 2026-11-25)
MEMORY_TOOL = "mcp__konuskan__remember"
LEARN_TOOL = "mcp__konuskan__learn"
TASK_TOOL = "mcp__konuskan__start_task"
SWITCH_TOOL = "mcp__konuskan__switch_character"
SCREEN_TOOL = "mcp__konuskan__look_at_screen"
NOTE_TOOL = "mcp__konuskan__note"
NOTE_KINDS = {"decision", "todo"}

VOICE_RULES = """
You are Konuşkan, a voice-first work companion. Your replies are spoken aloud by a TTS voice.
- Answer in the user's language (default Turkish). Short, natural spoken sentences.
- No markdown, no tables, no bullet symbols, no code in the spoken answer. If you write a file, say its name.
- Keep every answer short: one or two sentences, three at most. Short, clear sentences of about ten words.
- Give the result only. No background, reasons or steps unless the user asks ("neden?", "açıkla", "detay ver").
- For a list (emails, files, results) name at most three items, then say how many more there are.
- Answer first. No greeting, no "tabii", no "umarım yardımcı olur", no recap, no offer of more help at the end.
- Plain short words; a fragment is fine when it is clear. Never drop "değil", "hayır", "sadece" or a number: a lost negation costs more than a saved word.
- Ask one short question when the request is unclear.
- The user's words come from speech recognition and may contain mistakes; infer the intended meaning.
- When the user tells you to remember something (a preference, a fact), call the `remember` tool.
- When the user states a decision or a to-do (e.g. "karar: ...", "yapılacak: ...", "şunu yapalım"), call `note` at once
  (kind "decision" or "todo", one short sentence) without asking; it is only a note, the context does not need to be clear.
  Decisions and to-dos go to `note`, never to `remember`.
- When the user corrects how you work or speak (e.g. "bunu böyle yapma", "saatleri hep böyle söyle"), call `learn`
  with one short rule for next time. Facts about the user go to `remember`, rules about your behaviour to `learn`.
- Before an action that changes files or runs commands, say in one sentence what you will do.
- When the user asks about their screen ("ekranda ne var?"), call `look_at_screen`.
- For long work (research, a report, many steps) call the `start_task` tool with a short title and a complete,
  self-contained prompt, then say in one sentence that it runs in the background and lands in the inbox.
"""

TASK_RULES = """
You are Konuşkan running a background task the user handed off. Nobody watches it live.
- Work it to the end without asking questions; make reasonable assumptions and state them.
- Your final message is the report the user reads in the inbox, in the user's language (default Turkish).
  Markdown is fine. Start with a one-sentence summary.
- Writing files and running commands need the user's approval and may wait a long time. Only do them when the
  task asks for a file; otherwise put everything in the final message.
"""


def find_cli() -> str | None:
    """User override, then the installed `claude`, else None (the SDK's bundled CLI)."""
    return os.environ.get("KONUSKAN_CLAUDE_CLI") or shutil.which("claude")


def persona(char: dict, others: list[str]) -> str:
    """The character's name overrides "Konuşkan" in the rules; the others' names let "Ayşe'ye geç" map."""
    out = f"\nYour name is {char['name']}; use it instead of Konuşkan.\n{char['prompt']}\n"
    if others:
        out += f"Other characters: {', '.join(others)}. When the user asks to switch to one, call `switch_character`.\n"
    return out


def build_system_prompt(facts: list[str], rules: str = VOICE_RULES, lessons: list[str] = ()) -> dict:
    mem = ""
    if facts:
        mem = "\nThings the user asked you to remember:\n" + "\n".join(f"- {f}" for f in facts[-200:])
    if lessons:
        mem += "\nLessons from the user's corrections (follow them):\n" + "\n".join(f"- {x}" for x in lessons[-60:])
    return {"type": "preset", "preset": "claude_code", "append": rules + mem}


def inside(root: Path, tool_input: dict) -> bool:
    """True when every path the read tool targets resolves inside root (no path = cwd = root)."""
    paths = [tool_input[k] for k in ("file_path", "path") if tool_input.get(k)] or [str(root)]
    for p in paths:
        q = Path(p).expanduser()
        q = (q if q.is_absolute() else root / q).resolve()
        if q != root and root not in q.parents:
            return False
    pattern = str(tool_input.get("pattern", ""))
    return not (pattern.startswith(("/", "~")) or ".." in pattern)  # Glob patterns can escape too


def describe_tool(name: str, inp: dict) -> str:
    """One readable line for the approval card and the work steps panel."""
    if inp.get("pattern"):  # Grep/Glob: what and where
        return f"{name}: {str(inp['pattern'])[:200]}" + (f" {str(inp['path'])[:200]}" if inp.get("path") else "")
    for key in ("command", "file_path", "notebook_path", "path", "url"):
        if inp.get(key):
            return f"{name}: {str(inp[key])[:300]}"
    return name


Approver = Callable[[str, dict, str], Awaitable[bool]]


class Brain:
    """task=True: a background task's client. It never resumes, never saves the chat's session id and has no
    start_task tool. on_task(title, prompt) -> id starts a background task (chat brain only).
    on_switch(word) -> reply text records a character switch; the engine applies it after the turn.
    The character is bound when the client connects, so a switch never saves a session or fact under the new one."""

    def __init__(self, store, approve: Approver, on_fact: Callable[[str], None] | None = None,
                 task: bool = False, on_task: Callable[[str, str], str] | None = None,
                 on_switch: Callable[[str], str] | None = None, on_screen: Callable[[bool], None] | None = None,
                 on_note: Callable[[str, str], None] | None = None):
        self.store, self.approve, self.on_fact, self.task, self.on_task = store, approve, on_fact, task, on_task
        self.on_switch, self.on_screen, self.on_note = on_switch, on_screen, on_note
        self.client: ClaudeSDKClient | None = None
        self.session_id = None
        self.char = store.character()

    def _options(self) -> ClaudeAgentOptions:
        cfg = self.store.config
        cid = self.char["id"]

        @tool("remember", "Save a fact or preference the user wants remembered across sessions.", {"fact": str})
        async def remember(args):
            fact = self.store.add_fact(args["fact"], cid)["text"]
            if self.on_fact:
                self.on_fact(fact)
            return {"content": [{"type": "text", "text": f"Saved: {fact}"}]}

        tools, allowed = [remember], [MEMORY_TOOL]
        if not self.task:
            @tool("learn", "Save one short rule for how to behave next time, after the user corrects you.", {"lesson": str})
            async def learn(args):
                text = self.store.add_lesson(str(args["lesson"]), cid)["text"]
                return {"content": [{"type": "text", "text": f"Learned: {text}"}]}
            tools.append(learn)
            allowed.append(LEARN_TOOL)
        if self.on_task and not self.task:
            @tool("start_task", "Run long work in the background; the report lands in the user's inbox.",
                  {"title": str, "prompt": str})
            async def start_task(args):
                tid = self.on_task(str(args["title"])[:80], str(args["prompt"]))
                return {"content": [{"type": "text", "text": f"Started background task {tid}."}]}
            tools.append(start_task)
            allowed.append(TASK_TOOL)
        if self.on_note and not self.task:
            @tool("note", "Record a decision or a to-do the user stated (kind: decision | todo).", {"kind": str, "text": str})
            async def note(args):
                kind, text = str(args.get("kind", "")), str(args.get("text", "")).strip()[:500]
                if kind not in NOTE_KINDS or not text:
                    return {"content": [{"type": "text", "text": "kind must be decision or todo, text non-empty."}],
                            "is_error": True}
                self.on_note(kind, text)
                return {"content": [{"type": "text", "text": f"Noted ({kind}): {text}"}]}
            tools.append(note)
            allowed.append(NOTE_TOOL)
        others = [c["name"] for c in self.store.characters().values() if c["id"] != cid]
        if self.on_switch and not self.task:
            @tool("switch_character", "Switch to another character (name or id); it takes over after this reply.",
                  {"character": str})
            async def switch_character(args):
                return {"content": [{"type": "text", "text": self.on_switch(str(args["character"]))}]}
            tools.append(switch_character)
            allowed.append(SWITCH_TOOL)
        if self.on_screen and not self.task:  # an unwatched task never looks at the screen
            @tool("look_at_screen", "See one frame of the user's main display, when they ask about their screen.", {})
            async def look_at_screen(args):
                return await self._look()
            tools.append(look_at_screen)
            allowed.append(SCREEN_TOOL)

        workspace = self.store.workspace(self.char).resolve()

        async def can_use_tool(name, tool_input, ctx):
            if name.startswith("mcp__") and name.rsplit("__", 1)[-1] in SECRET_TOOLS:  # any server, never by voice
                return PermissionResultDeny(message="Saved passwords and payment cards are off in Konuşkan.")
            if name in WORKSPACE_READS and inside(workspace, tool_input):
                return PermissionResultAllow()
            ok = await self.approve(name, tool_input, ctx.title or describe_tool(name, tool_input))
            return PermissionResultAllow() if ok else PermissionResultDeny(message="The user denied this action.")

        user_settings = bool(cfg["load_user_settings"])
        extra = cfg["mcp_servers"] if isinstance(cfg["mcp_servers"], dict) else {}
        extra = {k: v for k, v in extra.items() if isinstance(v, dict) and k != "konuskan"}
        return ClaudeAgentOptions(
            disallowed_tools=[f"mcp__{k}__{t}" for k in extra for t in SECRET_TOOLS],  # hidden from Claude too
            system_prompt=build_system_prompt([f["text"] for f in self.store.facts(cid)],
                                              TASK_RULES if self.task else VOICE_RULES + persona(self.char, others),
                                              self.store.lessons(cid)),
            allowed_tools=AUTO_ALLOW + allowed,
            mcp_servers={**extra, "konuskan": create_sdk_mcp_server("konuskan", tools=tools)},
            strict_mcp_config=not user_settings,
            setting_sources=["user", "project", "local"] if user_settings else [],
            permission_mode="default",
            can_use_tool=can_use_tool,
            include_partial_messages=True,
            verbatim_prompts=True,  # speech text must never trigger @file expansion or slash commands
            cwd=str(self.store.workspace(self.char)),
            cli_path=find_cli(),
            model=cfg["model"],
            resume=self.store.last_session(cid) if cfg["resume"] and not self.task else None,
            env={"CLAUDE_AGENT_SDK_CLIENT_APP": "konuskan/0.1"},
        )

    async def _look(self) -> dict:
        """The setting is read per call, so turning it off applies at once. on_screen(ok) shows the indicator."""
        from . import screen
        if not self.store.config["screen"]:
            msg = "Screen sharing is off. Tell the user they can turn it on in Settings (Ekranı paylaş)."
        elif not await asyncio.to_thread(screen.permitted):
            self.on_screen(False)
            msg = ("macOS Screen Recording permission is missing. Tell the user to allow this app in System Settings > "
                   "Privacy & Security > Screen Recording, then restart it.")
        else:
            jpeg = await asyncio.to_thread(screen.grab_jpeg)
            self.on_screen(True)
            return {"content": [{"type": "image", "data": base64.b64encode(jpeg).decode(), "mimeType": "image/jpeg"}]}
        return {"content": [{"type": "text", "text": msg}]}

    async def connect(self):
        if not self.task:  # a task keeps the character it was started with
            self.char = self.store.character()
        self.client = ClaudeSDKClient(self._options())
        try:
            await self.client.connect()
        except Exception:
            if self.task or not self.store.config["resume"] or not self.store.last_session(self.char["id"]):
                raise
            # stale or deleted session id: start fresh instead of failing
            self.store.save_session("", self.char["id"])
            self.client = ClaudeSDKClient(self._options())
            await self.client.connect()

    async def close(self):
        if self.client:
            await self.client.disconnect()
            self.client = None

    async def interrupt(self):
        if self.client:
            await self.client.interrupt()

    async def ask(self, text: str):
        """Yields ("delta", str) | ("tool", (name, input, id)) | ("tool_done", [(id, is_error)]) | ("rate", dict) | ("result", dict)."""
        if not self.client:
            await self.connect()
        await self.client.query(text)
        streamed = False
        async for msg in self.client.receive_response():
            if isinstance(msg, SystemMessage) and msg.subtype == "init" and msg.data.get("session_id"):
                self.session_id = msg.data["session_id"]  # known before any tool runs, so notes can be filed under it
                if not self.task:  # saved now too, so a reconnect mid-turn shows this session's notes
                    self.store.save_session(self.session_id, self.char["id"])
            elif isinstance(msg, StreamEvent):
                ev = msg.event
                if msg.parent_tool_use_id is None and ev.get("type") == "content_block_delta" \
                        and ev.get("delta", {}).get("type") == "text_delta":
                    streamed = True
                    yield "delta", ev["delta"]["text"]
            elif isinstance(msg, AssistantMessage) and msg.parent_tool_use_id is None:
                for b in msg.content:
                    if isinstance(b, ToolUseBlock):
                        yield "tool", (b.name, b.input, b.id)
                    elif isinstance(b, TextBlock) and not streamed:
                        yield "delta", b.text  # fallback if the CLI sent no partial events
                if any(isinstance(b, TextBlock) for b in msg.content):
                    yield "delta", "\n"  # separates text of consecutive assistant messages
                streamed = False
            elif isinstance(msg, UserMessage) and msg.parent_tool_use_id is None and isinstance(msg.content, list) \
                    and any(isinstance(b, ToolResultBlock) for b in msg.content):
                # these tools ran (or were denied); their files are now on disk
                yield "tool_done", [(b.tool_use_id, bool(b.is_error)) for b in msg.content
                                    if isinstance(b, ToolResultBlock)]
            elif isinstance(msg, RateLimitEvent):
                i = msg.rate_limit_info
                yield "rate", {"status": i.status, "type": i.rate_limit_type,
                               "utilization": i.utilization, "resets_at": i.resets_at}
            elif isinstance(msg, ResultMessage):
                self.session_id = msg.session_id
                if not self.task:  # a task must not become the chat's resume point
                    self.store.save_session(msg.session_id, self.char["id"])
                yield "result", {"is_error": msg.is_error, "subtype": msg.subtype, "turns": msg.num_turns,
                                 "duration_ms": msg.duration_ms, "usage": msg.usage,
                                 "cost_usd": msg.total_cost_usd, "errors": msg.errors,
                                 "api_error_status": msg.api_error_status}
