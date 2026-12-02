# Konuşkan

**English** · [Türkçe](README.tr.md)

Voice-first desktop work companion. You talk, it answers out loud, and the work is done by your own Claude Code.
Speech recognition, voice activity detection, speech synthesis and memory run locally.

Coding agents: start with `CLAUDE.md`. Spec: `docs/PRD.md` (pasted PRD) · decisions that fill its gaps: `docs/DECISIONS.md` · TTS choice: `docs/TTS.md` · Anthropic terms check: `docs/TERMS.md`.

## Screenshots

Taken in a wide browser window with demo data; the UI text is Turkish.

| Character home | Meeting: work steps, notes, file preview |
|---|---|
| ![Character home: one card per character with last meeting, tasks and past work](docs/img/home.png) | ![Stage with the face and caption, the work steps panel, notes and a Markdown file preview](docs/img/stage.png) |

![Approval card asking before a Bash command runs, with İzin ver and Reddet buttons](docs/img/approval.png)

## What works, what is not tested

Tested on macOS, Apple Silicon only. The data directory code has Windows and Linux paths, but nothing was run there.

Works, and the self-check (`tests/selftest.py`) has a check for it:

- Speech recognition (VAD, endpointing, Whisper `small`) on `say`-generated Turkish speech; the balbal option and its fallback to Whisper.
- Speech output: sentence splitting, the `say` voice, the fallback from Pocket to `say`, the four shipped voices are readable, stopping playback. The Pocket TTS synthesis and streaming checks run only when `voice/ref.wav` exists in the default data directory; otherwise the self-check prints `SKIP PocketTTS`.
- Wake phrase matching, voice answers to approval cards, dropping Whisper hallucinations.
- Claude Code notifications turned into Turkish sentences.
- Digits spoken as Turkish words, English words respelled.
- Characters, per-character sessions, facts and lessons; the lesson merge; work folder checks.
- File preview, usage counters, notes, background task bookkeeping, extra MCP servers, the screen frame.
- With the full run (no `--fast`): Claude turns over the WebSocket, approval cards, interrupt, background tasks, character switch, facts and usage across a restart.

Recorded in `docs/`, not in the self-check:

- The `.app` bundle builds, reaches the main window and held a multi-turn conversation (`docs/P1-PLAN.md`). Not recorded: which of those turns came by voice and which were typed.
- One live test of a voice approval: hands-free on speakers, a Write card was approved by voice and the file was written (DECISIONS 35).
- Timing with typed turns: text sent to first audio 1.9-4.9 s (DECISIONS 28).

Not tested or not measured:

- PRD §14 latency targets (speech end to first audio < 2 s, interrupt < 300 ms) are not measured with a live mic.
- Voice barge-in (headphones mode) is not tested with a live mic.
- The wake phrase and the spoken notifications have self-check coverage on text only; no live-mic test is recorded.
- The UI plan (`docs/UI-PLAN.md`, steps 1-8) is not checked inside the Tauri WebKit bundle.
- No test verifies that the engine page cannot call the shell's setup commands. It follows from `capabilities/setup.json` listing only the `setup` window.
- English respellings were chosen with Whisper as the listener, not each one by ear (DECISIONS 42).
- Speech recognition gets worse with noise and while the app is talking through speakers (`docs/STT.md`).
- P2 of the PRD is not started.

## Install (a person or a coding agent can follow this)

Tested on macOS, Apple Silicon. A coding agent (Claude Code, Codex) can run steps 1-6; steps marked **you** need the person at the Mac.

1. Check the machine: `uname -sm` must print `Darwin arm64`. Otherwise stop: other systems are not tested.
2. Install `uv` if `uv --version` fails:

   ```bash
   brew install uv
   ```

3. Install Claude Code if `claude --version` fails:

   ```bash
   curl -fsSL https://claude.ai/install.sh | bash
   ```

4. **You:** sign in to Claude Code. Run `claude` in a terminal and log in. `claude auth status` must then print `"loggedIn": true`. An agent must stop here and ask; it cannot sign in for you.
   Terms note: Konuşkan only starts your own Claude Code CLI and never sees your credentials, but Anthropic's rules on using a subscription login through third-party tools are not clear-cut (`docs/TERMS.md`, not legal advice). The documented path is an API key: set `ANTHROPIC_API_KEY` in the environment and Claude Code uses it. Which one you use is your decision.
