# PRD — Voice-First Desktop Work Companion

**Working title:** (placeholder — decide a product name before branding)
**Status:** Draft for build handoff
**Owner:** (you)

> Stored as given by the owner on 2026-11-21. Gap decisions: `DECISIONS.md`. Note: `balbal` in §8 is an STT package, not TTS (see `TTS.md`). §1/§6.3/§10 login assumption: see `TERMS.md`.

---

## 1. Summary

A desktop app that behaves as a voice-first work companion. The user talks to it
in natural language; it listens, thinks, and answers out loud. It can also run
longer tasks in the background while the user keeps talking.

The "brain" is the user's own Claude Code installation — the app does not ship its
own model credentials or a backend. Speech recognition and speech synthesis run
locally on the machine. Conversations and memory are stored only on the user's
computer.

This spec is an original design informed by market analysis of existing voice
desktop assistants. Do **not** copy any existing product's code, text, branding, or
prompts. All UI text, prompts, and behavior descriptions below are original.

## 2. Problem & value

- Typing is slower than speaking for short, conversational work requests.
- Existing AI assistants are either browser-tab chat (no mic, no background work)
  or voice apps that upload audio to a cloud service.
- Value proposition: a hands-free companion that (a) understands spoken Turkish and
  English, (b) delegates real work to the user's Claude Code, (c) keeps everything
  local, and (d) works in the background.

## 3. Goals / Non-goals

**Goals (MVP)**
- Talk to the app by voice; get a spoken answer.
- Interrupt the app mid-answer and be heard.
- Remember facts and preferences across sessions.
- Run on the user's own Claude Code (no extra API keys, no own backend).

**Non-goals (explicitly out of MVP)**
- A mobile app.
- Cloud sync or multi-device state.
- A bundled/self-hosted LLM (the brain is Claude Code).
- Billing, accounts, or a SaaS backend.

## 4. Target users

- A single user on their own desktop (macOS first, Windows second).
- Already has Claude Code installed and signed in.
- Comfortable speaking to a computer; wants a hands-free second brain.

## 5. Core concept

Three cooperating parts, all on one machine:

1. **Shell** — a native desktop window. Shows a face/state indicator
   (listening / thinking / speaking), a transcript log, and a settings view.
2. **Engine** — a local process that owns the microphone, speech-to-text (STT),
   text-to-speech (TTS), voice-activity detection (VAD), screen capture, and
   memory. It exposes a local JSON event protocol to the shell.
3. **Brain** — the engine drives Claude Code through its SDK using the user's
   existing login. Every request is a normal Claude Code call on the user's behalf.

The shell and engine talk over a localhost WebSocket with a simple authorization
handshake. Nothing leaves the machine except the Claude Code requests, which go to
the user's own Claude account.

## 6. Functional requirements

Priorities: **P0** = MVP must-have. **P1** = next release. **P2** = later.

### 6.1 Voice capture & turn-taking (P0)
- Capture microphone audio continuously when the user enables "always listening",
  and via push-to-talk otherwise.
- Use VAD to split audio into speech segments and to detect silence at the end of a turn.
- Detect when the user starts speaking **during** the assistant's reply, and
  interrupt: stop playback, stop the in-flight turn, and start listening.
- Echo cancellation: required on Windows (AEC); on macOS accept a headphones-mode
  limitation initially.

### 6.2 Speech-to-text (P0)
- Transcribe speech locally, on CPU, with no cloud STT dependency.
- Support Turkish and English; auto-detect or let the user pick the language.
- Model: a local Whisper-family model (small tier is a good default). The model is
  downloaded once at first run, not shipped in the installer.

### 6.3 Thinking (P0)
- Send the transcript to Claude Code via the official SDK, using the user's own
  login and subscription. No separate API key.
- Support streaming: show partial text as it arrives, and begin speaking before the
  full reply is complete where latency allows.
- The assistant may read/write files and run tools through Claude Code, the same
  way a normal Claude Code session would.

### 6.4 Text-to-speech (P0)
- Speak replies out loud, locally.
- Turkish voices are a hard requirement (the primary audience speaks Turkish).
- A low-latency streaming path is preferred so the first word starts quickly.
- Fallback: if a local TTS model is unavailable, the app degrades gracefully
  (e.g. shows text only) rather than failing.

### 6.5 State indicator / face (P0)
- A visible state machine with at least these states: idle, listening, thinking,
  speaking, working-in-background. The UI reflects the current state in real time.

