# P1 plan (PRD §6.7–6.11, build order step 7)

Status: all steps built (README status table). Decisions it relies on: `DECISIONS.md` 18–23.
Order: smallest first, and each step reuses the one before it.
Every step ends with one spoken end-to-end test (PRD §13) and one `tests/selftest.py` check.

## 0. Step-1 leftovers (done)

Done: `.app` bundle with `engine/` + `ui/` resources and the mic text; main window reached and held a conversation; engine exits when the shell dies (DECISIONS 17a).
Still untested: engine page calling setup commands (blocked by `capabilities/setup.json` by design). Screen vision (step 5) needs a signed bundle for a stable Screen Recording grant.

## 1. Usage card (§6.10) — done

Measured: token counts are per turn; `total_cost_usd` is cumulative per CLI process (0.058 then 0.095 $ over two turns), so cost is not stored. Selftest: `usage totals and rate survive reload`, `usage survives restart`.


Have: `usage{rate}` and `usage{result}` events in `server.py`.
Build:
- Check first: are `ResultMessage.usage` and `total_cost_usd` per query or cumulative on a long-lived `ClaudeSDKClient`? Compare two consecutive turns. Sum per-query values; with cumulative values store the difference.
- `usage/YYYY-MM-DD.jsonl`, one line per turn: ts, turns, input/output/cache tokens, cost, source (`chat` or a task id).
- `usage/rate.json`: the last `rate` event per `rate_limit_type`, since it does not arrive every turn.
- Snapshot gets `usage: {today: totals, rate: last}`; the UI shows one card: today's turns and tokens, window status and reset time (TRT).
Test: ask two questions, the card counts 2 turns; restart, the totals stay.

## 2. File preview (§6.11) — done (DECISIONS 29)

Have: `Brain.ask` yields `("tool", name)` only.
Build:
- Yield `("tool", name, input)`. After Write/Edit/Read with a `file_path` inside the workspace (`inside()`), the engine sends `file{path, text}` over the authenticated WebSocket. No new HTTP route: static files have no token check.
- Limit 256 KB, text files only; bigger files send `file{path, too_big}`.
- `ui/preview.js`: escape HTML first, then render headings, lists, checklists, tables, code blocks. About 80 lines, no new dependency (CSP is `'self'`).
- Client message `open_file{path}`, same checks, to reopen a file from the transcript.
Test: "çalışma klasörüne alışveriş listesi yaz" → the list appears beside the chat as a checklist.

## 3. Background tasks and inbox (§6.7) — done (DECISIONS 30)

Build:
- Local MCP tool `start_task(title, prompt)` in the brain, plus a UI button. Claude calls it for long work ("X'i araştırıp rapor yaz") and answers by voice at once.
- `tasks.py`: `TaskRunner`, one `ClaudeSDKClient` per task, max 2 at once, others queue. Same tool policy as chat (`Brain._options` split into a shared builder).
- `tasks/<id>.json`: title, prompt, status (queued/running/done/failed/stopped/interrupted), result text, files written, usage.
- Events: `task{id, title, status}`, `task_result{id, text, files}`. Client: `stop_task{id}`.
- Inbox in the UI: list of finished tasks; a finished task is spoken in one sentence when the engine is idle.
- Fix what reuse would break:
  - Session: tasks never call `save_session`; the foreground resume id stays.
  - Permissions: `pending` keyed by owner (`chat` or task id). `cancel_turn` denies only chat requests. `permission_request` carries `task`. A task request does not set the foreground state to `waiting`.
  - Timeout: task requests wait longer (`task_permission_timeout_s`, default 15 min) and show in the inbox; no answer = deny.
  - Shutdown: `run()` closes task clients too; running tasks are marked `interrupted`.
  - Rate limit `rejected`: running tasks stop as `failed` with the reason; queued tasks stay queued.
- Background indicator: `tasks_running` count in the snapshot and in `state` events, not a new state value.
Test: start a report task by voice, keep chatting, the report lands in the inbox and is previewed (step 2).

## 4. Characters (§6.8) — done (DECISIONS 31)

Build:
- `characters/<id>.json`: name, short prompt, TTS voice. Default `konuskan` is created on first start.
- Config `character`. Facts get a `char` field; a character sees its own facts plus shared ones (`char` missing = shared, so existing facts stay visible).
- `session.json` becomes `{char: session_id}`; old single-id file migrates to the default character.
- Switch = `cancel_turn` + `brain.close()`, then the new prompt and voice apply. Voice command ("Ayşe'ye geç") through a local `switch_character` tool, plus a UI picker.
Test: tell character A a fact, switch to B, B does not know it; back to A, A knows it.

## 5. Screen vision (§6.9) — done (DECISIONS 32)

Prerequisites: `.app` bundle from step 0; a spike that an SDK MCP tool can return image content to Claude.
Build:
- Setting `screen` default off. When on, a local tool `look_at_screen()` grabs one frame (`mss` + `pillow`), scales it to ≤1568 px, and returns it as image content. Frames stay in memory, never written to disk.
- Every capture emits `screen{ts}`; the UI shows a visible indicator.
- New deps: add to `pyproject.toml` and regenerate `uv.lock`, or the shell's `uv sync --frozen` fails on every start.
- Camera: not built (PRD says optional).
Test: "ekranda ne var?" with the setting on → a correct one-sentence description; with it off → Claude says screen sharing is off.

## Out of P1

Auto-update and release repo (P2), alternative provider (P2), OS-level background agent (see DECISIONS 19).