5. Get the code and install the engine. The first sync downloads about 1.3 GB (Python, torch, Whisper and TTS libraries):

   ```bash
   git clone https://github.com/cenktk/konuskan.git && cd konuskan/engine && uv sync
   ```

6. Self-check without using your Claude quota. It must exit with code 0 and print no `FAIL` line:
   First check the macOS Turkish voice it needs: `say -v '?' | grep Yelda` must print a line. If not, add Yelda in System Settings > Accessibility > Spoken Content.

   ```bash
   KONUSKAN_HOME="$(mktemp -d)" uv run python tests/selftest.py --fast
   ```

7. Start it (from `engine/`). The page opens in the browser:

   ```bash
   uv run konuskan-engine --open
   ```

8. **You:** allow microphone access when macOS asks, and screen recording the first time you turn on **Ekran paylaş**. The first start downloads the Whisper `small` model (about 460 MB) and the voice; the state label shows "Hazırlanıyor" until it is ready.
9. **You:** say **"hey konuşkan"**, then your sentence. In hands-free mode the app ignores speech that does not start with this phrase (see "Wake phrase" below).

The self-check in step 6 downloads Whisper `small` (about 460 MB) into its temporary folder and uses the macOS voice Yelda (`say -v '?' | grep Yelda` must print a line).

Optional desktop window instead of the browser: install Rust (`curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`), then run `cargo run` in `shell/` (details under Run below).

## Run (macOS, Apple Silicon)

Needs: `uv`, Claude Code installed and signed in (`claude`), a microphone.

```bash
cd engine && uv sync
uv run konuskan-engine --open
```

Desktop window instead of the browser (needs Rust; after `uv sync` above):

```bash
cd shell && cargo run
```

The shell first shows a setup window: it checks that Claude Code is installed and signed in (`claude auth status`), finds `uv` or offers to install it, and runs `uv sync` of the engine into `<data dir>/engine-venv` (a no-op when nothing changed). Then it starts the engine and opens the main window. Engine source comes from the app's resources (`KONUSKAN_ENGINE_DIR` overrides). `engine/.venv` stays for the self-check.

The first run downloads the Whisper `small` model (~460 MB) into the data directory.
The engine prints `{"port","token","url"}` on its first stdout line; `--open` opens that URL in the browser.
macOS asks for microphone access for the app that started the engine (Terminal or similar).

Build the desktop `.app` (needs Rust and Node for `npx`), in `shell/`:

```bash
npx @tauri-apps/cli@2.12.6 build --debug
```

The bundle is written to `shell/target/debug/bundle/macos/Konuskan.app`. It carries `engine/` and `ui/` as resources. Debug builds are ad-hoc signed, so macOS may ask for mic permission again after a rebuild.

Keys in the UI: hold **Space** to push-to-talk, **Esc** to stop the assistant.

## Using it

1. **Pick a character.** The app opens on the character home: one card per character with its last meeting, its tasks and its latest work steps (**Geçmiş işler**). **Devam et** opens it, **Düzenle** edits it, **Yeni karakter** adds one (name, description of how it should talk, voice, work folder).
2. **Talk.** Say "hey konuşkan" and then your sentence, or type in the bottom bar and press Enter. The face shows the state (listening, thinking, speaking); the caption shows the reply being spoken, and the line above it what it heard. **Sustur** turns the mic off, **Sözünü kes** (Esc) cuts the reply and keeps listening, **Bas-konuş** in settings switches to push-to-talk.
3. **Watch the work.** The **Çalışma** panel lists each tool Claude Code runs, with a summary and its duration. Writes, commands, web fetches and reads outside the work folder show an approval card first; click it, or for a request from the conversation (not a background task) answer by voice with a short "evet, onaylıyorum" or "hayır". Files it reads or writes open as tabs in the preview; **Odak** hides the side panels, **Küçült** keeps only the face, caption and controls.
4. **Notes.** When you state a decision, a to-do or something to remember, it is filed in the **Karar / Yapılacak / Hafızaya** panel for this meeting. Remembered facts stay with the character across meetings.
5. **Meetings.** The first sentence of a conversation becomes the meeting title, with a timer in the header. **Bitir** saves the meeting (title, duration, tokens, notes) under `meetings/` and the next conversation starts a fresh Claude session.
6. **Background tasks.** **Görev olarak ver** sends the text as a task that runs in the background; the result and its files land in **Görevler**, and the assistant tells you when it is done.
7. **Screen.** **Ekran paylaş** lets Claude look at one frame of the main screen when you ask about it. The frame is never written to disk. macOS asks for screen recording permission the first time.
8. **Usage.** The ring in the bottom bar shows the 5-hour window. Click it for today's new and cached tokens, this meeting's tokens, the last 7 days and a per-character list.

