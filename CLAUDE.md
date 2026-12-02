# Konuşkan: notes for a coding agent

Konuşkan is a Turkish voice-first desktop companion: the user talks, it answers out loud, and the work is done by the user's own Claude Code.
Python engine in `engine/`, static UI in `ui/`, optional Tauri v2 desktop shell in `shell/`. Tested on macOS, Apple Silicon only.

## Set it up ("set this up and run it")

Run these in order. Stop and ask the person at every step marked HUMAN.

1. `uname -sm` must print `Darwin arm64`. Otherwise stop: other systems are not tested.
2. If `uv --version` fails: `brew install uv`.
3. If `claude --version` fails: `curl -fsSL https://claude.ai/install.sh | bash`.
4. HUMAN: sign in to Claude Code (run `claude`, log in). Check with `claude auth status`; it must print `"loggedIn": true`. Never sign in for the user.
5. Install the engine (downloads about 1.3 GB: Python, torch, Whisper and TTS libraries):

   ```bash
   cd engine && uv sync
   ```

6. Verify (see "Self-check" below).
7. Start it from `engine/`. The page opens in the browser:

   ```bash
   uv run konuskan-engine --open
   ```

   The first start downloads the Whisper `small` model (about 460 MB) and the voice. The state label shows "Hazırlanıyor" until it is ready.
8. HUMAN: allow microphone access when macOS asks (it asks for the app that started the engine, e.g. the terminal). Screen recording is asked the first time **Ekran paylaş** is turned on.

## Tell the user this first after start

Hands-free mode needs the wake phrase. Say **"hey konuşkan"** (or "hey" + the character's name), then the command. Without it the app ignores speech. The phrase alone arms the next sentence for 10 seconds.
Push-to-talk (hold Space) and typed text need no phrase. The setting **Uyandırma sözcüğü** turns the requirement off.

## Self-check

```bash
cd engine && KONUSKAN_HOME="$(mktemp -d)" uv run python tests/selftest.py --fast
```

- It must exit with code 0 and print no `FAIL` line.
- Always pass `--fast`. Without it the selftest runs real Claude turns and spends the user's Claude quota. Run the full selftest only when the user asks.
- Use a fresh `KONUSKAN_HOME` each time; a reused folder causes false FAILs. A fresh folder means Whisper `small` (about 460 MB) is downloaded into it again.
- It calls `say -v Yelda`. If `say -v '?' | grep Yelda` prints nothing, the macOS Turkish voice is missing (System Settings > Accessibility > Spoken Content).
- After a change, run this self-check. Shell changes: `cargo test` in `shell/`.

## Rules

- Never run Claude Code with bypass permissions, in the app or while working on it. The engine uses `permission_mode="default"` and approval cards; keep it that way.
- Never put real data in the repo. User data lives in `~/Library/Application Support/Konuskan/` or in `KONUSKAN_HOME` if set (config, characters, memory, meetings, voice, models). Use a temp `KONUSKAN_HOME` for tests so the user's data is not touched.
- Do not edit the user's `~/.claude/settings.json`. The spoken Claude Code notifications need hooks there; they are opt-in and the user adds them (README, "Claude Code notifications").
- `mcp_servers` in `config.json` is hand-edited by the user only: a server entry can run any command.
- Do not commit voices, models or recordings. `ses/`, `research/` and `HANDOFF.md` are git-ignored on purpose.
- Only use a reference voice (`voice/ref.wav`) the user has the rights to.
- `engine/konuskan/clarvia/` is vendored third-party code (Apache-2.0). Do not modify it.
- When the docs and the code disagree, follow the code and tell the user.

## Read more

- `README.md`: install, usage, configuration, troubleshooting, layout.
- `docs/DECISIONS.md`: why each thing is built the way it is (numbered; the code refers to the numbers).
- `docs/TERMS.md`: Anthropic terms check. Read it before sharing a build with other people.
- `docs/PRD.md`, `docs/TTS.md`, `docs/STT.md`: spec and the speech model choices.
