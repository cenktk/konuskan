# UI plan: stage view, notes, meetings (after P1)

Status: all 8 steps built (2026-11-21). Not in the PRD; PRD P2 (auto-update, alternative provider) stays separate.
Order: smallest first; each step reuses the one before it and ships alone.
Every step ends with one `tests/selftest.py` check for the engine part and one look at the real UI in the browser pane
(engine `--open` serves `ui/` on localhost), because the selftest never renders the page.

Already there (no work): Markdown preview with tables and checkboxes (`ui/preview.js`), rate windows with reset time,
per-turn usage log, characters, screen toggle, task inbox, permission cards.

## 1. Work steps panel ("Çalışma") — done

Engine: `tool{name}` becomes `tool{id, name, summary}` (`summary` = existing `describe_tool`, e.g. `Read: src/auth/session.ts`);
on `tool_done` emit `tool_end{id, ms, ok}` (ms from the `tool` event; ok = not denied).
UI: right panel lists the current turn's steps: name, summary, check mark when done, duration. Replaces the
"Araç: …" bubbles in the log.
Test: a turn that reads a file shows one step with summary and a duration.

## 2. Bottom control bar — done

Move the controls from the header to one bar: Sustur (listen on/off), Sözünü kes (interrupt only; today `stop` also
turns listening off), Ekran paylaş (toggles config `screen`, lit while on; replaces the header badge), the text box with
Enter to send, a ring showing the 5-hour window %, and the "Görev olarak ver" button. Settings becomes an icon top right.
No engine change. Camera: not built (DECISIONS 23).

## 3. Stage view and transcript drawer — done

Large face in the middle with rings that pulse while speaking; state label under it. Below it the last user utterance
(small, mic icon) and the reply being spoken (large text, replaced each turn). The full log moves into a "Döküm (n)"
drawer. "Odak" hides the right panel. When a file preview is open the face and caption shrink to a left column.
"Küçült": CSS compact layout first; a small always-on-top window needs shell work (Tauri window API) and is a later item.
No engine change.

## 4. Preview tabs — done

Every opened file becomes a tab (path, size); closing the panel keeps the tabs until the turn log is cleared.
Engine: `file{}` gets `size`.

## 5. Usage drawer — done

Cards: today new tokens, today cache read, this session's new tokens, cache share of input. Bars for 5-hour and weekly
windows with reset time (data exists). Last 7 days of new tokens as bars, from `usage/*.jsonl` (engine adds `week` to the
snapshot). Breakdown per character: `log_usage` gets `char`; older rows count as "önceki".

## 6. Notes panel (Karar / Yapılacak / Hafızaya) — done

Local tool `note{kind: decision | todo, text}`, auto-allowed like `remember`; "Hafızaya" shows the existing `remember`
facts of this session. Stored per session in `notes/<session>.jsonl`, event `note{kind, text}`. One line in
`VOICE_RULES`: record decisions and to-dos the user states.
Test: "karar: ikinci çağrıyı kaldıralım" makes one decision note.

## 7. Meetings ("Toplantı") — done

A meeting = one Claude session with a title, start time and "Bitir". Start: first turn after Bitir (or app start).
Title: the first user sentence, cut to 60 chars (naming by Claude was not built).
Bitir: `cancel_turn` + `brain.close()` + clear the character's saved session id, so the next turn starts fresh;
writes `meetings/<id>.json` {char, title, started, ended, session_id, tokens, notes}. Header shows "<char> TOPLANTIDA",
title and timer. The "bu toplantı" card sums the session's usage rows (no `meeting` field was added).

## 8. Character home — done

Screen shown when no meeting runs: a card per character (face, name, last meeting title, "Devam et"), "Yeni karakter"
and edit (form for name, prompt, voice; engine `save_character`, id made from the name, validated like the file list),
the character's inbox ("<ad>'dan gelenler") and running tasks with model. Task records get `char`.
Per-character work folder ("Klasör seç"): character JSON gets `workspace`; `Store.workspace(char)` feeds the brain,
the read rule (`inside`) and the preview. Folder picking needs the shell's dialog (Tauri) or a typed path.

## Decisions for the owner

- Bitir starts a fresh Claude session: decided by the owner 2026-11-21.
- Per-character work folder: yes, decided by the owner 2026-11-21 (DECISIONS 6).
- Küçült: CSS compact layout now (proposed), real mini window later?

## Out

Camera, command palette (⌘), help page.