### Wake phrase

The default listening mode is hands-free (`listen_mode` "always") with `wake_word` on. A spoken sentence starts a turn only when it begins with **"hey konuşkan"** or **"hey" + the active character's name** ("hey Ayşe"). The phrase is removed before the text goes to Claude.

- The phrase alone arms the app for 10 seconds: it shows "Dinliyorum, komutu söyleyin." and takes the next sentence as the command.
- Other speech is ignored. When it sounds close to the phrase, a toast shows what was heard.
- Switch it off: Settings (⚙) > untick **Uyandırma sözcüğü ... şart**. Then every sentence it hears starts a turn.
- Not affected: push-to-talk (hold **Space**, or **Bas-konuş** in Settings), typed text, and a spoken yes/no to an open approval card.
- On speakers the mic is ignored while the app speaks. **Kulaklık kipi** (headphones) keeps it open, and any speech then stops the reply.

### Voice answers to approval cards

While an approval card from the conversation is open, a short answer (at most 5 words, no question) answers the card instead of starting a turn. "evet", "onaylıyorum", "onayla" or "izin veriyorum" allows. "hayır", "reddet", "iptal", "vazgeç", "dur", "yapma" or "verme" denies. Vague words ("tamam", "olur", "devam") do neither: the card keeps waiting and a hint shows what was heard. Cards of background tasks are answered by click only. A typed short yes/no answers the card the same way; any other typed text starts a new turn and denies the card.

### How it speaks

- Replies are short by design: the answer first, one to three sentences, details only when you ask.
- Digits, dates, clock times, money and units are turned into Turkish words before speech ("1.250,50 TL" is read "bin iki yüz elli lira elli kuruş"). In a sentence with a digit some acronyms are expanded too ("API" becomes "uygulama programlama arayüzü").
- Known English words are respelled in Turkish letters for the voice ("meeting" is spoken as "miting"). The list is `LEXICON` in `engine/konuskan/english.py`; a word that is not in the list is read the Turkish way. The text on screen is never changed.

### Voice

The default voice backend is Pocket TTS Turkish with a reference voice. With `pocket_voice` "auto" the engine uses `<data dir>/voice/ref.wav` if that file exists, otherwise the shipped voice `anna`. The other shipped voices are `eve`, `fantine` and `charles`; a character can have its own.

To use your own reference recording, save it as `voice/ref.wav` in the data directory. The file must be 16-bit PCM WAV. Restart the engine after a change. Only use a voice you have the rights to.

If Pocket TTS fails, the sentence is spoken with the macOS voice Yelda; without any working voice the app shows text only.

### Lessons

When you correct how a character works or speaks ("bunu böyle yapma"), it saves a short rule with its `learn` tool to `memory/lessons-inbox.jsonl`. The rule applies from the next Claude connection. Rules are per character.

`konuskan-consolidate` merges the inbox into `characters/<id>.lessons.md` (at most 40 rules, the newer rule wins a conflict, the old file is kept as a `.bak-<time>` copy). Run it by hand from `engine/`:

```bash
uv run konuskan-consolidate
```

It makes one `claude -p --model haiku` call per character that has new lessons, so it uses a little of your Claude quota. Running it is optional: unmerged lessons are still used (the prompt carries the last 60 rules of the merged file plus the inbox). To run it nightly, add it to your own scheduler; this repository ships none. There is no lessons editor in the UI: edit the `.lessons.md` file by hand.

### Claude Code notifications (optional, opt-in)

Konuşkan can say when another Claude Code session on your Mac finishes ("<folder> oturumu işini bitirdi.") or waits for approval ("<folder> oturumu izin bekliyor."). It speaks only when idle. This works only if you add hooks yourself; nothing in this repository edits your Claude Code settings.

Add a command hook for the `Stop` event and one for the `Notification` event in your own `~/.claude/settings.json` (see the Claude Code hooks documentation for the file format), both with this command:

```bash
{ cat; echo; } >> "$HOME/Library/Application Support/Konuskan/notify.jsonl"
```

If you set `KONUSKAN_HOME`, write that folder in place of the default one: the engine reads `notify.jsonl` in its data directory. Only text is spoken; nothing in the file is run. The file is deleted at each start. Known: every finished `claude -p` run (cron, scripts) is announced too.