### 6.6 Memory (P0)
- Persist, locally, at least: user preferences, named facts the user asks it to
  remember, and a rolling log of past turns.
- On a new session, the assistant can recall saved facts.
- Storage is a single local data directory with a documented format.

### 6.7 Background work / delegation (P1)
- The user can start a long task ("research X and write a report") and keep talking.
- The task runs in a background worker; when done, a result lands in an inbox.
- The user can see running tasks and stop one.

### 6.8 Multiple characters (P1)
- Several named characters, each with its own short personality/prompt and memory scope.

### 6.9 Screen / camera vision (P1)
- Optionally share the screen (or camera); frames stay in memory, nothing recorded by default.

### 6.10 Usage & limits (P1)
- Show daily usage (tokens / turns) and any subscription window in one card.
- Respect rate-limit and window signals and surface them clearly.

### 6.11 File preview (P1)
- When the assistant writes or opens a file, show it beside the conversation (Markdown, tables, checklists).

### 6.12 Auto-update (P2)
- Check a release feed, notify the user of a new version, and install on approval.

## 7. Non-functional requirements
- **Latency:** first TTS audio within ~1–2 s of the reply becoming available.
- **Privacy:** STT, TTS, VAD, memory, and meeting notes are local-only. The only outbound traffic is the Claude Code request.
- **Resource bounds:** CPU-only inference; minimum free RAM check; user can trade memory vs. first-word speed.
- **Robustness:** missing Claude Code, mic permission, or models → clear, actionable message, never silent failure.
- **Security:** the shell↔engine localhost channel is authenticated; only the running app may connect.

## 8. Recommended architecture (advisory)
- **Shell:** Tauri v2 (Rust + system webview).
- **Engine:** separate Python 3.12 process: audio I/O (`sounddevice`), VAD, STT (`faster-whisper` + `onnxruntime`, CPU), TTS (Turkish-capable model such as `ema-lightning` and/or `balbal`; `torch` CPU), screen capture (`mss` + `pillow`), memory store.
- **Brain:** `claude-agent-sdk`. Optional alternative provider later (P2).
- **Transport:** localhost WebSocket/HTTP JSON event protocol; typed events.
- **First-run setup:** wizard that verifies Claude Code, installs engine deps (e.g. `uv`), downloads models, requests permissions, registers the background worker.
- Heavy dependencies are fetched at first run, not shipped in the installer.

## 9. Data model (sketch)
Local data directory: `config`, `memory/`, `tasks/`, `usage/`. Plain files (JSON/JSONL). No database server.

## 10. Integration requirements
- **Claude Code:** detect the installed CLI, fail clearly if missing, drive it through `claude-agent-sdk`, allow CLI path override. Never store or log credentials.
- **Models:** cached in a model directory, configurable via env var.

## 11. Security & privacy checklist
- No cloud audio processing. No own backend, accounts, or default telemetry.
- Local transport requires a token; bind to `127.0.0.1` only.
- Screen/camera frames held in memory; disk capture off by default.
- Requests to Claude Code carry the user's own subscription and permissions.

## 12. Platform support
- macOS (Apple Silicon) first (MVP). Windows 10/11 (x64) second. macOS 12+ / Windows 10+.

## 13. Build order
1. Walk skeleton: Tauri shell + engine process + localhost protocol + state indicator. Mic permission handled.
2. STT loop: capture → VAD → local Whisper → transcript shown.
3. Brain: transcript → Claude Code via SDK → streamed text.
4. TTS loop: reply text → local Turkish TTS → playback.
5. Interrupt (barge-in).
6. Memory: persist preferences + facts; recall next session.
7. P1: background tasks/inbox, characters, screen vision, usage card, file preview.
8. P2: auto-update, alternative provider.

Each step ends with an end-to-end test the user can run by speaking a real request.

## 14. Success metrics (MVP)
- End of speech to first TTS audio < ~2 s on a reference machine.
- End-to-end spoken Q&A with zero cloud STT/TTS.
- Interrupt stops the assistant within ~300 ms of the user starting to talk.
- Memory survives a full app restart.

## 15. Out of scope
- Mobile, cloud sync, accounts/billing, own backend, bundled LLM.
- Languages beyond what the chosen STT/TTS models provide.
- GPU-accelerated inference (CPU-only for MVP).

## 16. Open questions for the owner
- Product name and visual identity.
- Push-to-talk vs. always-listening as the default mode.
- Whether Codex (OpenAI) support is wanted at all, and at which priority.
- Windows echo-cancellation tradeoff.
