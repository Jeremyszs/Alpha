# Alpha (Deskai) — Comprehensive Technical Architecture & Reference

> **MANDATORY RULE FOR EVERY AGENT:**
> This document is the single source of truth for understanding Alpha's codebase.
> **Whenever you add, modify, rename, or remove any module, function, agent tool, WebSocket route, Tauri command, Tauri event, Settings page, Chrome extension command, data file, or `DESKAI_*` environment variable, you MUST update the corresponding section(s) of this file (and `AGENTS.md` if top-level guardrails or commands change) before finishing your task.**
> Treat stale documentation as an incomplete change.

---

## Table of Contents

1. [System Architecture & Process Topology](#1-system-architecture--process-topology)
2. [Repository & Runtime Storage Layout](#2-repository--runtime-storage-layout)
3. [End-to-End Execution Flows](#3-end-to-end-execution-flows)
4. [Python Agent Core Modules (`agent/src/deskai/`)](#4-python-agent-core-modules-agentsrcdeskai)
5. [Audio Subsystem (`agent/src/deskai/audio/`)](#5-audio-subsystem-agentsrcdeskaiaudio)
6. [Agent Tool Registry & Dynamic Routing (`agent/src/deskai/tools/`)](#6-agent-tool-registry--dynamic-routing-agentsrcdeskaitools)
7. [WebSocket Routes & Protocol Contracts](#7-websocket-routes--protocol-contracts)
8. [Tauri v2 Desktop App (`app/`)](#8-tauri-v2-desktop-app-app)
9. [Chrome Extension (`extension/`)](#9-chrome-extension-extension)
10. [Configuration & Environment Variables (`.env`)](#10-configuration--environment-variables-env)
11. [Security Model & Invariants](#11-security-model--invariants)
12. [Development, Testing & Verification Playbook](#12-development-testing--verification-playbook)

---

## 1. System Architecture & Process Topology

Alpha (package name `deskai`) is a Windows-only voice-controlled desktop assistant composed of three processes/runtimes communicating strictly over loopback (`127.0.0.1`) with explicit authentication:

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                     Tauri v2 Desktop App (app/src-tauri)                     │
│  Rust Shell: Tray, Win32 Global Hotkeys, WM_DISPLAYCHANGE, Dock Hit-Test,    │
│  .env Editor, Auto-Updater, Job-Object Child Lifecycle                       │
│                                                                              │
│  Webview Windows (Vite / Vanilla TS):                                        │
│   • overlay + overlay-1..N (index.html)  — click-through, WS_EX_NOACTIVATE   │
│   • settings (settings.html)             — 12 modular pages                  │
│   • command (command.html)               — Spotlight quick-command bar       │
│   • chat (chat.html)                     — floating dock-anchored mini chat  │
└───────────────────────────┬───────────────────────────────┬──────────────────┘
                            │ Tauri IPC (25 commands +      │ Authenticated WS
                            │ 12 events)                    │ ws://127.0.0.1:48765/?token=...
                            │                               │ Origin-checked
                            ▼                               ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                  Python Agent Sidecar (agent/src/deskai/)                    │
│  asyncio loop (agent.py) + UI Bus (bus.py) + LLM Brain (brain.py)            │
│  • Audio threads: Recorder (sounddevice 16kHz), BargeIn, Wake loop,          │
│    Transcriber (faster-whisper / cloud), Speaker (cloud PCM / Piper / SAPI), │
│    SoundCues (earcons)                                                       │
│  • COM_POOL (single STA thread): pywinauto UIA, pycaw volume, WMI brightness │
│  • Tool Registry: 68 built-in tools + dynamic MCP tools (mcpbridge.py)       │
│  • Background: Scheduler loop (1s), WindowWatcher, ProcessRegistry           │
│  • Storage: ~/.deskai/* + .env + mcp.json + agent/adapters + agent/skills    │
└───────────────────────────┬───────────────────────────────┬──────────────────┘
                            │                               │
       OpenAI-compatible    │                               │ Mutual HMAC-SHA256 WS
       HTTPS (LLM/STT/TTS)  │                               │ ws://127.0.0.1:8766/
       + MCP (stdio/HTTP)   │                               │ + Native Messaging
                            ▼                               ▼
                ┌────────────────────┐        ┌────────────────────────────────┐
                │ Cloud / Local LLMs │        │ Chrome MV3 Extension           │
                │ (OpenAI, Gemini,   │        │ "Alpha Bridge" (extension/)    │
                │  Ollama, LM Studio │        │ ID: kmnondacoaocpjcbppnbahjhkamdmida
                │  & MCP Servers)    │        │ • native_host.py (HKCU reg)    │
                └────────────────────┘        │ • background.js (DOM tickets)  │
                                              │ • content.js (Teach Bar)       │
                                              └────────────────────────────────┘
```

### Loopback Ports & Transports
| Endpoint | Owner | Auth & Origin Guard | Config Key |
|---|---|---|---|
| `ws://127.0.0.1:48765/?token=<tok>` | `agent/src/deskai/bus.py` | Per-launch random token (`DESKAI_WS_TOKEN`, passed via env or written to `~/.deskai/ws.json`); `Origin` must be `None`, `http://tauri.localhost`, `https://tauri.localhost`, `tauri://localhost`, or `http://localhost:1420` | `DESKAI_WS_PORT`, `DESKAI_WS_TOKEN` |
| `ws://127.0.0.1:8766/` | `agent/src/deskai/tools/browser.py` | `Origin` must equal `chrome-extension://<DESKAI_BRIDGE_EXTENSION_ID>`; single peer slot; mutual HMAC-SHA256 challenge-response using secret from `~/.deskai/browser-pairing.json` | `DESKAI_BRIDGE_PORT`, `DESKAI_BRIDGE_EXTENSION_ID` |
| Chrome Native Messaging `com.deskai.bridge` | `agent/src/deskai/native_host.py` | HKCU registry manifest (`~/.deskai/chrome-native-host.json`) pinned via `allowed_origins` to fixed extension ID; 4-byte little-endian length-prefixed JSON over stdio | `DEFAULT_BRIDGE_EXTENSION_ID` |
| `http://localhost:1420` | Vite dev server (`app/vite.config.ts`) | Dev-only; `tauri.conf.json` `devUrl` | — |

---

## 2. Repository & Runtime Storage Layout

### Repository Tree
```
Deskai/
├── AGENTS.md                  # Mandatory agent rules, guardrails, quick map, test commands
├── CLAUDE.md                  # Claude Code pointer to AGENTS.md & docs/ARCHITECTURE.md
├── README.md                  # User-facing setup and usage overview
├── PRODUCT.md                 # Product purpose, capabilities, principles
├── DESIGN.md                  # Visual tokens, dock geometry, themes, launch intro
├── .env.example               # Tracked template for .env (used as default by Tauri settings_load)
├── .env                       # Untracked local user configuration (NEVER commit)
├── mcp.example.json           # Template for mcp.json
├── mcp.json                   # Optional local MCP server config (managed by mcpbridge.py)
├── docs/
│   ├── ARCHITECTURE.md        # This file (authoritative technical reference)
│   ├── ROADMAP.md             # Phase status tracker (Phases 0–24)
│   ├── HANDOFF.md             # Chronological session handoff log
│   └── NEXT-UPDATE.md         # Original Phase 1–4 design notes
├── agent/
│   ├── pyproject.toml         # Python >=3.13, uv deps, CLI entrypoints (deskai, deskai-probe, deskai-mics)
│   ├── adapters/              # Per-app Markdown guides (chrome.md, file-explorer.md, notepad.md, spotify.md, vs-code.md)
│   ├── skills/                # Saved JSON tool-call macros created via save_skill
│   ├── src/deskai/            # Python agent package (core + audio/ + tools/)
│   └── tests/                 # 30 unittest modules (run via unittest discover)
├── app/
│   ├── package.json           # Vite 8, TypeScript 7, @tauri-apps/api, lucide, @fontsource-variable/*
│   ├── vite.config.ts         # Multi-page inputs: index.html, settings.html, command.html, chat.html
│   ├── index.html             # Transparent overlay (dock, panel, shelf, glow, ghost, marks, intro)
│   ├── settings.html          # Settings shell (sidebar, pending confirmation banner, page root, savebar)
│   ├── command.html           # Spotlight quick-command bar (520x64)
│   ├── chat.html              # Floating dock-anchored mini chat (344x436)
│   ├── src/                   # Frontend TS/CSS + src/settings/*.ts (14 modular Settings files)
│   ├── tests/settings.test.ts # Node test suite for Settings helpers & bus dispatch
│   └── src-tauri/             # Rust Tauri v2 shell (lib.rs, win.rs, hotkeys.rs, main.rs, tauri.conf.json)
└── extension/
    ├── manifest.json          # MV3 Alpha Bridge manifest with deterministic RSA public key
    ├── background.js          # Service worker: Native Messaging, HMAC WS, DOM inspect/act, challenge detect
    └── content.js             # Closed Shadow DOM Web Workflow Teach Bar
```

### Runtime User Data (`%USERPROFILE%\.deskai\` = `DATA_DIR`)
*Note: Uses `~/.deskai` instead of `%LOCALAPPDATA%` so Windows MSIX virtualization never splits data. `_migrate_data_dir()` in `config.py` copies legacy `%LOCALAPPDATA%\Deskai` on first run.*

| Path | Managed By | Purpose |
|---|---|---|
| `~/.deskai/deskai.log` | `__main__.py` | UTF-8 application log filtered through `SecretRedactingFilter` |
| `~/.deskai/ws.json` | `bus.py` / `lib.rs` | Loopback WS URL + token for `DESKAI_NO_AGENT=1` discovery |
| `~/.deskai/dock.json` | `lib.rs` (`dock_state_load`/`save`) | Persisted dock `{edge, along}` position |
| `~/.deskai/history.jsonl` | `safety.py` | Last 50 completed commands, tool action traces, summaries, undo IDs |
| `~/.deskai/approvals.json` | `safety.py` | Scoped standing approvals (`tool`, `domain`, `workflow`) |
| `~/.deskai/memory.json` | `memory.py` | Personal facts & aliases (capped at 100 entries) |
| `~/.deskai/schedules.json` | `scheduler.py` | One-shot timers/reminders & recurring 5-field cron jobs (capped at 100) |
| `~/.deskai/workflows/<slug>.json` | `workflows.py` | Adaptive recorded & AI-authored workflow playbooks |
| `~/.deskai/profiles.json` | `profiles.py` | Active mode & user profiles (`Default`, `Coding`, `Research`, custom) |
| `~/.deskai/endpoints.json` | `endpoints.py` | Saved custom LLM endpoints (API keys encrypted via Windows DPAPI) |
| `~/.deskai/telemetry.jsonl` | `telemetry.py` | Rolling 500-entry token usage, cache hit %, per-model & voice latency metrics |
| `~/.deskai/vault.bin` | `vault.py` | Windows DPAPI-encrypted local secret vault |
| `~/.deskai/vault-config.json` | `vault.py` | Enabled/disabled toggles for vault providers (`local_dpapi`, `1password`, `bitwarden`, `proton_pass`) |
| `~/.deskai/browser-pairing.json` | `tools/browser.py`, `native_host.py` | Auto-generated `{extensionId, secret, port}` for Chrome Bridge HMAC auth |
| `~/.deskai/chrome-native-host.json` & `.cmd` | `tools/browser.py` | Native Messaging manifest & launcher registered in HKCU |
| `~/.deskai/trash/` | `tools/system.py` | Soft-deleted files & overwrite backups for Undo |
| `~/.deskai/voices/` | `audio/tts.py` | Downloaded Piper `.onnx` voice models |
| `~/.deskai/exports/` | `telemetry.py` | Scrubbed diagnostics zips and portable backup zips |

---

## 3. End-to-End Execution Flows

### 3.1 Voice / Spotlight / Chat Command Lifecycle
1. **Trigger:**
   - **Push-to-Talk:** `Hotkeys` (`pynput`, ignores `injected=True`) fires `ptt_down` → `Recorder.start()`, `bus.state("listening")`, `sound_cues.play("listen_start")`. On release, `ptt_up` stops capture and routes audio.
   - **Wake Word:** `_wake_loop` reads VAD segments from `Recorder.next_segment()`, transcribes via `Transcriber`, fuzzy-matches `DESKAI_WAKE_WORD` (ratio >= 0.75). If a command follows the wake word, calls `start_command(rest)`. If bare wake word, says `"Yes?"` and starts `Recorder.start_auto(pause_seconds=3.0, max_seconds=60.0, require_speech=True)`.
   - **Barge-In:** While `Speaker.speaking` is true, `BargeIn.feed(mic_rms)` compares mic RMS against `Speaker.recent_level(0.25)` using an adaptive echo-gain estimator. After 8 consecutive 30ms blocks (~240ms) above threshold, triggers `Agent.barge_in()` (either capturing a spoken answer to an active confirmation or interrupting speech to capture a new command).
   - **Typed UI:** Spotlight (`command.ts`), Mini Chat (`chat.ts`), or Settings Workflow Run sends `{"type": "command", "text": "..."}` over `bus.py`.
2. **Fast-Path Interception (`Agent.start_command` — 0 LLM tokens):**
   - `STOP_WORDS` (`stop`, `cancel`, `never mind`, `abort`, etc.) → cancels active task, clears command/steer queues, stops TTS.
   - `STOP_WATCH_WORDS` (`stop watching`, etc.) → `window_watcher.stop_all()`.
   - `profiles.parse_mode_command` (`/mode [name]` or `"switch to <name> mode"`) → lists or switches active profile live.
   - `endpoints.parse_model_command` (`/model [name]` or `"switch model to <name>"`) → lists or hot-swaps saved endpoint live.
   - `UNDO_WORDS` (`undo`, `undo that`, etc., inside `_command`) → `safety.pop_undo()`.
3. **Busy Handling (`DESKAI_BUSY_MODE`):**
   - If a task is running: `steer` mode (or explicit `STEER_PREFIX_RE` like `"actually..."`, `"wait, also..."`) appends to `_steer_queue` and injects before the next LLM step; `queue` mode appends to FIFO `_command_queue` and broadcasts `bus.queue(...)`; `interrupt` mode cancels the active task via `_replace_task()`.
4. **Agent Loop (`Agent._command` → `_think_and_act`):**
   - Captures `foreground_info()`, clears old screen marks, speaks `settings.ack_phrase` (unless `silent_ack=True`), acquires `display_awake.hold("command")`.
   - Builds cache-friendly system prompt via `prompt.build(text, foreground)`.
   - Loops up to `settings.max_steps` (default 25):
     - Drains `_steer_queue` into history (and forces tool widening).
     - Runs `_maybe_compact(system)` if history exceeds `compact_max_turns` (20) or `context_limit * compact_threshold` (60%).
     - Selects tool subset via `select_tools(effective_text, foreground, history, settings.vision, step, force_all=widen)`.
     - Sets `brain.set_heavy_turn(step >= 2)` (enables `vision_endpoint_id` / `vision_model` routing for complex multi-step or image turns).
     - Streams `brain.think(...)`: text chunks feed `Sentences` (abbreviation/path-safe splitter with ~80-char first-clause flush) → `Speaker.say()` AND coalesced 20 Hz `bus.caption(..., streaming=True)`.
     - Executes each `ToolCall` via `_execute(call)`: checks `t.risk` → `confirm()`, enables `glow` for UI-driving tools (`drives_ui`, `rung >= 2`, `browser_*`), invokes tool (120s timeout), redacts secrets, wraps `untrusted=True` results in `<untrusted>...</untrusted>`, attaches at most the latest screenshot as an `image_url` user message.
     - If user declines a confirmation, returns `DECLINED`, repairs history, and stops cleanly.
5. **Completion:** Releases `display_awake`, clears `glow`/`ghost`/`progress`, plays `"done"` earcon, persists to `~/.deskai/history.jsonl` (linking any new `UndoEntry.id`), records turn metrics to `~/.deskai/telemetry.jsonl`, broadcasts updated `history`/`telemetry`, and emits a dock `shelf_item` if launched by a scheduled job.

### 3.2 Confirmation & Standing Approval Flow
1. Triggered by `Tool.risk(args)` returning a question string, or directly by `browser_click` / `browser_type` / `browser_tabs(close)` via `browser_bridge.confirm`.
2. `Agent._standing_scope` checks if the action qualifies for a revocable standing approval (`power(sleep)`, `schedule_task(workflow)` pinned to a SHA-256 workflow revision hash, or `browser_type` non-sensitive non-submit pinned to exact HTTP(S) origin via `safety.domain_approval`). Destructive deletes, arbitrary shell commands, and high-risk clicks **never** get standing approvals.
3. If `safety.has_approval(rule)` is True, returns `True` immediately.
4. Otherwise creates `confirm_future` + unique `_confirm_id`, emits `state("confirm")` and `confirm` over `bus.py` (rendered simultaneously in the dock panel `#ask`, Mini Chat `#confirm-bar`, and Settings `#confirmation-panel`), plays `"confirm"` earcon, and speaks the question.
5. Resolves from whichever arrives first:
   - Spoken `"yes"` / `"no"` (via VAD after TTS finishes, or via barge-in while speaking)
   - Click on `Yes` / `No` / `Always allow` sending `confirm_reply` over `bus.py`
   - Timeout (`confirm_timeout + 2` = 10s) → defaults to `False` (deny).

### 3.3 Overlay Click-Through & Multi-Monitor Architecture
- On Windows, each monitor gets a dedicated transparent, borderless, non-activating overlay window (`overlay` for primary, `overlay-1`, `overlay-2`, ... for secondaries), fitted in two Win32 passes (`fit_overlay_window`) to exact physical pixels (height minus 1px to avoid Windows DWM fullscreen-exclusive promotion).
- Every overlay stays click-through (`WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST`).
- The overlay JS (`main.ts`) computes physical-pixel rectangles for interactive surfaces (`hit`: dock silhouette, drag handle, open confirm panel, queue clear row, shelf cards; `near`: proximity wake zone; `capture`: true while dragging or playing launch intro) and sends them to Rust via `invoke("dock_regions", ...)`.
- Rust's `start_dock_poll` runs every 16ms: reads physical cursor via `GetCursorPos`, toggles `win::set_click_through(hwnd, !hit)` only when crossing hit boundaries, emits `dock-cursor` for hover-peek/mascot-gaze, re-asserts `HWND_TOPMOST` every ~1s, and polls `GetAsyncKeyState(VK_ESCAPE)` during launch intro to emit `intro-skip`.
- `win::start_system_listener` runs a hidden top-level Win32 message window (`DeskaiSystemListener`) handling `WM_DISPLAYCHANGE`, `WM_DPICHANGED`, `WM_SETTINGCHANGE`, `WM_DEVICECHANGE` (debounced 180ms + 3s drift guard) to reconcile overlays via `plan_overlay_reconciliation`, plus `WM_HOTKEY` and live `WM_APP_APPLY_HOTKEYS` re-registration.
- `win::watch_visibility` polls `SHQueryUserNotificationState` every 250ms; hides overlays only for `QUNS_RUNNING_D3D_FULL_SCREEN` or `QUNS_PRESENTATION_MODE` (borderless fullscreen keeps dock visible).

---

## 4. Python Agent Core Modules (`agent/src/deskai/`)

| Module | Key Exports / Classes / Functions | Responsibilities |
|---|---|---|
| `__main__.py` | `main()` | Sets Per-Monitor DPI awareness (`SetProcessDpiAwareness(2)`), parses `--text` / `-v`, configures UTF-8 + `SecretRedactingFilter` logging to `deskai.log`, runs `asyncio.run(Agent(text_mode=...).run())`. |
| `config.py` | `Settings`, `settings`, `DATA_DIR`, `ROOT_DIR`, `AGENT_DIR`, `DEFAULT_BRIDGE_EXTENSION_ID`, `DEFAULT_COMMAND_HOTKEY`, `DEFAULT_PANIC_HOTKEY`, path constants (`MEMORY_FILE`, `SCHEDULES_FILE`, `TELEMETRY_FILE`, `VAULT_BIN_FILE`, `VAULT_CONFIG_FILE`, `PROFILES_FILE`, `ENDPOINTS_FILE`, `WORKFLOWS_DIR`, `ADAPTERS_DIR`, `SKILLS_DIR`, `TRASH_DIR`, `VOICES_DIR`, `EXPORTS_DIR`, `MCP_CONFIG`) | Loads `.env` (root then `agent/`), migrates legacy `%LOCALAPPDATA%\Deskai`, exposes every typed `DESKAI_*` knob so no other module reads `os.environ`. |
| `agent.py` | `Agent`, `Sentences`, `LABELS`, `WORKFLOW_CHAT_TOOLS`, `WORKFLOW_CHAT_SYSTEM`, `STOP_WORDS`, `STOP_WATCH_WORDS`, `UNDO_WORDS`, `is_steer_command()`, `_caption_window()`, `_model_error()` | Master orchestrator: startup/wiring, voice/PTT/wake/barge-in handlers, `panic()`, 60-route `on_ui()` WebSocket dispatcher, scoped `_workflow_chat()`, `start_command()` fast-paths & busy modes, `_command()` / `_think_and_act()` / `_execute()` / `_run_skill()`, `confirm()` / `_standing_scope()`, rolling context compaction (`_needs_compaction`, `_maybe_compact`), background `_scheduler_loop()` and `_drain_scheduled_queue()`. |
| `brain.py` | `client`, `reconfigure_client()`, `apply_model_live()`, `think()`, `look()`, `ToolCall`, `Thought`, `ModelTimeout`, `tool_result_message()`, `json_tool_prompt()`, `set_heavy_turn()`, `reset_heavy_turn()`, `estimate_tokens()`, `summarize_history()` | Sole module talking to OpenAI-compatible chat endpoints. Supports streaming native tool calling and `json` fenced-block fallback, automatic `stream_options.include_usage` probing, first-token timeout with 1 retry, automatic failover to `fallback_endpoint_id` on timeout/429/5xx, smart routing to `vision_endpoint_id`/`vision_model` on image or `heavy` turns, and LLM/extractive history compaction. |
| `prompt.py` | `BASE`, `build(command, foreground)` | Builds system prompt in strict static→dynamic order for provider prompt caching: `BASE` → vision-off note → `Environment` → `Personal memory` → `App guides` → `Saved skills` → `Saved workflows` → `Guides for the apps in play` → `Context` (`Now`, `Monitors`, `Foreground`, `Open windows`). |
| `bus.py` | `Bus`, `bus`, `ALLOWED_ORIGINS` | Localhost WebSocket server (`127.0.0.1:48765`) with token + Origin validation, thread-safe `emit()`, typed helpers (`state`, `caption`, `progress`, `recording`, `notification`, `shelf_item`, `watching`, `queue`, `profiles`), and replay of latest state snapshots to newly connected UI windows. |
| `safety.py` | `KNOWN_FOLDERS`, `RISKY_EXT`, `_PRIVATE_PARTS`, `ApprovalScope`, `domain_approval()`, `list_approvals()`, `has_approval()`, `grant_approval()`, `revoke_approval()`, `protect_approvals()`, `resolve()`, `is_allowed()`, `ensure_allowed()`, `is_private_part()`, `has_risky_extension()`, `readable_text_path()`, `UndoEntry`, `UNDO`, `push_undo()`, `has_undo()`, `pop_undo()`, `undo_by_id()`, `record_history()`, `load_history()`, `mark_history_undone()`, `is_secret_env_key()`, `collect_env_secrets()`, `redact_secrets()`, `SecretRedactingFilter` | Central security, path allowlist, standing approvals (`approvals.json`), thread-safe 30-item Undo stack, 50-item atomic `history.jsonl`, and outbound secret/PII redaction (API keys, Bearer tokens, Luhn-valid cards, `.env` secrets). |
| `endpoints.py` | `list_endpoints()`, `get_endpoint_resolved()`, `save_endpoint()`, `delete_endpoint()`, `find_endpoint()`, `mask_api_key()`, `parse_model_command()` | CRUD for up to 50 saved LLM endpoints in `~/.deskai/endpoints.json` with Windows DPAPI API-key encryption, optional `input_cost_per_1m` / `output_cost_per_1m`, and `/model` + voice switch parsing. |
| `profiles.py` | `BUILTIN_PROFILES`, `capture_base_settings()`, `update_base_model()`, `list_profiles()`, `find_profile()`, `get_active_profile()`, `apply_active_profile()`, `set_active_profile()`, `save_profile()`, `delete_profile()`, `parse_mode_command()` | Multi-profile switching (`Default`, `Coding`, `Research`, up to 20 custom) in `~/.deskai/profiles.json`. Overrides persona, endpoint (`endpoint_id` or `base_url`/`model`), voice, and allowlist subset (never widens base allowlist). |
| `memory.py` | `VALID_CATEGORIES`, `list_memories()`, `save_memory()`, `delete_memory()`, `memory_block()` | Atomic JSON personal memory/alias store (`~/.deskai/memory.json`, max 100 entries, case-insensitive key upsert, deterministic sorting for prompt cache stability). |
| `scheduler.py` | `parse_duration_seconds()`, `parse_one_shot()`, `parse_cron()`, `next_cron_run()`, `parse_recurrence()`, `describe_cron()`, `is_recurring_phrase()`, `list_schedules()`, `add_timer()`, `add_schedule()`, `toggle_schedule()`, `cancel_schedule()`, `pop_due_schedules()` | Stdlib-only one-shot duration/clock/ISO parser, 5-field POSIX cron + natural recurrence parser, atomic `~/.deskai/schedules.json` (max 100). Advances recurring jobs past `now` so sleep wakeups never burst. |
| `workflows.py` | `WorkflowRecorder`, `recorder`, `list_workflows()`, `get_workflow()`, `save_workflow()`, `delete_workflow()`, `workflow_index()`, `format_workflow_playbook()`, `distill_trace()`, `sanitize_trace()`, `is_sensitive_control()` | Demonstration recorder (`pynput` mouse/keyboard + `COM_POOL` UIA inspection + Chrome URL polling + password/secret field redaction) and LLM distillation into adaptive playbooks at `~/.deskai/workflows/<slug>.json`. |
| `telemetry.py` | `record_turn()`, `load_telemetry()`, `summarize_telemetry()`, `export_diagnostics()`, `export_backup()`, `import_backup()` | Rolling 500-entry `~/.deskai/telemetry.jsonl` (today/7d totals, cache hit %, per-model token/cost breakdown, avg STT/TTFT/TTS ms), scrubbed diagnostics zip export, and validated portable backup zip/JSON export & import. |
| `vault.py` | `PROVIDER_SPECS`, `dpapi_available()`, `dpapi_protect()`, `dpapi_unprotect()`, `detect_providers()`, `set_provider_enabled()`, `list_local_entries()`, `save_local_entry()`, `delete_local_entry()`, `resolve_secret()` | Password manager connectors (`1password` `op`, `bitwarden` `bw`, `proton_pass` `pass-cli`) + Windows DPAPI local vault (`~/.deskai/vault.bin`). Secrets are resolved locally only and never returned to UI/LLM/logs. |
| `processes.py` | `ManagedProcess`, `ProcessRegistry`, `registry` | Unified thread-safe registry tracking background `shell` processes, active `watcher` jobs, and `scheduled_workflow` runs with scrubbed 40-line output tail, elapsed time, and `stop()` / `stop_all()` / `clear_finished()`. |
| `probe.py` | `MODEL_PRESETS`, `LOCAL_PROVIDERS`, `list_models()`, `detect_local_providers()`, `check_all()`, `probe_tts()`, `probe_stt()`, `main()` (`deskai-probe`) | Provider presets, local Ollama (`11434`) & LM Studio (`1234`) auto-detection, `/v1/models` fetching, explicit model-ID / streaming / tool-calling / vision checks, and Cloud TTS/STT endpoint probes. |
| `hotkeys.py` | `Hotkeys`, `normalize_hotkey()`, `parse_key()` | `pynput` global push-to-talk hold listener and double-Esc panic detector (ignores injected synthetic keys), plus canonical shortcut validator matching Rust `hotkeys.rs`. |
| `awake.py` | `DisplayAwakeGuard`, `display_awake` | Thread-safe lease-keyed `SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED)` guard held during commands, workflow recording, and active watchers; auto-released on idle, panic, or `atexit`. |
| `native_host.py` | `read_message()`, `write_message()`, `load_pairing()`, `handle_once()`, `main()` | Stdlib-only (~30ms startup) Chrome Native Messaging host (`com.deskai.bridge`) returning `{extensionId, secret, port}` from `~/.deskai/browser-pairing.json` over 4-byte length-prefixed stdio. |

---

## 5. Audio Subsystem (`agent/src/deskai/audio/`)

| Module | Key Exports | Behavior & Details |
|---|---|---|
| `recorder.py` | `Recorder`, `RATE=16000`, `BLOCK=480` (30ms) | Single always-open `sounddevice.InputStream` (16kHz float32 mono) with a 1s ring buffer for preroll, adaptive room noise floor, hysteresis VAD, PTT (`start`/`stop`), hands-free auto-stop (`start_auto`), wake-word/confirm segment queue (`next_segment`), `ensure_open()` stream recovery, and `on_block(rms)` hook for barge-in. |
| `stt.py` | `Transcriber`, `vocabulary()`, `collapse_loops()` | Local `faster-whisper` (tries CUDA `float16` with pip `nvidia/*/bin` DLL injection, falls back to CPU `int8`), seeded with Start-menu app vocabulary + `DESKAI_STT_VOCAB`, hallucination-loop collapser. Optional OpenAI-compatible cloud `/audio/transcriptions` with automatic fallback to local Whisper (disables cloud for session after 3 consecutive failures). |
| `tts.py` | `Speaker`, `_Cloud`, `_Piper`, `_Sapi`, `_AudioStream` | Interruptible streaming TTS with 2-thread look-ahead render pool and per-generation cancellation (`stop()` cuts audio within one 50ms block). Cloud `/audio/speech` streams raw 16-bit PCM (or incremental WAV with split-header handling; rejects MP3) chunk-by-chunk directly into `sounddevice.OutputStream`, falling back to local `Piper` (auto-downloads `.onnx` to `~/.deskai/voices/`) or Windows `SAPI.SpVoice`. Tracks `recent_level()` for barge-in echo estimation. |
| `bargein.py` | `BargeIn` | Adaptive echo-gain estimator (`mic_rms / speaker_recent_level`, 90th-percentile stochastic update, 0.75s warmup). Triggers after 8 × 30ms (~240ms) blocks exceeding `gain * out * sensitivity + room_threshold`. |
| `cues.py` | `SoundCues`, `cues`, `synthesize_cue()`, `CUE_NAMES` | Synthesizes <100ms float32 mono earcons (`listen_start`, `confirm`, `done`, `error`, `panic`) with smooth cosine/exponential envelopes in NumPy; non-blocking private `sounddevice` playback in 20ms blocks with instant `stop()` cancellation. Modes: `subtle` (all), `minimal` (`confirm`, `error`, `panic`), `off`. |
| `mics.py` | `find_input()`, `device_name()`, `endpoint_for()`, `health()`, `silent()`, `survey()`, `main()` (`deskai-mics`) | Prefers MME host API (handles 16kHz resampling), inspects Windows mute/volume via `pycaw`, detects virtual test-tone "fake" mics via FFT peak energy concentration, and powers Settings → Listening mic survey. |

---

## 6. Agent Tool Registry & Dynamic Routing (`agent/src/deskai/tools/`)

### 6.1 Tool Infrastructure (`tools/base.py`)
- **`Tool` dataclass:** `name`, `description`, `params`, `required`, `fn`, `rung` (1–4), `risk` (callable returning confirmation question or `None`), `drives_ui` (triggers overlay edge glow), `com_thread` (runs on single STA `COM_POOL` thread), `group`.
- **`Result` dataclass:** `text: str`, `image_b64: str | None = None`, `untrusted: bool = False`.
- **Dynamic Tool Subsetting (`select_tools(command, foreground, history, has_vision, step, force_all=False)`):**
  - Always includes `core`. Strips `rung >= 4` / `group == "vision"` when `has_vision=False`.
  - Adds groups matched by foreground app (`_BROWSER_FG`, `explorer.exe`), command intent regexes (`_BROWSER_RE`, `_FILES_RE`, `_CONTROLS_RE`, `_MARKS_RE`, `_UI_RE`, `_LEARNING_RE`, `_SCHEDULE_RE`, `_WATCH_RE`, `_VAULT_RE`, `\bmcp\b`), and tools used in the last 3 user turns.
  - **Automatic widening:** At `step >= 2`, on `force_all=True` (mid-task steering), or if the model calls an unloaded tool, widens to all allowed tools so the agent is never stranded.
  - **Deterministic order:** Sorted by `(0 if group == "core" else 1, group, name)` for prompt-cache stability.

### 6.2 Complete Built-In Tool Catalog (68 Built-In Tools + Dynamic MCP)

#### `tools/system.py` (17 tools — Apps, Files, Shell, Clipboard)
| Tool | Rung | Group | Confirmation (`risk`) | Untrusted | Notes / Undo |
|---|---|---|---|---|---|
| `open_app(name, args="")` | 1 | `core` | Interpreters/shells or non-empty `args` | No | Built-in `ALIASES`, Start menu `Get-StartApps`, native `.exe`/`.com` only |
| `list_apps(contains="")` | 1 | `core` | None | No | Searches cached Start menu app index |
| `open_path(path)` | 1 | `core` | If `has_risky_extension` | No | Resolves known folders (`downloads`, `desktop`, etc.) & opens via `os.startfile` |
| `open_url(url)` | 1 | `browser` | If non-HTTP(S) scheme | No | Opens in default browser via `os.startfile` |
| `list_dir(path, pattern="*", limit=40)` | 1 | `files` | None | Yes | Allowlist + non-private enforced; newest-first |
| `find_files(query, folder="", modified_within_days=None, limit=20)` | 1 | `files` | None | Yes | Allowlist-only, skips private parts & symlinks, substring or glob, max 50 |
| `extract_archive(path, dest="")` | 1 | `files` | If destination exists | No | `.zip`, `.tar*`, `.7z`/`.rar` (via 7z); rejects path traversal & symlinks; Undo |
| `move_path(src, dest)` | 1 | `files` | If destination file exists | No | Allowlist + overwrite backup to trash; Undo |
| `copy_path(src, dest)` | 1 | `files` | If destination file exists | No | Uses `CopyFile2` on Windows; overwrite backup; Undo |
| `delete_paths(paths)` | 1 | `files` | Always | No | Moves to `~/.deskai/trash/`; protects `approvals.json`; Undo |
| `create_folder(path)` | 1 | `files` | None | No | Allowlist enforced; Undo removes if empty |
| `write_text_file(path, content)` | 1 | `files` | If exists or risky extension | No | Blocks ADS, device names, private paths; backups up to 5MB in RAM or trash; Undo |
| `read_text_file(path)` | 1 | `files` | None | Yes | First 8000 chars via `readable_text_path` |
| `undo_last()` | 1 | `core` | None | No | Executes `safety.pop_undo()` |
| `run_powershell(command, background=False)` | 1 | `core` | Always | Yes (fg) / No (bg) | Registers in `ProcessRegistry`; streams output; 120s fg timeout or async bg |
| `clipboard_read()` | 1 | `core` | None | Yes | `win32clipboard` CF_UNICODETEXT, max 4000 chars |
| `clipboard_write(text)` | 1 | `core` | None | No | Saves prior clipboard text to `UNDO` |

#### `tools/desktop.py` (7 tools — Windows, Keyboard, Monitor Arrangement)
| Tool | Rung | Group | Drives UI | Untrusted | Notes |
|---|---|---|---|---|---|
| `list_windows()` | 2 | `core` | No | Yes | Filters tool windows, DWM cloaked UWP apps (`DWMWA_CLOAKED=14`), and `IGNORED_PROCESSES` |
| `focus_window(window)` | 2 | `core` | Yes | Yes | Restores iconic window, focuses with synthetic Alt tap, returns post-action foreground check |
| `window_action(window, action)` | 2 | `core` | Yes | Yes | `minimize` / `maximize` / `restore` / `close` + post-action verification |
| `press_keys(keys, window="")` | 2 | `core` | Yes | Yes | Sequential combos (e.g. `["ctrl+t"]`) + post-action foreground |
| `type_text(text, window="", enter=False)` | 2 | `core` | Yes | Yes | Types text + optional Enter + post-action foreground |
| `snap_window(window, position)` | 2 | `core` | Yes | Yes | `left`, `right`, `top_left`, `top_right`, `bottom_left`, `bottom_right`, `center`, `maximize`, `next_monitor` using `rcWork` |
| `wait(seconds)` | 1 | `core` | No | No | Clamped `0.1..10` seconds |

#### `tools/controls.py` (9 tools — Everyday PC Controls)
| Tool | Rung | Group | COM Thread | Confirmation | Notes |
|---|---|---|---|---|---|
| `set_volume(level=None, change=None)` | 1 | `system_controls` | Yes | None | `pycaw` master volume 0–100; unmutes if raising |
| `mute(state)` | 1 | `system_controls` | Yes | None | `on` / `off` / `toggle` |
| `set_brightness(level=None, change=None)` | 1 | `system_controls` | Yes | None | WMI `WmiMonitorBrightnessMethods` (laptop displays) |
| `media(action)` | 1 | `system_controls` | No | None | `play_pause` / `next` / `previous` / `stop` media keys |
| `set_dark_mode(mode)` | 1 | `system_controls` | No | None | HKCU `Personalize` + `WM_SETTINGCHANGE` broadcast |
| `open_settings_page(page)` | 1 | `system_controls` | No | None | Launches `ms-settings:*` URI (13 pages) |
| `system_status()` | 1 | `system_controls` | Yes | None | Reports volume/mute, brightness, and `psutil` battery |
| `lock_screen()` | 1 | `system_controls` | No | None | `LockWorkStation()` |
| `power(action)` | 1 | `system_controls` | No | Always (`sleep` allows standing approval) | `sleep`, `restart`, `shutdown`, `sign_out` |

#### `tools/browser.py` (6 tools — Chrome Extension Bridge)
| Tool | Rung | Group | Drives UI | Confirmation | Untrusted | Notes |
|---|---|---|---|---|---|---|
| `browser_open(url="", search="", new_tab=True)` | 1 | `browser` | Yes | None | No | Opens HTTP(S) URL or Google search in Chrome (or default browser fallback) |
| `browser_read(max_chars=4000)` | 1 | `browser` | No | None | Yes | Returns URL, title, visible text, up to 150 numbered elements; pauses on CAPTCHA/2FA/login |
| `browser_click(element=None, text="")` | 1 | `browser` | Yes | Always (Press Guard) | Yes | Inspects DOM first, checks challenge + Press Guard risk categories, acts via single-use ticket |
| `browser_type(text, element=None, label="", submit=False)` | 1 | `browser` | Yes | Always (origin standing approval if non-sensitive & `!submit`) | Yes/No | Inspects DOM first, checks challenge + Press Guard, types via native value setter / `execCommand` |
| `browser_tabs(action, index=None)` | 1 | `browser` | No | On `close` | Yes | `list` / `switch` / `close` verified HTTP(S) tabs |
| `browser_nav(action)` | 1 | `browser` | Yes | None | No | `back`, `forward`, `reload`, `scroll_down`, `scroll_up` |

#### `tools/uia.py` (2 tools), `tools/vision.py` (4 tools), `tools/marks.py` (2 tools)
| Tool | Module | Rung | Group | COM / UI | Untrusted | Notes |
|---|---|---|---|---|---|---|
| `ui_inspect(window, filter="")` | `uia.py` | 3 | `uia` | `com_thread=True` | Yes | Populates `uia._cache` with up to 120 visible controls + Edit/ComboBox values |
| `ui_act(id, action, text="")` | `uia.py` | 3 | `uia` | `com_thread=True`, `drives_ui=True` | Yes | `click`, `double_click`, `set_text`, `toggle`, `select`, `expand`, `focus` + post-action readback |
| `screenshot(annotate=True, monitor="active")` | `vision.py` | 4 | `vision` | No | Yes | Captures monitor (`active`/`primary`/`all`/`1`..`N`), resizes max 1280px wide, draws Set-of-Mark `[1]`..`[60]` UIA boxes + legend |
| `vision_click(target, button="left", double=False, monitor="active")` | `vision.py` | 4 | `vision` | `drives_ui=True` | No | One-shot `brain.look()` coordinate lookup + 350ms ghost cursor preview + click |
| `click_at(x, y, button="left", double=False)` | `vision.py` | 4 | `vision` | `drives_ui=True` | No | Maps last screenshot coords to physical screen px + ghost cursor + click |
| `scroll(direction, amount=5, x=None, y=None)` | `vision.py` | 4 | `vision` | `drives_ui=True` | No | Mouse wheel scroll at pointer or screenshot coordinates |
| `mark_screen(marks, auto_next=False)` | `marks.py` | 1 | `marks` | No | No | Draws up to 8 rings/badges/notes (`point` blue, `problem` orange) across virtual desktop; resolves by UIA `id` → screenshot `x,y,w,h` → vision `target`; `_Watcher` auto-dismisses on click/scroll/move/focus/60s and optionally triggers `on_auto_next` after 0.6s |
| `clear_marks()` | `marks.py` | 1 | `marks` | No | No | Stops `_Watcher` & clears overlay marks |

#### `tools/skills.py` (4), `tools/workflows.py` (7), `tools/memory.py` (3), `tools/scheduler.py` (4), `tools/watcher.py` (2), `tools/vault.py` (1), `tools/mcpbridge.py` (dynamic)
| Tool | Module | Rung | Group | Confirmation | Untrusted | Notes |
|---|---|---|---|---|---|---|
| `get_app_guide(app)` | `skills.py` | 1 | `learning` | None | Yes | Reads `agent/adapters/<slug>.md` |
| `save_app_guide(app, content)` | `skills.py` | 1 | `learning` | Always | No | Creates/replaces `agent/adapters/<slug>.md` |
| `save_skill(name, description, steps, params=None)` | `skills.py` | 1 | `learning` | Always | No | Saves tool-call macro to `agent/skills/<slug>.json` (blocks recursive skills) |
| `run_skill(name, params=None)` | `skills.py` | 1 | `learning` | Per-step in `Agent._run_skill` | Yes | Expands placeholders and runs each step through `Agent._execute` with progress |
| `list_workflows()` | `workflows.py` | 1 | `learning` | None | Yes | Lists saved adaptive workflows |
| `get_workflow(name)` | `workflows.py` | 1 | `learning` | None | Yes | Reads full JSON definition |
| `start_workflow_recording()` | `workflows.py` | 1 | `learning` | None | No | Starts `WorkflowRecorder`, acquires display-awake, shows dock & Chrome Teach Bar |
| `stop_workflow_recording(hint="")` | `workflows.py` | 1 | `learning` | None | Yes | Stops recorder, distills trace via LLM into unsaved draft (`workflow_draft`) |
| `save_workflow(name, description, steps, preconditions=None, params=None, old_name="")` | `workflows.py` | 1 | `learning` | Always | No | Saves/renames workflow JSON and broadcasts `workflows` |
| `delete_workflow(name)` | `workflows.py` | 1 | `learning` | Always | No | Deletes workflow JSON and broadcasts `workflows` |
| `run_workflow(name, params=None)` | `workflows.py` | 1 | `learning` | Per-step during execution | Yes | Formats adaptive playbook for the agent loop |
| `remember_fact(key, value, category="general")` | `memory.py` | 1 | `learning` | None | No | Upserts personal fact/alias and broadcasts `memory` |
| `forget_fact(key)` | `memory.py` | 1 | `learning` | None | No | Deletes fact by id/key and broadcasts `memory` |
| `list_memories(category="", query="")` | `memory.py` | 1 | `learning` | None | Yes | Lists/searches saved memories |
| `set_timer(label, minutes=None, seconds=None, hours=None, at="")` | `scheduler.py` | 1 | `learning` | None | No | Creates one-shot reminder/timer |
| `schedule_task(label, schedule, kind="", workflow="", command="", message="")` | `scheduler.py` | 1 | `learning` | For `workflow`/`command` | No | One-shot or recurring cron/natural schedule |
| `list_schedules(include_disabled=True)` | `scheduler.py` | 1 | `learning` | None | Yes | Lists timers & recurring jobs |
| `cancel_schedule(identifier)` | `scheduler.py` | 1 | `learning` | None | No | Cancels by id or label |
| `watch_window(window, condition="", mode="stabilize", poll_seconds=4, timeout_minutes=60)` | `watcher.py` | 2 | `learning` | None | Yes | Zero-LLM background watcher (`text_match` UIA on `COM_POOL` or `stabilize` dHash+pixel diff); registers in `ProcessRegistry` |
| `stop_watching(window="")` | `watcher.py` | 1 | `learning` | None | No | Stops matching or all watchers |
| `fill_secret(entry_name, target="focused", field="password", provider="", submit=False)` | `vault.py` | 1 | `vault` | Always | Chrome: Yes / Desktop: No | Resolves credential locally and injects into focused desktop field or Chrome element; secret never logged or returned to LLM |
| `mcp_<server>_<tool>(...)` | `mcpbridge.py` | 1 | `mcp` | Always unless tool in `safe_tools` | Yes | Dynamically registered from `mcp.json` (`stdio`, `http`, `sse` transports) |

---

## 7. WebSocket Routes & Protocol Contracts

### 7.1 UI Bus (`ws://127.0.0.1:48765/?token=<token>`)

Implemented in `agent/src/deskai/bus.py` (server) and dispatched in `agent/src/deskai/agent.py` (`Agent.on_ui`).
On new connection, `Bus._handler` immediately replays: `_last_state`, `_last_extension`, plus active `_last_confirm`, `_last_recording`, `_last_watching`, `_last_queue`, and `_last_profiles`.
Incoming `panic` messages are awaited synchronously; all other messages are spawned concurrently via `Bus._track`.

#### UI → Agent Messages (60 routes)

| Category | `type` | Payload Fields | Behavior |
|---|---|---|---|
| **Core Control** | `panic` | — | Stops active task, TTS, cues, recording, watchers, shell processes, queues, marks, glow, ghost, display-awake. |
| | `command` | `text: str` | Runs `Agent.start_command(text)` (fast-paths, busy mode, or agent loop). |
| | `clear_queue` | — | Clears pending FIFO command queue without stopping active task. |
| | `set_session_prefs` | `busy_mode?`, `context_limit?` | Updates `settings.busy_mode` / `settings.context_limit` live. |
| | `status` | — | Emits `extension` connection status & `bridge_port`. |
| **Confirmations & Approvals** | `confirm_reply` | `id: str`, `decision: "yes"\|"no"\|"always"` | Resolves active `confirm_future`; `"always"` persists standing rule. |
| | `get_approvals` | — | Emits `approvals`. |
| | `revoke_approval` | `id: str` | Removes one approval and emits `approvals`. |
| | `revoke_all_approvals` | — | Clears all approvals and emits `approvals`. |
| **Audio & Voice** | `list_mics` | — | Runs `mics.survey(0.35)` and emits `mics`. |
| | `test_voice` | `text?` | Speaks test phrase via `tts.say()` and emits `voice_result`. |
| | `preview_cue` | `cue?`, `volume?`, `mode?` | Forces playback of an earcon preview. |
| | `set_sound_cues` | `mode?`, `volume?` | Updates earcon mode/volume live. |
| **Model & Probing** | `detect_providers` | — | Probes local Ollama/LM Studio and emits `providers`. |
| | `list_models` | `base_url?`, `api_key?` | Fetches `/v1/models` and emits `models`. |
| | `probe` | `endpoint_id?`, `base_url?`, `api_key?`, `model?` | Runs `probe.check_all()` (model, streaming, tool calling, vision) → `probe_result`. |
| | `probe_tts` | `base_url?`, `api_key?`, `model?`, `voice?`, `format?` | Tests Cloud TTS `/audio/speech` → `tts_probe_result`. |
| | `probe_stt` | `base_url?`, `api_key?`, `model?` | Tests Cloud STT `/audio/transcriptions` → `stt_probe_result`. |
| | `set_model_live` | `endpoint_id?`, `base_url?`, `api_key?`, `model?`, `vision?`, `tool_mode?`, `fallback_endpoint_id?`, `vision_endpoint_id?`, `vision_model?` | Reconfigures `brain` & `settings` live without sidecar restart → `model_live_result`. |
| **Saved Endpoints** | `get_endpoints` | — | Emits masked `endpoints`. |
| | `save_endpoint` | `old_id?`, `endpoint: dict` | Saves/updates endpoint in `endpoints.json` (DPAPI key) → `endpoints` + `endpoint_result`. |
| | `delete_endpoint` | `id: str` | Deletes saved endpoint → `endpoints` + `endpoint_result`. |
| | `use_endpoint` | `id: str` | Resolves decrypted endpoint → `endpoint_loaded` (or `endpoint_result` error). |
| **Profiles / Modes** | `get_profiles` | — | Emits `profiles`. |
| | `switch_profile` | `id` or `name` | Activates & persists profile live → `profiles` + `profile_result`. |
| | `save_profile` | `profile: dict`, `old_id?` | Creates/updates profile → `profiles` + `profile_result`. |
| | `delete_profile` | `id` or `name` | Deletes custom profile → `profiles` + `profile_result`. |
| **History, Undo & Telemetry** | `get_history` | — | Emits `history` (last 50 commands with live `can_undo`). |
| | `undo` | `id: str` (empty = latest) | Executes `undo_by_id`/`pop_undo`, marks history undone → `undo_result` + `history`. |
| | `get_telemetry` | — | Emits aggregated `telemetry`. |
| | `export_diagnostics` | — | Builds scrubbed diagnostics zip → `diagnostics_result`. |
| | `export_backup` | — | Builds portable backup zip → `backup_export_result`. |
| | `import_backup` | `data_b64?` or `bundle?` | Restores workflows/memory/schedules/approvals → broadcasts lists + `backup_import_result`. |
| **Workflows** | `get_workflows` | — | Emits `workflows`, current `recording` state, and any pending `workflow_draft`. |
| | `workflow_record_start` | — | Starts `WorkflowRecorder` → `workflow_result`. |
| | `workflow_record_stop` | `hint?` | Stops recorder & distills trace → `workflow_draft` + `workflow_result`. |
| | `workflow_save` | `workflow: dict`, `old_slug?` | Saves/renames workflow → `workflows` + `workflow_result`. |
| | `workflow_delete` | `slug` or `name` | Deletes workflow → `workflows` + `workflow_result`. |
| | `workflow_run` | `slug` or `name`, `params?` | Starts adaptive execution via `start_command` → `workflow_result`. |
| | `workflow_chat` | `text: str`, `id?`, `reset?: bool` | Scoped Workflow Assistant chat (`WORKFLOW_CHAT_TOOLS` only) → `workflow_chat_reply`. |
| **Memory** | `get_memory` | — | Emits `memory`. |
| | `save_memory` | `id?`, `key`, `value`, `category?` | Saves/updates fact → `memory` + `memory_result`. |
| | `delete_memory` | `id` or `key` | Deletes fact → `memory` + `memory_result`. |
| **Schedules** | `get_schedules` | — | Emits `schedules`. |
| | `toggle_schedule` | `id`, `enabled?` | Enables/pauses schedule → `schedules` + `schedule_result`. |
| | `delete_schedule` | `id` or `label` | Deletes schedule → `schedules` + `schedule_result`. |
| **MCP Manager** | `get_mcp_servers` | — | Emits `mcp_servers`. |
| | `mcp_save_server` | `name`, `old_name?`, `server: dict` | Upserts server in `mcp.json`, reloads MCP → `mcp_servers` + `mcp_result`. |
| | `mcp_delete_server` | `name` | Deletes server, reloads MCP → `mcp_servers` + `mcp_result`. |
| | `mcp_toggle_server` | `name`, `enabled: bool` | Toggles server, reloads MCP → `mcp_servers` + `mcp_result`. |
| | `mcp_set_tool_safe` | `server`, `tool`, `safe: bool` | Updates per-tool `safe_tools` and live `Tool.risk` → `mcp_servers` + `mcp_result`. |
| | `mcp_probe` | `name?` or `server?: dict` | Probes saved or draft MCP server → `mcp_probe_result` (+ `mcp_servers`). |
| | `mcp_reload` | — | Reconnects all enabled MCP servers → `mcp_servers` + `mcp_result`. |
| **Secret Vault** | `get_vault` | — | Emits `vault_status` (providers + local metadata only, zero secrets). |
| | `vault_toggle_provider` | `provider`, `enabled: bool` | Toggles provider → `vault_status` + `vault_result`. |
| | `vault_save_entry` | `name`, `secret`, `username?`, `url?` | Encrypts & saves into DPAPI `vault.bin` → `vault_status` + `vault_result`. |
| | `vault_delete_entry` | `name` | Deletes DPAPI entry → `vault_status` + `vault_result`. |
| **Processes** | `get_processes` | — | Emits `processes`. |
| | `stop_process` | `id: str` | Terminates shell/watcher/scheduled process → `process_result` + `processes`. |
| | `clear_processes` | — | Clears completed/stopped/failed items → `process_result` + `processes`. |

#### Agent → UI Messages (50 event types)
| `type` | Key Payload Fields | Consumed By |
|---|---|---|
| `state` | `state: "idle"\|"listening"\|"working"\|"confirm"\|"speaking"`, `text` | `main.ts`, `chat.ts` |
| `level` | `value: 0..1` | `main.ts` (waveform + mascot audio bounce) |
| `caption` | `text`, `streaming: bool`, `final: bool` | `main.ts`, `chat.ts` |
| `ghost` | `x`, `y` (`-1, -1` hides) | `main.ts` |
| `glow` | `on: bool` | `main.ts` |
| `marks` / `marks_remove` | `items: [{id,x,y,w,h,label,note,tone}]` / `ids: [int]` | `main.ts` (all monitor overlays) |
| `progress` | `step`, `total`, `label` (`total=0` clears) | `main.ts`, `chat.ts` |
| `queue` | `count`, `items: [{id, text}]` | `main.ts` |
| `confirm` | `id`, `question`, `always_target` (empty `question` clears) | `main.ts`, `chat.ts`, `settings/bus.ts` |
| `shelf_item` | `id`, `title`, `body`, `kind`, `undo_id?` | `main.ts` (up to 3 floating cards) |
| `notification` | `title`, `body`, `kind` | `main.ts`, `chat.ts` |
| `recording` | `active`, `events`, `status` | `main.ts`, `settings/bus.ts` |
| `watching` | `active`, `count`, `label`, `mode` | `main.ts` |
| `profiles` / `profile_result` | `active`, `active_name`, `items` / `ok`, `action`, `message` | `main.ts`, `chat.ts`, `settings/bus.ts` |
| `history` / `undo_result` | `items` / `id`, `ok`, `message` | `main.ts` (`undo_result`), `chat.ts` (`history`), `settings/bus.ts` |
| `extension`, `mics`, `voice_result`, `approvals`, `providers`, `models`, `endpoints`, `endpoint_result`, `endpoint_loaded`, `model_live_result`, `probe_result`, `tts_probe_result`, `stt_probe_result`, `telemetry`, `diagnostics_result`, `backup_export_result`, `backup_import_result`, `workflows`, `workflow_draft`, `workflow_result`, `workflow_chat_reply`, `memory`, `memory_result`, `schedules`, `schedule_result`, `mcp_servers`, `mcp_result`, `mcp_probe_result`, `vault_status`, `vault_result`, `processes`, `process_result` | See `bus.py` docstring & `settings/bus.ts` | `settings/bus.ts` |

---

### 7.2 Chrome Bridge (`ws://127.0.0.1:8766/`)

Implemented in `agent/src/deskai/tools/browser.py` (server) and `extension/background.js` (client).

1. **Pairing:** On startup, `ensure_bridge_pairing()` creates a 32-byte hex secret in `~/.deskai/browser-pairing.json`, writes `chrome-native-host.cmd` + `chrome-native-host.json`, and registers HKCU `NativeMessagingHosts\com.deskai.bridge` for Chrome, Edge, and Brave. `background.js` calls `chrome.runtime.sendNativeMessage("com.deskai.bridge", { type: "get_pairing" })`.
2. **Mutual HMAC-SHA256 Handshake:**
   - Extension → Agent: `{"type": "hello", "nonce": "<64-hex>"}`
   - Agent → Extension: `{"type": "challenge", "nonce": "<64-hex>", "proof": HMAC(key, "deskai-browser-v1:agent:<cn>:<sn>")}`
   - Extension verifies agent proof, then → Agent: `{"type": "authenticate", "proof": HMAC(key, "deskai-browser-v1:extension:<cn>:<sn>")}`
   - Agent verifies extension proof, claims single peer slot, sends `{"type": "ready"}`.
3. **Keepalive:** Agent sends `{"type": "ping"}` every 20s (keeps MV3 service worker awake); extension replies `{"type": "pong"}`.
4. **RPC Requests (`{"id": int, "type": ..., ...}` → `{"id": int, "ok": bool, "result"|"error"}`):**
   - `open` (`url`, `newTab`) — creates/updates HTTP(S) tab and focuses Chrome window.
   - `read` (`maxChars`) — injects `pageCommand("read", ...)` in isolated world; captures `documentId`, up to 150 visible clickable elements with DOM fingerprints, page text, and `detectChallenge()`.
   - `inspect` (`action: "click"|"type"`, `element`, `match`) — resolves element, issues a 90s single-use UUID `ticket` bound to `(tabId, documentId, form, fingerprint)`, returns metadata (`label`, `signals`, `type`, `autocomplete`, `submits`, `uncertain`, `role`, `aria_label`, `href`, `form_context`, `origin`, `url`, `challenge`).
   - `click` (`ticket`) / `type` (`ticket`, `text`, `submit`) — consumes `ticket`, re-verifies tab/document/fingerprint unchanged before executing `el.click()` or setting value + `input`/`change` events + validated `form.requestSubmit()`.
   - `tabs` (`action: "list"|"switch"|"close"`, `index?`) — verifies tab URL/window/documentId snapshot before switching/closing.
   - `nav` (`action: "back"|"forward"|"reload"|"scroll_down"|"scroll_up"`).
5. **Async Events:**
   - Agent → Extension: `{"type": "recording", "active": bool, "events": int}` → syncs `REC` badge and `content.js` Shadow DOM Teach Bar.
   - Extension → Agent: `{"type": "event", "event": "stop_recording"}` (from Teach Bar Stop button) → triggers `Agent._on_browser_event()` to stop & distill recording.

---

## 8. Tauri v2 Desktop App (`app/`)

### 8.1 Windows & Vite Multi-Page Inputs (`app/vite.config.ts`)
| Window Label | HTML / Entrypoint | Size / Behavior |
|---|---|---|
| `overlay` + `overlay-1..N` | `index.html` → `src/main.ts` | Per-monitor physical fullscreen (`height - 1`), transparent, click-through, `WS_EX_NOACTIVATE \| WS_EX_TOOLWINDOW \| WS_EX_TOPMOST`. Secondary monitors load `index.html?role=monitor`. Only `chosenMonitor()` renders the dock; all overlays render marks, ghost cursor, glow, and launch intro. |
| `settings` | `settings.html` → `src/settings.ts` | 880×640 (min 740×520), centered, transparent with optional Windows 11 Acrylic backdrop (`DESKAI_UI_THEME=liquid-glass`). Auto-opens on first run if `DESKAI_API_KEY` is empty or `DESKAI_OPEN_SETTINGS` is set. |
| `command` | `command.html` → `src/command.ts` | 520×64 borderless transparent Spotlight bar, top-third of primary monitor. Hides on `Enter`, `Esc`, or blur (250ms open grace window). |
| `chat` | `chat.html` → `src/chat.ts` | 344×436 borderless transparent floating chat anchored beside the dock (`computeChatAnchor()`). Draggable header (`start_chat_drag`), pin toggle (`set_chat_pinned`), auto-closes on blur when unpinned (280ms open / 220ms close grace windows). |

*Capabilities (`app/src-tauri/capabilities/default.json`):* grants `core:default`, `core:event:default`, `updater:default` to `["overlay", "overlay-*", "settings", "command", "chat"]`.

### 8.2 Rust Shell Modules (`app/src-tauri/src/`)
- **`main.rs`**: Delegates to `deskai_lib::run()` (`#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]`).
- **`lib.rs`**: Manages Tauri state (`Agent`, `OverlayBounds`, `SystemListenerState`, `TrayItems`, `CommandOpenedAt`, `ChatTiming`, `UpdaterState`, `DockHit`), spawns `uv run --extra gpu --project <agent_dir> deskai` with `CREATE_NO_WINDOW` and a Win32 Job Object (`kill_with_parent`), registers all 25 IPC commands, builds system tray (`Type a command…`, `Settings…`, `Stop`, `Restart Assistant`, `Open Logs Folder`, `Quit Alpha`), starts `watch_visibility`, `sync_monitor_overlays`, `start_dock_poll`, and `start_system_listener`.
- **`win.rs`**: Low-level Win32 wrappers: `list_monitors()`, `primary_bounds()`, `plan_overlay_reconciliation()`, `make_overlay_bounds()`, `set_click_through()`, `fit_overlay_window()`, `needs_refit()`, `show_overlay()`, `hide_overlay()`, `raise_topmost()`, `set_system_backdrop_acrylic()`, `cursor_pos()`, `escape_down()`, `focus_command_window()` (`AttachThreadInput` + `SetForegroundWindow`), `watch_visibility()`, `kill_with_parent()` / `close_job_handle()`, and `start_system_listener()` (`DeskaiSystemListener` `WM_DISPLAYCHANGE`/`WM_HOTKEY`/`WM_APP_APPLY_HOTKEYS`).
- **`hotkeys.rs`**: Cross-platform hotkey parser/validator (`parse_hotkey`, `parse_hotkey_pair`, `HotkeySpec`, `HotkeyStatus`) matching Python `hotkeys.py`. Has 5 Rust unit tests (+ 2 in `win.rs`).

### 8.3 Complete Tauri IPC Command Reference (25 Commands)

| Command | Arguments | Returns | Description |
|---|---|---|---|
| `ws_url` | — | `Option<String>` | Loopback WS URL with token (managed token or `~/.deskai/ws.json`). |
| `overlay_bounds` | *(window)* | `Option<MonitorBounds>` | Physical `{left, top, width, height, dpi, primary}` for caller's overlay window. |
| `overlay_index` | *(window)* | `usize` | `0` for `overlay`, `N` for `overlay-N`. |
| `monitors_list` | — | `Vec<MonitorInfo>` | Connected displays ordered primary-first, then left-to-right. |
| `intro_active` | `on: bool` | `()` | Enables/disables Escape-to-skip polling during launch intro. |
| `dock_regions` | `regions: {hit, near, capture}` | `()` | Updates physical hit/near rects for click-through toggling on caller's overlay. |
| `dock_state_load` | — | `Option<{edge, along}>` | Reads `~/.deskai/dock.json`. |
| `dock_state_save` | `state: {edge, along}` | `Result<(), String>` | Validates & writes `~/.deskai/dock.json`. |
| `dock_reset` | — | `()` | Deletes `~/.deskai/dock.json` and emits `dock-reset`. |
| `show_settings` | — | `()` | Opens or focuses the Settings window. |
| `settings_load` | — | `Result<{values, path, exists}, String>` | Merges `.env.example` defaults with `.env`. |
| `settings_save` | `values: HashMap<String, String>` | `Result<HotkeyStatus, String>` | Validates keys, live-re-registers hotkeys with rollback on conflict, atomically updates `.env` preserving comments, updates Settings Acrylic backdrop, emits `ui-settings-changed`. |
| `hotkeys_status` | — | `HotkeyStatus` | Current active/conflict status of Spotlight & Panic hotkeys. |
| `agent_restart` | — | `Result<(), String>` | Kills sidecar tree (`taskkill /T /F` + Job close) and respawns with same WS token. |
| `open_folder` | `which: "data"\|"skills"\|"env"\|"extension"` | `Result<(), String>` | Opens target directory in Windows Explorer. |
| `hide_command` | — | `()` | Hides the `command` Spotlight window. |
| `toggle_chat` | `anchor: {x, y, edge}` | `()` | Opens/positions/focuses or hides `chat` window and emits `chat-open` + `chat-visibility`. |
| `hide_chat` | — | `()` | Unpins & hides `chat` window, emits `chat-visibility(false)`. |
| `set_chat_pinned` | `pinned: bool` | `()` | Prevents auto-hide on blur when `true`. |
| `start_chat_drag` | *(window)* | `()` | Initiates native OS window drag on the chat header. |
| `set_window_glass` | `enabled: bool` | `()` | Applies/removes Windows 11 Acrylic backdrop on Settings window. |
| `app_version` | — | `String` | `CARGO_PKG_VERSION` (`0.1.0`). |
| `updater_check` | — | `Result<UpdateInfo, String>` | Checks GitHub Releases `latest.json` via `tauri-plugin-updater`. |
| `updater_download` | — | `Result<(), String>` | Downloads pending update, emitting `updater-progress` to `settings`. |
| `updater_restart_to_update` | — | `Result<(), String>` | Gracefully stops Python sidecar, installs update, calls `app.restart()`. |

### 8.4 Tauri Events (Rust ↔ Webview)
| Event | Direction | Payload | Purpose |
|---|---|---|---|
| `overlay-bounds-changed` | Rust → overlay | `MonitorBounds` | Monitor topology/DPI updated; recomputes scale and dock hosting. |
| `dock-cursor` | Rust → overlay | `{x, y}` (`-1,-1` outside) | Physical cursor offset for auto-hide peek, shelf hover, and mascot eye tracking. |
| `dock-reset` | Rust → all | `()` | Moves dock back to right-center and untucks. |
| `chat-visibility` | Rust → overlay* | `{open: bool}` | Syncs dock panel/auto-hide while Mini Chat is open. |
| `chat-open` | Rust → chat | `{edge: string}` | Re-syncs prefs and focuses chat composer. |
| `command-open` | Rust → command | `()` | Clears and focuses Spotlight input. |
| `visibility` | Rust → overlay* | `"normal" \| "hidden"` | Exclusive fullscreen / presentation mode visibility toggle. |
| `panic-request` | Rust → overlay | `()` | Triggered by tray Stop or global Panic hotkey → overlay sends WS `panic`. |
| `intro-skip` / `intro-play` | Rust/Settings ↔ overlay | `()` | Skips or replays the paint-splash launch animation across all monitors. |
| `ui-settings-changed` | Rust → all | `Record<string, string>` | Live broadcast of `DESKAI_UI_*`, `DESKAI_DOCK_*`, `DESKAI_MASCOT_*` edits. |
| `updater-progress` | Rust → settings | `{downloaded, total, percent, stage}` | Download/install progress bar in Settings → About. |

### 8.5 Frontend Core TypeScript Modules (`app/src/`)
| File | Key Exports / Role |
|---|---|
| `main.ts` | Overlay controller: OpenBot-style 4-edge morphing SVG dock (`buildDockPath`, `buildHandlePath`), drag-and-hop physics (`Spring`), auto-hide & cursor-proximity peek, live `MascotController`, voice waveform canvas, streaming captions, confirmation panel, queue pill, up to 3 floating `shelf` cards with Undo, ghost cursor, edge glow, multi-monitor "Show me" marks, launch intro orchestration, and standalone browser demo mode. |
| `chat.ts` | Dock-anchored floating Mini Chat (`chat.html`): live WS sync with agent `history` (last 6), `state`, streaming `caption`, `progress` rail, `confirm` bar, `profiles` badge, Up/Down prompt history, quick prompt chips, draggable header, pin toggle, interactive mascot. |
| `command.ts` | Spotlight quick-command bar (`command.html`): submits `{"type":"command","text"}` over WS, hides immediately so focus returns before agent acts, queues command if WS is reconnecting. |
| `ui-prefs.ts` | `FONT_CHOICES`, `UiTheme` (`solid` \| `liquid-glass`), `UiPrefs`, `parsePrefs()`, `applyFont()`, `applyUiTheme()`, `initUiPrefs()`. Loads saved prefs and subscribes to `ui-settings-changed` in every window. |
| `color.ts` | OKLab/OKLCH & WCAG 2 contrast math (`deriveTheme`, `suggestText`, `suggestDock`, `ensureContrast`, `contrastGrade`, `statusColorsMuted`, `DOCK_PRESETS`, `TEXT_PRESETS`). Derives all dock CSS custom properties (`--dock-fill`, `--raised`, `--hover`, `--label`, `--label-2`, `--muted`, `--hairline`, `--rim`, status colors) from `DESKAI_DOCK_COLOR` + `DESKAI_DOCK_TEXT`. |
| `color-picker.ts` | Custom pitch-black HSV color picker popover (`toggleColorPicker`, `closeColorPicker`, `syncOpenColorPicker`) with 2D SV plane, Hue bar, HEX/RGB inputs, and EyeDropper API support. |
| `mascot.ts` | Canvas plush mascot (`createMascot`, `renderStaticMascot`, 10 `MascotShape`s, 18 `MASCOT_COLORS`, 10 `MascotMood`s): offscreen-cached volumetric brushed-fur cushion + 3D pillow-projected eyes, spring gaze/blinks/winks, audio-reactive listening bounce. |
| `spring.ts` | `Spring` integrator, `springEasing()`, `stagedCurve()`, and OpenBot presets (`SOFT`, `SNAPPY`, `WOBBLY`, `LIQUID_OPEN`, `LIQUID_CLOSE`, `STRETCH_FOLLOW`, `TUCK`). |
| `intro.ts` | ~9s multi-monitor paint-splash launch animation (`playIntro`) with gooey SVG liquid merge, melting Caveat greeting, synthesized Web Audio foley, and Esc/click skip. |
| `icons.ts` | `iconSvg()` renderer wrapping imported Lucide icons. |

### 8.6 Modular Settings UI (`app/src/settings.ts` & `app/src/settings/*.ts`)
- **`settings.ts`**: Shell orchestrator registering `PAGE_MODULES`, rendering sidebar nav + fields + savebar, delegating events to active page module, and handling `Apply` / `Apply Shortcuts` / `Apply and Restart` (live-applying `LIVE_KEYS` without sidecar restart).
- **`settings/state.ts`**: Shared types, `SettingsPageModule` interface, mutable `state`, `LIVE_KEYS` (`HOTKEY_KEYS`, `SOUND_CUE_KEYS`, `SESSION_KEYS`, `MODEL_KEYS`, UI/Dock/Mascot/AutoUpdate keys), `dirtyKeys()` / `onlyLiveDirty()`, and DOM focus/caret/scroll preservation (`captureFocusSnapshot`, `restoreFocusSnapshot`, `computeFocusSelector`) so background WS updates never interrupt typing.
- **`settings/bus.ts`**: Settings WebSocket lifecycle (`connect`, `send`), request helpers (`requestProfiles`, `requestEndpoints`, `requestMics`, etc.), confirmation banner handler, and `handleBusMessage()` dispatcher.
- **12 Page Modules (`app/src/settings/`):**
  1. `general.ts` — Profiles/Modes switcher & editor, Assistant identity (`AGENT_NAME`, `PERSONA`, `ACK`), PTT key & wake word, live Spotlight/Panic shortcut recorder (`formatHotkeyEvent`), Busy mode & Barge-in.
  2. `appearance.ts` — Surface theme (`solid` / `liquid-glass`), Mascot Studio (shape/color), Dock Color Studio (presets, custom picker, WCAG contrast meter & suggestions), Font picker + live sample, Dock auto-hide / monitor / reset position, Launch animation toggle & replay.
  3. `model.ts` — Provider presets + local Ollama/LM Studio detection, Saved Endpoints CRUD + inline test + Use, Connection (`BASE_URL`, `API_KEY`, live `/v1/models` picker, connection probe + one-click "Apply detected capabilities"), Capabilities (`VISION`, `TOOL_MODE`, Fallback endpoint, Vision/heavy routing, `CONTEXT_LIMIT`, `MODEL_TIMEOUT`).
  4. `voice.ts` — Cloud TTS toggle + voice test, Sound Cues (mode, volume, preview), Cloud TTS config + `probe_tts` test button, Local TTS engine (`piper`/`sapi`/`none`) & Piper voice.
  5. `listening.ts` — Live microphone survey & picker, Local Whisper model/language/vocab, Cloud STT toggle + config + `probe_stt` test button.
  6. `privacy.ts` — Approved folders (`DESKAI_ALLOWLIST`) editor, Standing Approvals list & revoke, Secret Vault providers & local DPAPI vault CRUD, Chrome Bridge connection status.
  7. `workflows.ts` — Record/Stop demonstration controls, manual/draft workflow editor, Saved Workflows list (Run/Edit/Delete), and toggleable scoped **"Edit with Deskai"** workflow assistant chat.
  8. `memory.ts` — Live search filter, category badges, Add/Edit/Delete personal facts & aliases.
  9. `schedules.ts` — Active timers, reminders, and recurring cron jobs with Enable/Pause & Delete controls.
  10. `integrations.ts` — Visual MCP Server Manager (`stdio`/`http`/`sse` editor, Test Connection probe, Reload, expandable per-tool Always Safe / Require Confirmation toggles).
  11. `activity.ts` — Usage & Latency telemetry card (today/7d/per-model cost & tokens, avg voice latency), Background Processes list with live elapsed timer + tail output + Stop/Clear, and Recent Commands history with expandable steps & one-click Undo.
  12. `about.ts` — Version display + Tauri Auto-Updater (check, download progress, Restart to Update), Export Diagnostics (scrubbed zip), Export/Import Backup, and quick folder links (`data`, `skills`, `env`, `extension`).

---

## 9. Chrome Extension (`extension/`)

- **`manifest.json`**: MV3, deterministic RSA `"key"` producing fixed ID `kmnondacoaocpjcbppnbahjhkamdmida`, permissions `["nativeMessaging", "tabs", "scripting", "alarms"]`, `host_permissions: ["http://*/*", "https://*/*"]` (explicitly excludes `chrome://`, `file://`, extension pages), CSP `connect-src ws://127.0.0.1:*`.
- **`background.js`**:
  - Auto-connects on startup/install/alarm/toolbar-click via `com.deskai.bridge` Native Messaging + mutual HMAC-SHA256 WS.
  - Serializes incoming commands through `cmdQueue`.
  - Runs `pageCommand` in the isolated script world (`globalThis.__deskaiPage`) so page JS cannot tamper with numbered element references or single-use tickets.
  - Excludes `[data-deskai-ui="true"]` (Teach Bar) from clickable/editable discovery.
  - **Challenge Detection (`detectChallenge`)**: Detects visible CAPTCHA iframes/widgets/interstitials (reCAPTCHA, Turnstile, hCaptcha, Arkose/Cloudflare), 2FA/OTP inputs (`autocomplete="one-time-code"`, regex, 4+ single-char digit boxes), and password login walls.
  - **Press Guard metadata (`describe`, `formContextFor`)**: Collects ARIA labels, `aria-labelledby`, `<label>`s, `autocomplete`, `submits`, `href`, `role`, and surrounding form/dialog headings so Python `classify_press_guard()` enforces explicit confirmation on payment/checkout, publish/send, destructive/delete, password/sensitive, or uncertain controls.
- **`content.js`**: Injects a closed Shadow DOM floating pill (`#deskai-teach-bar-host`, `data-deskai-ui="true"`) on active HTTP(S) tabs during workflow recording with live event count and a Stop button sending `deskai_stop_recording` → WS `event:stop_recording`.

---

## 10. Configuration & Environment Variables (`.env`)

All keys are read in `agent/src/deskai/config.py` (prefix `DESKAI_`). Keys marked **Live** in `LIVE_KEYS` (`app/src/settings/state.ts`) apply immediately without restarting the Python sidecar.

| Key | Default | Live? | Purpose |
|---|---|---|---|
| `DESKAI_BASE_URL` | `https://api.openai.com/v1` | Yes | Primary OpenAI-compatible LLM endpoint |
| `DESKAI_API_KEY` | `""` | Yes | Primary LLM API key (redacted everywhere) |
| `DESKAI_MODEL` | `deepseek-flash` | Yes | Primary LLM model ID |
| `DESKAI_VISION_MODEL` | `""` | Yes | Optional model ID for image/heavy turns |
| `DESKAI_VISION_ENDPOINT_ID` | `""` | Yes | Optional saved endpoint ID for image/heavy turns |
| `DESKAI_FALLBACK_ENDPOINT_ID` | `""` | Yes | Optional saved endpoint ID for timeout/429/5xx failover |
| `DESKAI_TOOL_MODE` | `native` | Yes | `native` (OpenAI tool calls) or `json` (fenced JSON fallback) |
| `DESKAI_VISION` | `1` | Yes | `1`/`0` — enables/disables rung 4 vision tools |
| `DESKAI_TEMPERATURE` | `0.2` | No | LLM sampling temperature |
| `DESKAI_MAX_STEPS` | `25` | No | Max tool-loop iterations per command |
| `DESKAI_MODEL_TIMEOUT` | `20.0` | No | First-token deadline (seconds) before retry/failover |
| `DESKAI_BUSY_MODE` | `queue` | Yes | Behavior while working: `queue` \| `steer` \| `interrupt` |
| `DESKAI_CONTEXT_LIMIT` | `32000` | Yes | Rolling token budget for auto-compaction |
| `DESKAI_COMPACT_THRESHOLD` | `0.6` | No | Ratio of `CONTEXT_LIMIT` triggering compaction (0.2–0.95) |
| `DESKAI_COMPACT_MAX_TURNS` | `20` | No | Turn count threshold triggering compaction |
| `DESKAI_COMPACT_KEEP_TURNS` | `6` | No | Raw recent turns preserved during compaction |
| `DESKAI_AGENT_NAME` | `Alpha` | No | Assistant spoken name in prompt & test voice |
| `DESKAI_PERSONA` | `""` | No | Optional one-line personality appended to prompt |
| `DESKAI_ACK` | `On it.` | No | Spoken acknowledgement after user finishes talking |
| `DESKAI_MIC` | `""` | No | Substring of input mic name (empty = Windows default) |
| `DESKAI_PTT_KEY` | `ctrl_r` | No | `pynput` push-to-talk key |
| `DESKAI_COMMAND_HOTKEY` | `Ctrl+Alt+Space` | Yes | Global Spotlight shortcut (re-registered live via Win32) |
| `DESKAI_PANIC_HOTKEY` | `""` | Yes | Optional single-chord global Panic shortcut (`Esc Esc` always active) |
| `DESKAI_WAKE_WORD` | `""` | No | Optional hands-free wake word (empty = PTT only) |
| `DESKAI_BARGE_IN` | `1` | No | Enable speaking over Alpha to interrupt |
| `DESKAI_BARGE_IN_SENSITIVITY` | `1.6` | No | Echo multiplier (`1.3` Easy, `1.6` Normal, `2.2` Strict) |
| `DESKAI_STT_MODEL` | `large-v3-turbo` | No | Local `faster-whisper` model |
| `DESKAI_STT_DEVICE` | `auto` | No | `auto` (CUDA→CPU), `cuda`, or `cpu` |
| `DESKAI_STT_LANGUAGE` | `en` | No | Language code (`en`, `id`, or `""` for auto-detect) |
| `DESKAI_STT_VOCAB` | `""` | No | Comma-separated extra words for Whisper initial prompt |
| `DESKAI_STT_CLOUD` | `1` | No | Master toggle for cloud STT (when base URL + model set) |
| `DESKAI_STT_BASE_URL` / `API_KEY` / `CLOUD_MODEL` | `""` | No | Optional OpenAI-compatible `/audio/transcriptions` endpoint |
| `DESKAI_TTS_CLOUD` | `1` | No | Master toggle for cloud TTS (when base URL + model set) |
| `DESKAI_TTS_BASE_URL` / `API_KEY` / `MODEL` | `""` | No | Optional OpenAI-compatible `/audio/speech` endpoint |
| `DESKAI_TTS_VOICE` | `alloy` | No | Cloud TTS voice ID |
| `DESKAI_TTS_SPEED` | `1.0` | No | Cloud TTS playback speed |
| `DESKAI_TTS_FORMAT` | `pcm` | No | `pcm` (streams fastest) or `wav` (never `mp3`) |
| `DESKAI_TTS_SAMPLE_RATE` | `24000` | No | Sample rate for raw PCM stream |
| `DESKAI_TTS_ENGINE` | `piper` | No | Local fallback engine: `piper` \| `sapi` \| `none` |
| `DESKAI_PIPER_VOICE` | `en_US-lessac-medium` | No | Local Piper voice name |
| `DESKAI_SOUND_CUES` | `subtle` | Yes | Earcon preset: `subtle` \| `minimal` \| `off` |
| `DESKAI_SOUND_VOLUME` | `0.35` | Yes | Earcon volume `0.0`–`1.0` |
| `DESKAI_ALLOWLIST` | 6 Windows user folders | No | Semicolon-separated writable/readable folder roots |
| `DESKAI_WS_PORT` / `DESKAI_WS_TOKEN` | `48765` / random | No | Local UI WebSocket bridge port & token |
| `DESKAI_BRIDGE_PORT` | `8766` | No | Chrome Bridge WebSocket port |
| `DESKAI_BRIDGE_EXTENSION_ID` | `kmnondacoaocpjcbppnbahjhkamdmida` | No | Pinned Chrome extension ID |
| `DESKAI_UI_THEME` | `solid` | Yes | `solid` or `liquid-glass` (Windows 11 Acrylic + translucent surfaces) |
| `DESKAI_UI_FONT` | `system` | Yes | `system` \| `inter` \| `geist` \| `dm-sans` \| `figtree` \| `manrope` |
| `DESKAI_DOCK_AUTOHIDE` | `1` | Yes | Slide dock into screen edge when idle |
| `DESKAI_DOCK_MONITOR` | `0` | Yes | Target monitor index for dock (`0` = primary) |
| `DESKAI_DOCK_COLOR` | `#000000` | Yes | Dock fill hex color |
| `DESKAI_DOCK_TEXT` | `auto` | Yes | Dock text/icon hex color or `auto` |
| `DESKAI_MASCOT_SHAPE` | `squircle` | Yes | Plush mascot silhouette (10 shapes in `mascot.ts`) |
| `DESKAI_MASCOT_COLOR` | `#2b8fff` | Yes | Plush mascot hex color |
| `DESKAI_UI_INTRO` / `DESKAI_UI_INTRO_SOUND` | `1` / `1` | Yes | Paint-splash launch animation & Web Audio foley |
| `DESKAI_AUTO_UPDATE_CHECK` | `1` | Yes | Auto-check GitHub Releases when Settings opens |
| *(Process-only)* `DESKAI_NO_AGENT`, `DESKAI_OPEN_SETTINGS`, `DESKAI_AGENT_DIR` | unset | — | Tauri launch overrides (read by `lib.rs` from process env) |

---

## 11. Security Model & Invariants

1. **Filesystem Isolation (`safety.py`, `tools/system.py`):**
   - All file reads/writes/searches must resolve inside `settings.allowlist` (default: Desktop, Documents, Downloads, Pictures, Music, Videos). Profile allowlists can only narrow, never expand, base roots.
   - `_PRIVATE_PARTS` blocks access to `.env*`, `mcp.json`, `ws.json`, `approvals.json`, `vault.bin`, `vault-config.json`, `profiles.json`, `endpoints.json`, `browser-pairing.json`, `.ssh`, `.aws`, and browser profile directories.
   - Blocks Windows device paths (`\\.\`, `\\?\`), reserved names (`CON`, `NUL`, `COM1`, etc.), Alternate Data Streams (`:`), archive path traversal, archive symlinks, and TOCTOU destination changes between risk check and execution (`_Transfer` / `_write_exists`).
   - Deletes move to `~/.deskai/trash` for Undo; overwrites create trash backups.
2. **Prompt Injection Defense:**
   - Every external/mutable data source (web pages, files, clipboard, UIA trees, screenshots, window titles, adapters, skills, workflows, personal memory, MCP outputs) is escaped (`<` → `&lt;`, `>` → `&gt;`) and wrapped in `<untrusted>...</untrusted>`.
3. **Outbound Secret & PII Redaction (`safety.redact_secrets`):**
   - Strips OpenAI/Anthropic/Stripe `sk-*`, Google `AIza*`, GitHub `gh*`/`github_pat_*`, Slack `xox*`, AWS `AKIA*`, `Bearer` tokens, Luhn-valid 13–19 digit payment cards, and all secret values loaded from `.env` before tool output enters LLM context, `history.jsonl`, `ProcessRegistry` tails, `deskai.log`, or diagnostics exports.
4. **Credential Isolation (`vault.py`, `endpoints.py`, `workflows.py`):**
   - Local vault (`vault.bin`) and saved endpoint API keys (`endpoints.json`) use Windows DPAPI (`CryptProtectData`, CurrentUser scope, `CRYPTPROTECT_UI_FORBIDDEN`).
   - `fill_secret` injects resolved credentials directly into the target field and zeroes the local variable in `finally`; never logs or returns the secret.
   - `WorkflowRecorder` redacts typed text in password (`CurrentIsPassword`), OTP, card, or password-manager windows (`[REDACTED]`), with `sanitize_trace()` defense-in-depth before LLM distillation.
5. **Loopback & Browser Authentication:**
   - UI Bus requires per-launch secret token + allowlisted Tauri/dev `Origin`.
   - Chrome Bridge requires pinned `chrome-extension://<id>` `Origin` + mutual HMAC-SHA256 handshake + Native Messaging `allowed_origins` + single-use DOM inspect tickets with full element/form fingerprinting.

---

## 12. Development, Testing & Verification Playbook

### Test Suites
- **Python Agent (30 test modules in `agent/tests/`):**
  ```powershell
  uv run --project agent python -m unittest discover -s agent/tests -v
  ```
  Covers: `test_activity_undo`, `test_approvals`, `test_browser_guardrails`, `test_browser_security`, `test_cues_and_presets`, `test_desktop_windows`, `test_endpoints_and_probe`, `test_fallback_and_audio_probe`, `test_hotkeys`, `test_live_model_switch`, `test_local_security`, `test_mcp_manager`, `test_memory`, `test_post_action`, `test_profiles`, `test_prompt`, `test_queue_compaction`, `test_redaction_telemetry`, `test_routing_and_cost`, `test_saved_instructions`, `test_scheduler`, `test_settings_modularization`, `test_set_of_mark`, `test_streaming_voice`, `test_tool_routing`, `test_utilities`, `test_vault_and_processes`, `test_wake_listening`, `test_watcher`, `test_workflows`.
- **Frontend TypeScript, Vite Build & Settings Tests (`app/`):**
  ```powershell
  cd app
  npx tsc --noEmit
  npm run build
  npm test
  ```
  *(Note: `npm test` runs `app/scripts/run-tests.mjs`, which bundles `app/tests/settings.test.ts` with `rolldown` before executing `node --test`.)*
- **Tauri Rust Shell (`app/src-tauri/`):**
  ```powershell
  cargo check --manifest-path app/src-tauri/Cargo.toml
  cargo test --manifest-path app/src-tauri/Cargo.toml --lib
  ```
- **Chrome Extension (`extension/`):**
  ```powershell
  node --check extension/background.js extension/content.js
  ```

### Windows CI (`.github/workflows/ci.yml`)
- Runs on `windows-latest` (`pwsh`) for every `push` and `pull_request` to `main`, with `DESKAI_CI=1` and `uv`, `npm`, and `cargo` caches enabled.
- Three parallel jobs:
  - **`python`:** Sets up Node 22 + `uv`, runs `npm ci --prefix app` (for `test_settings_modularization.py`'s `rolldown` bundle check) and `uv sync --project agent --locked`, then `uv run --project agent python -m unittest discover -s agent/tests -v`.
  - **`frontend`:** Runs `npm ci`, `npx tsc --noEmit`, `npm run build`, `npm test` in `app/`, plus `node --check extension/background.js extension/content.js`.
  - **`rust`:** Runs `cargo check` and `cargo test --lib` on `app/src-tauri/Cargo.toml`.
- **Skipped in CI:** The 2 symlink tests in `agent/tests/test_local_security.py` skip with `WinError 1314` on Windows without Developer Mode / symlink privilege; all hardware, COM/UIA, and network model tests are mocked and pass without a mic, display, or API key.

### Browser-Only Preview Modes (No Tauri / No Agent)
Run `npm --prefix app run dev` (`http://localhost:1420`):
- Overlay demo: `http://localhost:1420/?intro=0` (supports `?dock=%23123d2b&text=%23e8fff2`, `?screens=2`, `?slow=4`, `?perf`)
- Settings demo (populated with mock data): `http://localhost:1420/settings.html?page=model`
- Command bar: `http://localhost:1420/command.html`
- Mini Chat: `http://localhost:1420/chat.html`