### Work folder

Each character can have its own folder (an existing absolute path). Claude reads inside it without asking. It may not be your home folder or above it, nor the app's data folder; leave it empty to use the shared `workspace/`. Changing it starts a fresh session for that character.

## Configuration

Settings live in `config.json` in the data directory. The Settings panel (⚙) writes the keys marked "UI". Edit the others by hand while the app is closed: the engine reads the file at start and rewrites it on every change made in the UI.

| Key | Default | Meaning |
|---|---|---|
| `language` | `"tr"` | Speech recognition language: `"tr"`, `"en"` or `"auto"`. UI. |
| `stt_model` | `"small"` | faster-whisper size (`small`, `medium`, `large-v3-turbo`), or `"balbal-v2-manas"` / `"balbal-v2"`. Applies after a restart. UI. |
| `tts` | `"auto"` | Voice backend: `"auto"` (pocket, then ema if installed, then say), `"pocket"`, `"ema"`, `"say"`, `"silent"`, `"none"` (text only). |
| `tts_voice` | `"Yelda"` | macOS `say` voice; also the fallback when Pocket fails. |
| `pocket_voice` | `"auto"` | `"auto"` (`<data dir>/voice/ref.wav`, else anna), or `anna`, `eve`, `fantine`, `charles`. Applies after a restart. |
| `listen_mode` | `"always"` | `"always"` (hands-free, voice activity detection) or `"ptt"` (push-to-talk only). UI. |
| `wake_word` | `true` | `true`: hands-free turns need "hey konuşkan" or "hey <character name>". UI. |
| `headphones` | `false` | `true`: full duplex, barge-in by voice. UI. |
| `model` | `"claude-sonnet-5-5"` | Claude model id or alias; `null` = the Claude Code CLI default. UI. |
| `load_user_settings` | `false` | `true`: load your `~/.claude` settings, CLAUDE.md and MCP servers, and the project and local Claude Code settings of the work folder. UI. |
| `mcp_servers` | `{}` | Extra MCP servers by name, in Claude Code format. Hand-edited only: the app refuses to set it over its WebSocket, because a server entry can run any command. |
| `resume` | `true` | Continue the last Claude session on start. |
| `workspace` | `null` | Claude Code working folder; `null` = `<data dir>/workspace`. A character's own folder comes first. |
| `permission_timeout_s` | `60` | Seconds an approval card of the conversation waits before it is denied. |
| `task_permission_timeout_s` | `900` | Seconds an approval of a background task waits in the inbox before it is denied. |
| `silence_ms` | `700` | Silence that ends a spoken turn, in ms. UI. |
| `character` | `"konuskan"` | Id of the active character (`characters/<id>.json`). UI (character picker). |
| `screen` | `false` | `true`: Claude may look at the main display when asked. UI (**Ekran paylaş**). |

Environment variables: `KONUSKAN_HOME` (data directory), `KONUSKAN_MODELS` (where the engine keeps speech recognition models), `KONUSKAN_ENGINE_DIR` (engine source for the shell).

## Troubleshooting

- **It does not answer when you speak.** Start with "hey konuşkan". Check that **Sustur** is not on and that listening is not set to **Bas-konuş**. A toast "Duydum: ..." shows what it heard instead of the phrase.
- **"Hazırlanıyor" stays for a long time.** The first start downloads the Whisper `small` model (about 460 MB) and the voice. Wait for it; later starts do not download.
- **A toast says the mic is silent ("Mikrofon sessiz geliyor").** macOS blocks the microphone. Allow it in System Settings > Privacy & Security > Microphone for the app that started the engine (your terminal, or Konuskan.app). A debug `.app` may need this again after a rebuild.
- **Claude errors, or no reply to typed text.** Run `claude auth status`; it must print `"loggedIn": true`. If not, run `claude` and sign in.
- **It does not hear you while it is talking.** On speakers the mic is off while the app speaks. Press **Esc** (**Sözünü kes**) first, or use headphones and turn on **Kulaklık kipi**.
- **The voice is the plain macOS voice.** Pocket TTS failed and the engine fell back to `say`. The Pocket model and voice are fetched on first use and need the network; restart the engine to try again. A toast ("Pocket TTS yüklenemedi ...") says so when the model failed to load.
- **A new `pocket_voice` or `ref.wav` has no effect.** Restart the engine.
- **The approval card disappears.** A card of the conversation is denied after 60 seconds (`permission_timeout_s`).
- **The self-check prints FAIL.** Use a fresh `KONUSKAN_HOME` folder, and check that the Yelda voice is installed: `say -v '?' | grep Yelda`.

## Self-check

```bash
cd engine && KONUSKAN_HOME="$(mktemp -d)" uv run python tests/selftest.py
```

`--fast` skips the Claude turns: add it to check an install without using your Claude quota. The full run uses a few Haiku turns of your Claude subscription. Use a fresh folder each time: a reused one causes false FAILs. Each fresh folder downloads Whisper `small` (about 460 MB) again. The self-check calls `say -v Yelda`, so the macOS Turkish voice Yelda must be installed.

## Layout

- `engine/konuskan/` — `server.py` (event protocol, turn loop, permissions, meetings), `brain.py` (Agent SDK, spoken-reply rules, app tools: remember, note, learn, tasks, character switch, screen), `tasks.py` (background tasks), `screen.py` (screen frame), `audio.py` (mic, Silero VAD, endpointing, playback), `stt.py` (faster-whisper or balbal), `tts.py` (backends, sentence splitter, `speakable()` text clean-up), `english.py` (English words respelled in Turkish letters for the voice), `clarvia/` (vendored text normalizer: digits, dates, money to Turkish words), `consolidate.py` (the `konuskan-consolidate` lesson merge), `store.py` (data directory, config defaults, characters, lessons, usage, notes).
- `ui/` — static page the engine serves; the Tauri shell loads it from the engine URL.
- `shell/` — Tauri v2 shell: `src/main.rs` (setup commands, engine spawn, SIGTERM on exit, `cargo test`), `setup/` (wizard page), `capabilities/setup.json` (only the setup window gets IPC). `icons/source.svg` is the icon source; regenerate the files with `tauri icon icons/source.svg` and keep only the macOS ones listed in `tauri.conf.json`.

## Data

`~/Library/Application Support/Konuskan/` (override with `KONUSKAN_HOME`): `config.json`, `engine-venv/` (shell-managed Python env), `characters/<id>.json`, `characters/<id>.lessons.md`, `memory/` (facts, turn log, work steps, lessons inbox), `session.json`, `notes/<session>.jsonl`, `meetings/<id>.json`, `tasks/`, `usage/`, `voice/` (your optional `ref.wav`), `models/`, `workspace/` (shared working folder), `notify.jsonl` (only with the optional Claude Code hooks).

## Safety defaults

- Claude Code never runs in bypass mode. Reads inside the workspace run freely; reads outside it, writes, commands and web fetches show an approval card (deny after 60 s). Web search (`WebSearch`) and the to-do list run without a card, so a search query can leave the machine unasked.
- Your `~/.claude` settings, CLAUDE.md and MCP servers are not loaded unless you tick the setting (verified: the session starts with only the app's own `konuskan` MCP server). The one exception is a server you add yourself under `mcp_servers` in `config.json`: every call to its tools shows an approval card, and tools named `credentials` or `payment_cards` are hidden from Claude and denied.
- A screen frame (when **Ekran paylaş** is on) and everything you say to Claude go to your Claude account like any Claude Code conversation. Speech recognition and speech synthesis run on your Mac.
- The local WebSocket is bound to 127.0.0.1 and needs the per-start token; foreign browser origins are rejected.

## License

MIT, see `LICENSE`. One folder is third-party code: `engine/konuskan/clarvia/` is the text normalizer of clarvia-phonemizer 0.1.0 (Apache-2.0, `rules.py` and `turkish.py` unmodified, license in `engine/konuskan/clarvia/LICENSE`). Two lines of the spoken-reply rules are adapted from the caveman skill (JuliusBrussee/caveman, Apache-2.0). Models and voices are not part of this repository; they are downloaded on first use and keep their own licenses: Whisper `small` (MIT), the Turkish Pocket TTS weights `kaanhgunay/pocket-tts-tr` (CC BY 4.0) and the voices anna, eve, fantine and charles from `kyutai/tts-voices` (VCTK, CC BY 4.0). Optional speech recognition: balbal-v2-manas and balbal-v2 by Eray Yapağcı (code Apache 2.0, weights under the balbal Community License 1.1: free for non-commercial use and small businesses; a product built on it must show "Powered by balbal", https://github.com/erayyap/balbal).
