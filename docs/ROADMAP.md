# Deskai Implementation Roadmap

This is the master engineering plan for Deskai, expanding on `docs/NEXT-UPDATE.md`. Any coding agent starting a new session should read this file and `docs/HANDOFF.md` first.

## Phase Status Tracker

Update this table at the start (`In Progress`) and end (`Done` / `Partial`) of every session.

| Phase | Title | Status | Last Updated |
|---|---|---|---|
| Phase 0 | Housekeeping, Live Verification & Clean Baseline | `Done` | 2026-11-24 |
| Phase 1 | Show me (screen marks) + Security & Chrome Pairing | `Done` | 2026-11-24 |
| Phase 2 | Accuracy, Latency & Cost | `Done` | 2026-11-24 |
| Phase 3 | Everyday Capability & Multi-Monitor | `Done` | 2026-11-24 |
| Phase 4 | App UX, Trust & Hardware Verification | `Done` | 2026-11-24 |
| Phase 5 | Engineering Quality & Distribution | `Superseded` (split into Phases 25, 26, 27) | 2026-11-27 |
| Phase 6 | True Streaming Voice & Low-Latency Pipeline | `Done` | 2026-11-24 |
| Phase 7 | Adaptive Recorded & AI-Authored Workflows | `Done` | 2026-11-24 |
| Phase 8 | Personal Memory & Aliases | `Done` | 2026-11-24 |
| Phase 9 | Dynamic Monitor Hot-Plug & Custom Hotkeys | `Done` | 2026-11-25 |
| Phase 10 | Timers, Reminders & Scheduled Workflows | `Done` | 2026-11-25 |
| Phase 11 | Live Window / Screen Watcher | `Done` | 2026-11-25 |
| Phase 12 | Dock Confirmations, Standing Approvals & Result Shelf | `Done` | 2026-11-25 |
| Phase 13 | Sound Cues, Model Presets & Display Awake | `Done` | 2026-11-25 |
| Phase 14 | Secret Redaction, Usage Telemetry & Diagnostics Export | `Done` | 2026-11-25 |
| Phase 15 | Visual MCP Server Manager in Settings | `Done` | 2026-11-25 |
| Phase 16 | Command Queue, Mid-Task Steering & Context Compaction | `Done` | 2026-11-25 |
| Phase 17 | Browser Guardrails (Challenge Detection, Press Guard & Teach Bar) | `Done` | 2026-11-25 |
| Phase 18 | Secret Vault Connectors & Background Process Manager | `Done` | 2026-11-25 |
| Phase 19 | Multi-Profile Switching & Auto-Updater | `Done` | 2026-11-25 |
| Phase 20 | Saved Custom Endpoints & Model-ID Probing | `Done` | 2026-11-25 |
| Phase 21 | Live Model Switching, Auto-Capabilities & Spotlight `/model` | `Done` | 2026-11-25 |
| Phase 22 | Profile-Linked Endpoints, Auto-Fallback & Cloud Audio Tests | `Done` | 2026-11-25 |
| Phase 23 | Smart/Vision Model Routing & Per-Model Cost Telemetry | `Done` | 2026-11-25 |
| Phase 24 | Settings UI Modularization | `Done` | 2026-11-25 |
| Phase 25 | Windows CI | `Not Started` | 2026-11-27 |
| Phase 26 | Real-Screen Verification Pass | `Not Started` | 2026-11-27 |
| Phase 27 | First-Run Onboarding & Installer | `Not Started` | 2026-11-27 |
| Phase 28 | Chat Step Timeline | `Not Started` | 2026-11-27 |
| Phase 29 | Rich Chat Rendering | `Not Started` | 2026-11-27 |
| Phase 30 | Command Bar Slash Menu & Autocomplete | `Not Started` | 2026-11-27 |
| Phase 31 | Chat Home View | `Not Started` | 2026-11-27 |
| Phase 32 | "Ask About This" Region Capture | `Not Started` | 2026-11-27 |
| Phase 33 | Settings Search | `Not Started` | 2026-11-27 |
| Phase 34 | Activity Charts | `Not Started` | 2026-11-27 |
| Phase 35 | Workflow Editor: Reorder, Step Test & Dry Run | `Not Started` | 2026-11-27 |
| Phase 36 | Watcher Nudges With One-Tap Actions | `Not Started` | 2026-11-27 |

---

## Mandatory Agent Handoff Protocol

Every agent working on a phase **MUST** follow these rules:
1. **Before coding:** Read `docs/HANDOFF.md` (especially the latest entry's *Missed / Deferred* and *Open Mistakes / Known Bugs* sections) and run `git status`.
2. **During coding:** Respect all **Cross-Cutting Guardrails** below.
3. **Before finishing your session:**
   - Run all verification checks:
     - `uv run --project agent python -m unittest discover -s agent/tests -v`
     - `cd app; npx tsc --noEmit`
     - `cargo check --manifest-path app/src-tauri/Cargo.toml` (if Rust files changed)
   - Update the **Phase Status Tracker** above.
   - Append a new entry to `docs/HANDOFF.md` using its template, explicitly documenting:
     - **Done** (exact files changed, behavior added, tests/checks run and results)
     - **Missed / Deferred** (subtasks not completed, edge cases left for later)
     - **Mistakes / Unresolved Bugs** (anything broken, flaky, doc drift, or caveats the next agent must fix first)

---

## Cross-Cutting Guardrails (Do Not Violate)

- **Overlay focus & click-through:** The overlay (`app/index.html`, `app/src/main.ts`) must **never** steal focus or intercept clicks (`DESIGN.md`, `PRODUCT.md`). Interactive UI belongs in Settings (`app/settings.html`) or a dedicated focusable modal/palette window.
- **Confirmation & allowlist enforcement:** Destructive/external actions must enforce confirmation in Python (`Tool.risk` or `agent.confirm`), never in prompt text alone. File reads/writes must go through `agent/src/deskai/safety.py` (`readable_text_path`, `ensure_allowed`, `has_risky_extension`).
- **Untrusted data wrapping:** Text from the screen, clipboard, web pages, files, or saved skills/guides must return `Result(..., untrusted=True)` or be wrapped with `escape_untrusted(...)` inside `<untrusted>...</untrusted>`.
- **COM thread discipline:** All `pywinauto` / UI Automation calls must run on `COM_POOL` (`com_thread=True` in `agent/src/deskai/tools/base.py`).
- **Visual language:** Follow `DESIGN.md` (OpenBot-style pitch-black dock & settings, hairline borders, `#007cf7` blue accent, Lucide icons via `app/src/icons.ts`, reduced-motion support).

---

## Phase 0: Housekeeping, Live Verification & Clean Baseline

**Goal:** Fix current repo inconsistencies, verify untested Phase 1 & Chrome pairing flows on real hardware, and commit the large uncommitted diff cleanly before starting Phase 2.

### 0.1 Restore tracked `.env.example`
- **Why:** Commit `052b2ff` added `.env.example` to `.gitignore`, but `README.md` step 1 and `app/src-tauri/src/lib.rs` (`settings_load` / `settings_save`) depend on `.env.example` as the default config template.
- **Tasks:**
  1. Audit `.env.example` to guarantee zero real API keys, tokens, or personal paths exist.
  2. Remove `.env.example` from `.gitignore` and stage it.

### 0.2 Reconcile minor doc & dependency drift
- **Docs mismatch:** `DESIGN.md` says marks fade after **3 minutes**, whereas `agent/src/deskai/tools/marks.py` (`LIFE = 60.0`) and `docs/NEXT-UPDATE.md` say **60 seconds**. Update `DESIGN.md` to match `60 seconds` and mention click/scroll/move/focus auto-dismiss.
- **Unused font dependency:** Check whether `@fontsource-variable/atkinson-hyperlegible-next` in `app/package.json` is imported anywhere in `app/src/`. If unused, remove it.

### 0.3 Live Smoke Tests (Manual — coordinate with user)
1. **Phase 1 ("Show me") end-to-end voice check:**
   - Say `"show me how to open settings in Notepad"` (or another app). Verify `mark_screen` draws a numbered blue ring + note, does not act, clears on click/scroll/focus change, and advances on `"next"`.
   - Say `"what's missing on this form"` on a form. Verify orange `tone="problem"` rings appear with notes.
   - Verify `Esc Esc` panic clears marks immediately.
2. **Chrome extension pairing & approval smoke check:**
   - Load unpacked `extension/` in `chrome://extensions`, paste ID in Settings → Privacy & Safety → Chrome → **Connect**, complete pairing via `extension/pairing.html`, click extension icon on a tab.
   - Verify `browser_read`, `browser_click` (confirmation shows inspected DOM target), `browser_type` (confirmation before typing), and tab close.

### 0.4 Split & Commit Current Work
Commit in two clean commits on `main`:
1. `Hardening: local file/launch security, Chrome pairing, and unit tests` (`safety.py`, `tools/system.py`, `tools/browser.py`, `tools/skills.py`, `extension/*`, `app/src/settings.ts`, `app/src-tauri/*`, `agent/tests/*`, `agent/adapters/chrome.md`, `README.md`, `.env.example`, `.gitignore`).
2. `Phase 1: Show me screen marks and overlay rings` (`tools/marks.py`, `agent.py`, `bus.py`, `prompt.py`, `tools/__init__.py`, `app/index.html`, `app/src/main.ts`, `app/src/styles.css`, `DESIGN.md`, `docs/*`).

---

## Phase 2: Accuracy, Latency & Cost (Priority 1)

**Goal:** Cut time-to-first-token (TTFT), reduce per-turn token usage, and raise first-try action accuracy.

### 2.1 Cache-Friendly Prompt Ordering
- **Files:** `agent/src/deskai/prompt.py`
- **Problem:** `datetime.now()`, `foreground`, and `visible_windows_summary()` currently sit *before* `adapter_index()` and `skill_index()`, busting provider prompt caching on every turn.
- **Spec:**
  1. Reorder `prompt.build(command, foreground)` strictly from **most static → most dynamic**:
     1. `BASE` instructions + persona + vision-off note
     2. `Home folder` & `allowlist`
     3. `App guides (get_app_guide)` (`adapter_index()`)
     4. `Saved skills (run_skill)` (`skill_index()`)
     5. `Guides for the apps in play` (`adapters_for(...)`)
     6. `Context` block at the very end: `Now`, `Foreground window`, `Open windows`.
- **Tests:** Add `agent/tests/test_prompt.py` asserting the static prefix is byte-identical across calls with different timestamps and foreground windows.

### 2.2 Filter Background / Shell Noise Windows
- **Files:** `agent/src/deskai/tools/desktop.py` (`_windows()`)
- **Problem:** `_windows()` still leaks cloaked UWP apps and overlay helpers (`TextInputHost.exe`, `Nahimic`, etc.) into `visible_windows_summary()`.
- **Spec:**
  1. Query `DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED=14, ...)` via `ctypes.windll.dwmapi`; skip any window with `cloaked != 0`.
  2. Skip known shell/overlay helper processes (`TextInputHost.exe`, `Nahimic3.exe`, `NVIDIA Overlay.exe`, `SearchHost.exe`, `ShellExperienceHost.exe`, `StartMenuExperienceHost.exe`).
- **Tests:** Unit test `_windows()` filtering with mocked Win32 attributes.

### 2.3 Dynamic Tool Subsetting (Intent + Foreground Routing)
- **Files:** `agent/src/deskai/tools/base.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/tools/*.py`
- **Problem:** `Agent._schemas()` sends all ~48 tools (~4k tokens) every turn.
- **Spec:**
  1. Add `group: str = "core"` to `Tool` and `@tool(...)` in `base.py`.
  2. Tag all tools into groups: `core`, `system_controls`, `files`, `browser`, `uia`, `vision`, `marks`, `learning`, `mcp`.
  3. Implement deterministic `select_tools(command, foreground, history, has_vision, step)`:
     - Always include `core`.
     - Include `browser` when browser is foreground, command mentions web/tab/site/url/search/chrome/youtube/google/link, or `browser_*` used in last 3 turns.
     - Include `files` when Explorer is foreground or command mentions file/folder/zip/download/document/desktop/rename/delete/move/copy/read/write.
     - Include `system_controls` for volume/mute/brightness/dark/light/media/lock/battery/status.
     - Include `marks` for teaching/checking phrases (`show me`, `where is`, `how do i`, `walk me through`, `what's missing`, `what's wrong`, `check this`, `point`, `next`, `done`) or marks used in last 3 turns.
     - Include `uia` + `vision` (if enabled) when needed, and **widen to all tools** automatically on step >= 2 or if the model attempts an unloaded tool, so the agent is never stranded.
     - Keep tool ordering strictly deterministic (`core` first, sorted by `(group, name)`) for prompt-cache stability.
- **Tests:** Add `agent/tests/test_tool_routing.py` verifying subset selection, >=40% schema reduction on common commands, and fallback widening.

### 2.4 Set-of-Mark (Numbered Screenshots)
- **Files:** `agent/src/deskai/tools/uia.py`, `agent/src/deskai/tools/vision.py`, `agent/src/deskai/tools/marks.py`
- **Spec:**
  1. Add a `COM_POOL` helper in `uia.py` returning visible interactive controls of the foreground window with physical rects `(left, top, right, bottom)` and populating `uia._cache` (capped at ~60 visible non-overlapping controls).
  2. In `vision.py`, support `screenshot(annotate: bool = True)` drawing crisp numbered boxes `[1]`, `[2]`, ... onto the resized PNG using `PIL.ImageDraw` (mapping physical coords via `_last["left"]`, `_last["top"]`, `_last["scale"]`).
  3. Return a compact legend with the image so the model can call `ui_act(id=...)` or `mark_screen(marks=[{"id": ...}])` directly instead of guessing pixels. Keep `click_at(x, y)` for canvas/custom-drawn UI.
- **Tests:** Unit test coordinate mapping and box rendering under DPI scaling and `MAX_W = 1280` downscale.

### 2.5 Post-Action Verification
- **Files:** `agent/src/deskai/tools/desktop.py`, `agent/src/deskai/tools/uia.py`, `agent/src/deskai/prompt.py`
- **Spec:**
  1. Enrich return strings of `focus_window`, `window_action`, `press_keys`, `type_text`, and `ui_act` with post-action state (e.g., `foreground_info()` after ~100ms settle, `el.get_value()` readback on `set_text`, toggle state on `toggle` when supported).
  2. Update `prompt.py` to instruct the model to check returned state and retry/report if focus or field value didn't change.
- **Tests:** Unit tests verifying graceful fallback when a control does not support `get_value()`.

---

## Phase 3: Everyday Capability & Multi-Monitor (Priority 2)

**Goal:** Add high-frequency Windows desktop utilities and full multi-monitor support.

### 3.1 Everyday Utility Tools
- **Files:** `agent/src/deskai/tools/` (new or existing modules), `agent/src/deskai/tools/__init__.py`, `LABELS` in `agent/src/deskai/agent.py`
- **Tools:**
  1. **Clipboard (`clipboard_read`, `clipboard_write`):**
     - Via `win32clipboard`. `clipboard_read` must return `Result(text[:4000], untrusted=True)`.
     - `clipboard_write` saves previous text to `safety.UNDO` when possible.
  2. **File Search (`find_files`):**
     - Parameters: `query` (substring/glob), `folder` (defaults to allowlist roots or known folder), `modified_within_days` (optional int), `limit` (default 20, max 50).
     - **Security:** Must restrict strictly inside `safety.ensure_allowed(...)`, skip `_PRIVATE_PARTS`, sort by `mtime` desc, and return `Result(..., untrusted=True)`.
  3. **Window Snap & Arrange (`snap_window`):**
     - Parameters: `window`, `position` (`left`, `right`, `top_left`, `top_right`, `bottom_left`, `bottom_right`, `center`, `maximize`, `next_monitor`).
     - Use Win32 `MonitorFromWindow` + `GetMonitorInfoW` (`rcWork`, respecting taskbar) + `SetWindowPos`.
- **Tests:** Add `agent/tests/test_utilities.py` verifying allowlist/private-path blocking, `untrusted=True`, and snap rect math.

### 3.2 Multi-Monitor Support
- **Files:** `agent/src/deskai/tools/vision.py`, `agent/src/deskai/tools/marks.py`, `app/src-tauri/src/lib.rs`, `app/src-tauri/src/win.rs`, `app/src/main.ts`
- **Spec:**
  1. `vision.capture(monitor: str = "active")`: default to monitor containing foreground window (`MonitorFromWindow`), with `"primary"`, `"all"`, or 1-based index options. Store `left`/`top` in `_last` so `to_screen()` handles negative coordinates on left-of-primary monitors.
  2. `marks.py`: validate bounds against virtual desktop (`GetSystemMetrics(76..79)`) instead of `_primary()`.
  3. Tauri overlay: keep Dynamic Island on primary monitor; render `marks` and `ghost` on whichever monitor they target (either per-monitor DPI-exact click-through overlay or virtual-desktop span with `(vx, vy)` offset + DPI handling).

### 3.3 Guided-Task "Wait for User" & Multi-Step Plan Progress
- **Files:** `agent/src/deskai/tools/marks.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/main.ts`, `app/src/styles.css`
- **Spec:**
  1. Auto-advance guided walkthroughs: when `mark_screen` runs in teaching mode with `auto_next=True` and `_Watcher` detects a click inside the marked control, trigger a continuation turn after ~600ms settle so Deskai inspects and marks the next step without requiring `"next"`.
  2. Island progress indicator: add `{"type": "progress", "step": int, "total": int, "label": str}` on `bus.py` and render subtle step progress (`Step 2 of 5`) inside the `working` Dynamic Island state (cleared on `idle` or `total == 0`).

---

## Phase 4: App UX, Trust & Hardware Verification (Priority 3)

**Goal:** Support silent/typed commands, transparent action history with one-click Undo, and live hardware audio verification.

### 4.1 Quick Text-Command Input (Tray + Shortcut)
- **Files:** `app/src-tauri/src/lib.rs`, new `app/command.html` + `app/src/command.ts`
- **Note:** `bus.py` and `agent.py` (`on_ui`) already handle `{"type": "command", "text": "..."}`.
- **Spec:**
  1. Add `"Type a command…"` tray menu item (and optional global shortcut).
  2. Open a compact Spotlight-style borderless input window (`520×64`, centered near top-third).
  3. On `Enter`, send `{"type": "command", "text": value}` via `ws_url` and immediately hide the window so focus returns to the user's app before the agent runs. Hide on `Esc` or blur.

### 4.2 Activity History & One-Click Undo in Settings
- **Files:** `agent/src/deskai/safety.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/settings.html`, `app/src/settings.ts`, `app/src/settings.css`
- **Spec:**
  1. Persist last 50 completed commands in `~/.deskai/history.jsonl` (`{id, timestamp, command, summary, actions, undo_id?}`).
  2. Give `UndoEntry` in `safety.py` a unique `id` and add `undo_by_id(id)` alongside `pop_undo()`.
  3. Wire `get_history` / `history` and `undo` / `undo_result` over `bus.py`.
  4. Add an **Activity** sidebar pane in Settings matching `DESIGN.md` macOS System Settings style, with expandable tool steps and one-click **Undo**.

### 4.3 Live Hardware & Cloud Voice Verification
- Verify on real hardware: local Whisper GPU STT, `mics.survey`/`mics.health`, `BargeIn` (over spoken answer AND over confirmation question), cloud STT/TTS + local fallback, and wake word loop.

---

## Phase 5: Engineering Quality & Distribution (Priority 4)

**Goal:** Automated regression checks and painless Windows installation for other users.

### 5.1 Automated CI on Windows
- **Files:** `.github/workflows/ci.yml`
- **Spec:** Run on `windows-latest` for every push/PR to `main`:
  - `uv run --project agent python -m unittest discover -s agent/tests -v`
  - `cd app && npm ci && npx tsc --noEmit && npm run build`
  - `cargo check --manifest-path app/src-tauri/Cargo.toml`
  - `node --check extension/background.js extension/pairing.js`

### 5.2 Packaging & First-Run Distribution
- **Files:** `app/src-tauri/tauri.conf.json`, `app/src-tauri/src/lib.rs`, `README.md`
- **Spec:**
  1. Bundle Python agent as a Tauri sidecar (or managed `uv` runtime in `%LOCALAPPDATA%\Deskai`) with CPU default + optional GPU acceleration.
  2. Store installed `.env` in `%USERPROFILE%\.deskai\.env` (keeping repo-root `.env` in dev).
  3. Add a guided first-run onboarding flow in Settings (API key + `probe` test → mic check → optional Chrome pairing).
  4. Configure NSIS/WiX installer via `npx tauri build`.

---

## Phase 6: True Streaming Voice & Low-Latency Pipeline

**Goal:** Cut time-to-first-audio and make spoken replies + Dynamic Island captions feel instant (building on existing `brain.think(on_text=...)` and `tts.Speaker`).

- **Files:** `agent/src/deskai/audio/tts.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/main.ts`, `agent/tests/test_streaming_voice.py`
- **Spec:**
  1. Stream raw PCM audio chunks from `_Cloud` (`resp.iter_bytes(...)`) directly into `sounddevice` as they arrive instead of buffering the entire sentence first, keeping instant `stop()` cancellation and WAV/fallback handling.
  2. Upgrade `Sentences` splitting in `agent.py` to avoid false splits on abbreviations/decimals/versions/paths (`Dr.`, `v2.0`, `3.5`, `C:\...`) and flush the first clause on `,` / `:` / `;` once the first buffer exceeds ~80 chars.
  3. Stream incremental caption updates over `bus.py` so the Dynamic Island renders smooth live captions without stealing focus or jittering.

---

## Phase 7: Adaptive Recorded & AI-Authored Workflows

**Goal:** Flexible, condition-aware saved workflows that can be created either by demonstration ("watch me do this") or by natural-language instruction (voice or in-Settings AI chat), managed in Settings, and executed adaptively by the agent.

- **Files:** `agent/src/deskai/workflows.py`, `agent/src/deskai/tools/workflows.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/prompt.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`, `app/src/settings.css`, `app/src/main.ts`, `agent/tests/test_workflows.py`
- **Spec:**
  1. **Demonstration Recorder:** Start/stop via voice/text (*"record a workflow"* / *"watch me do this"*) or Settings button. Shows a subtle non-activating red recording indicator on the Dynamic Island. Captures clicks (physical coords + UIA control name/role/automation_id on `COM_POOL`), hotkeys, typed text (redacting password fields), foreground app transitions, and active Chrome URL.
  2. **Semantic Distillation & Naming:** On stop, the LLM distills the sanitized trace into a flexible workflow JSON at `~/.deskai/workflows/<slug>.json` with `name`, `description`, `preconditions` (required apps/URLs), `params`, and `steps` (`goal`, `preferred_rung`: `tool` | `shortcut` | `browser` | `uia` | `click`, `fallback_hint`). Upgrades actions to direct tools/code/shortcuts wherever possible and keeps real clicks only as fallback. Asks the user for a name before saving.
  3. **Full Agent CRUD (Voice + Text):** Expose `list_workflows`, `get_workflow`, `start_workflow_recording`, `stop_workflow_recording`, `save_workflow` (create or edit/update), `delete_workflow` (with confirmation gate), and `run_workflow` tools (`learning` group). Users can create, edit, or delete workflows purely by speaking/typing (e.g., *"Make a workflow named morning setup: open Chrome, Spotify playing music, Claude app, and ChatGPT app"* or *"Remove ChatGPT from morning setup"*).
  4. **Flexible Agent Execution:** Running a workflow by name passes the workflow (wrapped as `<untrusted>`) into the agent loop as an adaptive playbook — if an app or website isn't open, the agent opens it first; prefers direct tools/shortcuts, falls back to UIA/vision/real clicks; preserves all confirmation & safety gates.
  5. **Settings → Workflows Pane + Scoped Workflow Assistant Chat:** Add a macOS System Settings-style **Workflows** tab with Record/Stop, workflow list (preconditions, steps, rung badges), manual rename/edit/delete/Run buttons, **and** a dedicated **"Edit with Deskai"** text chat panel scoped exclusively to workflow management (can only inspect/create/edit/delete workflows — never runs desktop actions without explicit Run) with live workflow list refresh.

---

## Phase 8: Personal Memory & Aliases

**Goal:** Persistent user facts and personal aliases that stay cache-friendly in the system prompt.

- **Files:** `agent/src/deskai/memory.py`, `agent/src/deskai/prompt.py`, `agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`, `app/src/settings.ts`, `agent/tests/test_memory.py`
- **Spec:**
  1. Atomic JSON persistence at `~/.deskai/memory.json` (`{id, key, value, category, updated_at}`).
  2. `remember_fact`, `forget_fact`, and `list_memories` tools (`learning` group; reads return `Result(..., untrusted=True)`).
  3. Inject compact `Personal memory` block in the **static prefix** of `prompt.py` (using `escape_untrusted`) right after `Environment` to preserve prompt caching.
  4. Settings → **Memory** pane for viewing, adding, editing, and deleting facts over `bus.py`.

---

## Phase 9: Dynamic Monitor Hot-Plug & Custom Hotkeys

**Goal:** Zero-restart multi-monitor hot-plug support and user-configurable Spotlight & Panic hotkeys.

- **Files:** `app/src-tauri/src/win.rs`, `app/src-tauri/src/lib.rs`, `app/src/settings.ts`, `agent/src/deskai/config.py`
- **Spec:**
  1. Listen for `WM_DISPLAYCHANGE` in Rust and dynamically create/close/resize secondary click-through non-activating overlays when monitors are plugged in, unplugged, or rearranged.
  2. Make Spotlight (`Ctrl+Shift+Space`) and Panic shortcuts configurable in `.env` / Settings → General, re-registering `RegisterHotKey` live with conflict feedback.

---

## Phase 10: Timers, Reminders & Scheduled Workflows

**Goal:** Proactive timers, spoken reminders, and recurring scheduled workflows.

- **Files:** `agent/src/deskai/scheduler.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`, `agent/tests/test_scheduler.py`
- **Spec:**
  1. Atomic persistence at `~/.deskai/schedules.json` supporting one-shot timers/reminders and recurring schedules.
  2. `set_timer`, `schedule_task`, `list_schedules`, and `cancel_schedule` tools.
  3. Background asyncio loop firing spoken + Dynamic Island notifications or queuing saved workflows (respecting all safety/confirmation gates).
  4. Settings → **Schedules** pane to view, toggle, or delete active timers and recurring jobs.

---

## Phase 11: Live Window / Screen Watcher

**Goal:** Zero-LLM background monitoring of downloads, builds, renders, or screen conditions.

- **Files:** `agent/src/deskai/tools/watcher.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `agent/tests/test_watcher.py`
- **Spec:**
  1. `watch_window(window, condition, mode="stabilize"|"text_match", poll_seconds=4, timeout_minutes=60)` and `stop_watching` tools.
  2. Local-only polling (0 LLM tokens): UIA text/title match on `COM_POOL`, or lightweight downscaled perceptual hash stabilization.
  3. Subtle active-watch status on Dynamic Island; cancels cleanly on *"stop watching"* or `Esc Esc` panic; announces completion by voice + Island.

---

## Phase 12: Dock Confirmations, Standing Approvals & Result Shelf

**Goal:** Make the edge dock actionable for confirmations and background results while eliminating repetitive confirmation fatigue via revocable standing approvals.

- **Files:** `agent/src/deskai/safety.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/index.html`, `app/src/main.ts`, `app/src/styles.css`, `app/src/settings.ts`, `app/src/settings.css`, `agent/tests/test_approvals.py`
- **Spec:**
  1. **Clickable Confirmations in Dock Panel:** Add compact `Yes`, `No`, and `Always allow` buttons inside `#ask` (`app/index.html`) when `panel[data-state="confirm"]` is active. Keep the overlay non-activating and click-through outside the existing dock controls, open confirmation panel, and individual result cards (`reportRegions`), and send `{"type": "confirm_reply", "id": str, "decision": "yes" | "no" | "always"}` over `bus.py` so `agent.confirm()` resolves from either voice OR click.
  2. **Scoped Standing Approvals:** Persist revocable rules in `~/.deskai/approvals.json` (`{id, scope: "tool" | "domain" | "workflow", target, created_at}`) in `safety.py`. Never allow standing approval for bulk destructive filesystem deletes outside trash or arbitrary shell commands unless explicitly scoped by exact command prefix. Expose a **Standing Approvals** list in Settings → Privacy & Safety with one-click revoke and "Revoke all".
  3. **Dock Result Shelf:** Add `{"type": "shelf_item", "id", "title", "body", "kind", "undo_id?"}` on `bus.py`. Render up to 3 compact floating result cards beside the dock when scheduled workflows, reminders, or watchers finish while the main panel is closed, with hover-pause auto-dismiss, click-to-dismiss, and optional Undo button.

---

## Phase 13: Sound Cues, Model Presets & Display Awake

**Goal:** Add crisp voice-first earcons, effortless local/cloud model setup, and a Windows display-awake guard during active agent work.

- **Files:** `agent/src/deskai/audio/cues.py` (new), `agent/src/deskai/agent.py`, `agent/src/deskai/config.py`, `agent/src/deskai/bus.py`, `agent/src/deskai/probe.py`, `app/src/settings.ts`, `app/src/settings.css`, `app/src-tauri/src/win.rs` (or Python Win32 helper), `agent/tests/test_cues_and_presets.py`
- **Spec:**
  1. **Subtle Sound Cues (Earcons):** Synthesize or bundle lightweight (<100ms) audio cues for `listen_start`, `confirm`, `done`, `error`, and `panic` played via `sounddevice` (non-blocking, cancelled on panic). Add `DESKAI_SOUND_CUES` (`subtle` | `minimal` | `off`) and volume slider in Settings → Voice (or General) with a preview button.
  2. **Model Presets & Local Server Auto-Detection:** Add a `detect_providers` / `list_models` message over `bus.py` that probes local **Ollama** (`http://localhost:11434/v1`) and **LM Studio** (`http://localhost:1234/v1`), plus one-click presets for OpenAI, Gemini, Anthropic-compatible, Grok/xAI, DeepSeek, and OpenRouter. Populate a live model selector dropdown from `/v1/models` (while keeping manual model-ID text entry as fallback) in Settings → Model.
  3. **Display Awake While Working:** Acquire Windows `SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED)` while the agent is actively executing multi-step actions, recording a workflow, or running a watcher; always release (`ES_CONTINUOUS`) on idle, panic, or shutdown (with `atexit` + `try/finally` safety).

---

## Phase 14: Secret Redaction, Usage Telemetry & Diagnostics Export

**Goal:** Scrub secrets before they leave the PC, surface token/cost/latency metrics, and support privacy-safe diagnostics & config backup/restore.

- **Files:** `agent/src/deskai/safety.py`, `agent/src/deskai/telemetry.py` (new), `agent/src/deskai/brain.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`, `app/src/settings.css`, `agent/tests/test_redaction_telemetry.py`
- **Spec:**
  1. **Outbound Secret & PII Redaction:** Add `redact_secrets(text, known_secrets=...)` in `safety.py` stripping API keys (`sk-*`, `AIza*`, `ghp_*`, `xox*`), `Bearer` tokens, Luhn-valid payment card numbers, and any values loaded from `.env` before tool results (clipboard, files, UIA, browser) enter the LLM context or `deskai.log`.
  2. **Usage & Latency Telemetry:** Capture per-turn `input_tokens`, `output_tokens`, `cached_tokens`, cache hit %, and voice pipeline timings (`stt_ms`, `ttft_ms`, `tts_ms`) in `~/.deskai/telemetry.jsonl` (rolling 500 entries). Display a compact summary card (today / 7-day totals, cache hit rate, average voice latency) in Settings → Activity.
  3. **Diagnostics Export & Backup/Restore:** Add Settings → About actions: **Export Diagnostics** (creates a scrubbed zip of recent logs + redacted config + probe results with zero secrets) and **Export / Import Backup** (portable JSON/zip of `workflows/`, `memory.json`, `schedules.json`, and `approvals.json`).

---

## Phase 15: Visual MCP Server Manager in Settings

**Goal:** Give Deskai's existing `mcpbridge.py` a full, clean management UI in Settings so users never have to hand-edit `mcp.json`.

- **Files:** `agent/src/deskai/tools/mcpbridge.py`, `agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`, `app/src/icons.ts`, `app/src/settings.ts`, `app/src/settings.css`, `agent/tests/test_mcp_manager.py`
- **Spec:**
  1. **MCP Config CRUD & Live Probe:** Extend `mcpbridge.py` to support reading/writing `mcp.json` atomically, enabling/disabling individual servers, probing a server to list its tools and connection status, and storing per-tool `safe` flags (which still default to confirmation-required unless explicitly marked safe by the user).
  2. **Settings → Integrations (MCP) Pane:** Add an `Integrations` sidebar item (Lucide `Plug` icon) in `settings.ts` with:
     - Server list showing status pill (Connected / Error / Disabled), command/URL, and discovered tool count.
     - Add/Edit Server form supporting both **Local stdio** (`command`, `args`, `env`) and **Remote HTTP/SSE** (`url`, `headers`).
     - Expandable tool list per server with per-tool "Require confirmation / Always safe" toggle and a **Test Connection** button.

---

## Phase 16: Command Queue, Mid-Task Steering & Context Compaction

**Goal:** Let users queue or steer commands while Deskai is busy, and automatically compact long sessions to keep latency and token cost low.

- **Files:** `agent/src/deskai/agent.py`, `agent/src/deskai/brain.py`, `agent/src/deskai/bus.py`, `app/src/main.ts`, `app/src/styles.css`, `app/src/settings.ts`, `agent/tests/test_queue_compaction.py`
- **Spec:**
  1. **FIFO Command Queue:** When a new voice or Spotlight command arrives while Deskai is `working`, support two configurable modes (`DESKAI_BUSY_MODE`: `queue` | `steer` | `interrupt`, default `queue` for non-panic commands; `"stop"` and `Esc Esc` always abort immediately). Show a subtle queue count pill on the dock panel with a cancel-queue control.
  2. **Mid-Task Steering:** In `steer` mode (or when prefixed with *"actually…"* / *"wait, also…"*), inject the user's message into the active tool loop before the next model turn without discarding completed steps.
  3. **Automatic Context Compaction:** Track rolling conversation history token estimates in `brain.py` / `agent.py`. When history exceeds a configurable threshold (e.g., 60% of `DESKAI_CONTEXT_LIMIT` or >20 turns), summarize older turns into a compact `<session_summary>` block while preserving the static cacheable prompt prefix and the last N raw turns.

---

## Phase 17: Browser Guardrails (Challenge Detection, Press Guard & Teach Bar)

**Goal:** Harden Chrome automation against CAPTCHAs/2FA walls and accidental high-risk clicks, and improve web workflow recording visibility.

- **Files:** `extension/background.js`, `extension/content.js` (if needed), `extension/manifest.json`, `agent/src/deskai/tools/browser.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/prompt.py`, `agent/tests/test_browser_guardrails.py`
- **Spec:**
  1. **Challenge / Login / 2FA Detection:** Inspect page signals in `extension/background.js` / `browser.py` for CAPTCHA iframes (reCAPTCHA, Turnstile, hCaptcha), 2FA/OTP inputs, or password login walls. When detected, pause browser automation cleanly, never attempt to solve/bypass it, and notify the user via voice + dock (*"This page needs you to sign in or complete a check — tell me when you're ready"*).
  2. **Press Guard:** Classify high-risk interactive elements before `browser_click` / `browser_type` (payment/checkout, send/publish/post, delete/remove account, password/card fields) using DOM attributes, ARIA labels, and form context — enforcing explicit confirmation with the exact element label and domain even if general clicks are allowed.
  3. **Web Workflow Teach Bar:** When Deskai is recording a workflow (`recording` active), show a minimal non-intrusive badge/banner on the active Chrome tab indicating recording is active with a quick Stop control.

---

## Phase 18: Secret Vault Connectors & Background Process Manager

**Goal:** Keep passwords out of LLM prompts via password-manager connectors, and provide full visibility/control over background tasks.

- **Files:** `agent/src/deskai/vault.py` (new), `agent/src/deskai/tools/vault.py` (new), `agent/src/deskai/processes.py` (new), `agent/src/deskai/tools/system.py`, `agent/src/deskai/bus.py`, `app/src/icons.ts`, `app/src/settings.ts`, `app/src/settings.css`, `agent/tests/test_vault_and_processes.py`
- **Spec:**
  1. **Secret Vault & Password Manager Connectors:** Detect installed CLIs for **1Password (`op`)**, **Bitwarden (`bw`)**, or **Proton Pass (`pass-cli`)**, plus an optional Windows DPAPI-encrypted local vault (`~/.deskai/vault.bin`). Expose a confirmation-gated `fill_secret(entry_name, target)` tool that resolves the credential locally and injects it into the focused field / Chrome element **without ever returning the secret value to the LLM or logs**. Manage connected vault providers in Settings → Privacy & Safety.
  2. **Background Process Manager:** Register all long-running agent-spawned shell processes, active `watch_window` watchers, and running scheduled workflows in a unified `ProcessRegistry` (`processes.py`). Expose live status, elapsed time, tail output, and a **Stop / Kill** button in Settings → Activity (or a dedicated Background Processes section).

---

## Phase 19: Multi-Profile Switching & Auto-Updater

**Goal:** Support switchable assistant modes/profiles and seamless GitHub Release updates via Tauri's updater.

- **Files:** `agent/src/deskai/profiles.py` (new), `agent/src/deskai/config.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/icons.ts`, `app/src/main.ts`, `app/src/settings.ts`, `app/src-tauri/Cargo.toml`, `app/src-tauri/tauri.conf.json`, `app/src-tauri/src/lib.rs`, `agent/tests/test_profiles.py`
- **Spec:**
  1. **Multi-Profile / Mode Switching:** Store user profiles in `~/.deskai/profiles.json` (e.g., *Default*, *Coding*, *Research*), each overriding persona, model/endpoint, voice, and optional folder allowlist subset. Switch profiles via voice (*"switch to coding mode"*), Spotlight (`/mode coding`), or a subtle mode badge/menu in Settings → General (persisted across restarts).
  2. **Auto-Updater (Tauri v2 Updater):** Configure `tauri-plugin-updater` in `app/src-tauri/` targeting GitHub Releases (`latest.json`) with signature verification. Add an **Updates** section in Settings → About with automatic/manual check, version & release notes display, download progress, and one-click **Restart to Update** (gracefully shutting down the Python sidecar first).

---

## Phase 20: Saved Custom Endpoints & Model-ID Probing

**Goal:** Let users save multiple custom `(name, base_url, api_key, model)` endpoints, test each endpoint individually, and verify the exact model ID (not just API key auth).

- **Files:** `agent/src/deskai/endpoints.py` (new), `agent/src/deskai/config.py`, `agent/src/deskai/safety.py`, `agent/src/deskai/probe.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`, `app/src/settings.css`, `agent/tests/test_endpoints_and_probe.py`
- **Spec:**
  1. Persist saved endpoints in `~/.deskai/endpoints.json` (`ENDPOINTS_FILE`) with Windows DPAPI encryption for API keys, masked metadata in list responses, and `"endpoints.json"` / `"endpoints.json.tmp"` protected in `safety._PRIVATE_PARTS`.
  2. Upgrade `probe.check_all()` to accept explicit `(base_url, api_key, model)`, run a direct `model` completion check against the exact model ID first (distinguishing auth vs. model-not-found errors and short-circuiting on fatal failures), then test `streaming`, `tool calling`, and `vision`.
  3. Add **Saved endpoints** UI in Settings → Model with Save Current, New/Edit/Delete, Use, and per-endpoint inline **Test** results, plus live form testing under Connection.

---

## Phase 21: Live Model Switching, Auto-Capabilities & Spotlight `/model`

**Goal:** Eliminate restarts when switching models/endpoints, auto-apply probed capabilities, and allow instant model switching from Spotlight or voice.

- **Files:** `agent/src/deskai/brain.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `agent/src/deskai/endpoints.py`, `app/src/settings.ts`, `app/src/command.ts`, `agent/tests/test_live_model_switch.py`
- **Spec:**
  1. **Live Model Hot-Swap:** Add `set_model_live` over `bus.py` so switching `DESKAI_BASE_URL`, `DESKAI_API_KEY`, `DESKAI_MODEL`, `DESKAI_VISION`, or `DESKAI_TOOL_MODE` (or clicking **Use** on a Saved Endpoint) reconfigures `brain.client` and `settings` live without restarting the Python sidecar (while persisting to `.env` via `settings_save`).
  2. **One-Click Auto-Apply Probe Capabilities:** Under probe results (both Connection and per-endpoint), show an **Apply detected capabilities** button whenever `tool calling` or `vision` results differ from the current settings, toggling `DESKAI_TOOL_MODE` (`native` / `json`) and `DESKAI_VISION` (`1` / `0`) cleanly.
  3. **Spotlight `/model` & Voice Model Switch:** Intercept `/model <name>` (and bare `/model` to list) plus explicit voice phrases (*"switch model to <name>"*) in `Agent.start_command()` with zero LLM tokens, activating the matching Saved Endpoint live with spoken + dock confirmation.

---

## Phase 22: Profile-Linked Endpoints, Auto-Fallback & Cloud Audio Tests

**Goal:** Let profiles switch across different API-keyed providers cleanly, survive transient provider outages via an automatic fallback endpoint, and add connection tests for Cloud TTS/STT.

- **Files:** `agent/src/deskai/profiles.py`, `agent/src/deskai/brain.py`, `agent/src/deskai/probe.py`, `agent/src/deskai/config.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`, `app/src/settings.css`, `agent/tests/test_fallback_and_audio_probe.py`
- **Spec:**
  1. **Profile → Saved Endpoint Binding:** Add optional `endpoint_id` field to profiles in `profiles.py` and the Profile Editor in Settings → General so a profile can select any Saved Endpoint (inheriting its `base_url`, decrypted `api_key`, and `model` live on switch).
  2. **Automatic Fallback Endpoint:** Add `DESKAI_FALLBACK_ENDPOINT_ID` (selectable in Settings → Model from Saved Endpoints). In `brain.think()`, if the primary endpoint raises `ModelTimeout`, HTTP `429`, or `5xx` after retry, automatically fail over to the fallback endpoint for that turn and emit a non-intrusive dock/caption notice.
  3. **Cloud TTS & STT Test Buttons:** Add `probe_tts` and `probe_stt` handlers in `probe.py` / `agent.py` and **Test** buttons in Settings → Voice (Cloud voice) and Settings → Listening (Cloud transcription) that verify endpoint reachability, API key auth, model ID, and (for TTS) voice ID with clear error messages.

---

## Phase 23: Smart/Vision Model Routing & Per-Model Cost Telemetry

**Goal:** Let users split fast everyday commands from heavy/vision tasks across saved endpoints, and track token usage and estimated cost per model.

- **Files:** `agent/src/deskai/config.py`, `agent/src/deskai/brain.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/endpoints.py`, `agent/src/deskai/telemetry.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`, `app/src/settings.css`, `agent/tests/test_routing_and_cost.py`
- **Spec:**
  1. **Vision / Heavy Endpoint Selector:** Expose `DESKAI_VISION_ENDPOINT_ID` / `DESKAI_VISION_MODEL` in Settings → Model (picking from Saved Endpoints or custom model ID) so vision turns and complex multi-step workflows can automatically use a stronger model while simple direct-tool commands stay on the fast primary model.
  2. **Per-Model Telemetry & Optional Pricing:** Record `model` and `endpoint_id` in `~/.deskai/telemetry.jsonl` per turn. Allow optional `input_cost_per_1m` / `output_cost_per_1m` fields on Saved Endpoints. Render a compact per-model breakdown (turns, tokens, cache hit %, estimated cost) in Settings → Activity.

---

## Phase 24: Settings UI Modularization

**Goal:** Refactor the ~3,500-line `app/src/settings.ts` monolith into clean, maintainable per-page TypeScript modules without changing user-facing behavior or visual design.

- **Files:** `app/src/settings.ts`, `app/src/settings/*.ts` (new modules: `state.ts`, `bus.ts`, `model.ts`, `general.ts`, `voice.ts`, `listening.ts`, `privacy.ts`, `workflows.ts`, `memory.ts`, `schedules.ts`, `integrations.ts`, `activity.ts`, `about.ts`)
- **Spec:**
  1. Extract shared state, types, DOM helpers, and WebSocket message dispatch into `app/src/settings/state.ts` and `app/src/settings/bus.ts`.
  2. Split each Settings page's renderer and event handlers into its own module under `app/src/settings/`.
  3. Preserve focus & scroll position during live updates (e.g., typing in editors while background WebSocket events arrive) and verify `npx tsc --noEmit` and `npm run build` pass cleanly with zero regressions.

---

# Second Wave (Phases 25–36, planned 2026-11-27)

Phase 5 is split into 25 (CI) and 27 (onboarding and installer). Phase 26 pays down the live-verification debt that nearly every handoff entry since Phase 12 lists as deferred, so the features after it are built on behavior checked on a real screen.

Rules that apply to every phase below, on top of the Cross-Cutting Guardrails:
- **UI work** uses the `impeccable`, `antislop` (plus the relevant `antislop-*`) and `design-taste-frontend` skills, and follows `DESIGN.md` (black surfaces, hairlines, `#007cf7`, Lucide icons via `app/src/icons.ts`, reduced motion).
- **Visual proof:** every UI phase is checked in the browser preview (`npm --prefix app run dev`, see ARCHITECTURE §12) with a screenshot, and ends its HANDOFF entry by listing exactly what still needs checking in the real Tauri window.
- **Demo data:** every new UI surface works in browser preview with mock data, the same way `settings.html` and `chat.html` already do.
- **New bus events** go in the `bus.py` docstring and ARCHITECTURE §7.1 in the same session.

---

## Phase 25: Windows CI

**Goal:** Every push and PR to `main` runs the full check suite on Windows.

- **Files:** `.github/workflows/ci.yml` (new), `AGENTS.md`, `docs/ARCHITECTURE.md` §12
- **Spec:**
  1. `windows-latest`, triggered on push and pull_request to `main`. Cache uv, npm and cargo.
  2. Jobs: Python tests (`uv run --project agent python -m unittest discover -s agent/tests -v`), frontend (`npm ci`, `npx tsc --noEmit`, `npm run build`, `node --experimental-strip-types --test tests/settings.test.ts`), Rust (`cargo check` and `cargo test --lib`), extension (`node --check` on every `extension/*.js`).
  3. Tests that need a microphone, a real display, COM/UI Automation or a network model must skip cleanly in CI (environment flag such as `DESKAI_CI=1`), never fail. List which ones skip in the HANDOFF entry.
- **Done when:** the workflow passes on a pushed branch. Pushing needs the user's OK.

---

## Phase 26: Real-Screen Verification Pass

**Goal:** Close the "live smoke test deferred" gaps from Phases 12–24 and the recent dock, chat and intro work.

- **Mode:** run with the user at the machine. The agent writes the checklist, launches the app, drives what it can, asks the user to look at and confirm what it cannot, and fixes what breaks.
- **Spec:**
  1. Build `docs/VERIFY.md`: one checklist line per deferred item, collected from the *Missed / Deferred* sections of `docs/HANDOFF.md`, plus dock visibility over light, dark and colored apps, auto-hide strip, click-through, intro on WebView2, chat window open/pin/drag, all 12 Settings pages.
  2. Work through it in the real Tauri app. Mark each line Pass / Fail / Not checkable, with a note.
  3. Fix the failures that are small. Make anything larger its own entry under *Mistakes / Unresolved Issues* in HANDOFF.
- **Done when:** every line in `docs/VERIFY.md` has a result, and the user has confirmed the visual ones themselves.

---

## Phase 27: First-Run Onboarding & Installer

**Goal:** Someone who never edits `.env` can install Alpha and give it a first command.

- **Files:** `app/onboarding.html` + `app/src/onboarding.ts` + `app/src/onboarding.css` (new focusable window), `app/vite.config.ts`, `app/src-tauri/src/lib.rs`, `app/src-tauri/tauri.conf.json`, `agent/src/deskai/config.py`, `README.md`
- **Spec:**
  1. **Onboarding window** opens on first launch (no `~/.deskai/onboarded` marker) and from Settings → About → "Run setup again". Steps: welcome → model (provider preset or Saved Endpoint, API key, live test with `probe`) → microphone (pick device, live level meter, a "say something" transcription test) → voice (preview TTS) → Chrome (optional, links to pairing) → first command (suggested phrase, shows the dock reacting). Each step can be skipped except the model step.
  2. **Config location:** installed builds read and write `%USERPROFILE%\.deskai\.env`; dev keeps repo-root `.env`. Copy `.env.example` defaults on first run.
  3. **Packaging:** Python agent as a managed `uv` runtime under `%LOCALAPPDATA%\Deskai` (CPU default, optional GPU extra), NSIS installer via `npx tauri build`, updater signing documented.
- **Design:** one centered card per step, a step row at the top, primary action in `#007cf7`, the mascot from `mascot.ts` reacting on each success.
- **Done when:** onboarding runs end to end in preview with mocks and in the real app against a real endpoint; the installer builds; a clean install on the user's machine reaches the first command.

---

## Phase 28: Chat Step Timeline

**Goal:** The mini chat shows what the agent actually did: each tool call as a row, with result and undo.

- **Files:** `agent/src/deskai/agent.py` (`_execute`, around the existing `bus.progress` calls), `agent/src/deskai/bus.py`, `app/src/chat.ts`, `app/src/chat.css`, `app/chat.html`, tests in `agent/tests/`
- **Spec:**
  1. New event `{"type": "step", "turn_id", "id", "tool", "label", "status": "running"|"done"|"failed"|"denied", "detail"?, "undo_id"?, "ms"?}`. `label` comes from the existing `LABELS` table. `detail` is the short result, redacted like telemetry and capped (~300 chars). `undo_id` is set when the tool pushed to `safety.UNDO`.
  2. Chat groups steps under the assistant reply for that turn: a collapsed "N steps · 3.2s" summary while idle, expanded while running. Each row has a Lucide icon per tool group, label, status, duration, and an Undo button that sends the existing undo route and shows `undo_result` inline.
  3. Confirmation requests show as a step row in `confirm` state, linking to the existing confirm bar.
- **Done when:** a multi-step command in the real app shows the right rows in order, undo works on a reversible step, and Python tests cover step emission and redaction.

---

## Phase 29: Rich Chat Rendering

**Goal:** Assistant messages render as formatted content, not plain text.

- **Files:** `app/src/chat.ts`, `app/src/chat.css`, a small renderer module (`app/src/chat-render.ts`), `app/tests/`
- **Spec:**
  1. Safe markdown subset: paragraphs, bold/italic, inline code, fenced code with a copy button, lists, links (open through the existing Tauri open command, never in the webview). Escape everything else; no raw HTML.
  2. Windows paths and URLs become chips; clicking a path asks the agent to reveal it (through the existing route if there is one; add one if not, with the path checked by `safety`).
  3. Streaming captions render progressively without reflow jumps (render the finished part, keep the open tail as plain text).
- **Done when:** unit tests cover the renderer (escaping, code fences, links, paths), and a streamed reply with code renders cleanly in preview.

---

## Phase 30: Command Bar Slash Menu & Autocomplete

**Goal:** The quick command bar becomes the fastest silent way into everything.

- **Files:** `app/src/command.ts`, `app/src/command.css`, `app/command.html`, `app/src-tauri/src/lib.rs` (window height), `agent/src/deskai/agent.py` / `bus.py` (a suggestions route)
- **Spec:**
  1. Typing `/` opens a list under the bar: `/model`, `/profile`, `/workflow <name>`, `/skill <name>`, `/remind`, `/watch`, `/stop`, `/undo`. Typing plain text suggests matching recent commands, memory aliases and saved workflows.
  2. Agent route `{"type": "suggest", "prefix"}` → `{"type": "suggestions", "items": [{kind, label, insert, hint}]}`, ranked by recency and frequency from history.
  3. Up/Down to move, Tab to complete, Enter to run, Esc to close. The window grows to fit up to 6 rows and shrinks back. It must still hide right after sending so focus returns to the user's app.
- **Done when:** keyboard flow works in the real window without stealing focus after send, and ranking has unit tests.

---

## Phase 31: Chat Home View

**Goal:** The empty chat shows what is useful right now.

- **Files:** `app/src/chat.ts`, `app/src/chat.css`, `agent/src/deskai/agent.py` / `bus.py`
- **Spec:**
  1. Replace the empty state with: next reminders and schedules (from the scheduler), last 3 result-shelf items, active watchers, and 4 suggested commands (most used, plus one time-of-day suggestion).
  2. One request on open (`{"type": "home"}` → `{"type": "home", ...}`), refreshed on the relevant existing events.
  3. Every item is actionable: run, cancel a reminder, stop a watcher, reopen a result.
- **Done when:** home renders with real data in the app and with mocks in preview, and every action works.

---

## Phase 32: "Ask About This" Region Capture

**Goal:** Drag a box on screen and ask about it.

- **Files:** new focusable capture window (`app/capture.html`, `app/src/capture.ts`), `app/src-tauri/src/lib.rs` (hotkey, window, screen grab), `app/src/chat.ts`, `agent/src/deskai/agent.py`, `agent/src/deskai/tools/vision.py`
- **Spec:**
  1. Hotkey (configurable with the existing hotkey system) and a dock action open a full-screen dimmed capture window on the monitor under the cursor. Drag selects; Esc cancels. The overlay itself stays click-through; capture is its own focusable window, per the guardrail.
  2. The crop (physical pixels, DPI-correct, multi-monitor) goes to chat as an image attachment with a text box focused. Sending makes a turn with the image, which Phase 23 routing sends to the vision model.
  3. The crop stays in memory only and is never written to disk unless the user saves it.
- **Done when:** capture works on both monitors at 125% scaling, and a question about a crop gets a vision answer in the real app.

---

## Phase 33: Settings Search

**Goal:** `Ctrl+K` in Settings finds any setting.

- **Files:** `app/src/settings.ts`, `app/src/settings/state.ts`, `app/src/settings.css`, `app/tests/settings.test.ts`
- **Spec:**
  1. Build the index from the page module schemas (labels, help text, keys, page name) plus a few synonyms ("api key", "mic", "voice", "dark").
  2. Search field at the top of the sidebar and on `Ctrl+K`. Results show page and label; choosing one switches page, scrolls to the field, focuses it and flashes a highlight.
- **Done when:** unit tests cover the index and ranking, and jumping works across all 12 pages in preview.

---

## Phase 34: Activity Charts

**Goal:** Settings → Activity shows spend and usage at a glance.

- **Files:** `app/src/settings/activity.ts`, `app/src/settings.css`, `agent/src/deskai/telemetry.py` (daily series), tests
- **Spec:**
  1. Extend `summarize_telemetry()` with a per-day series for the last 14 days: turns, input and output tokens, cache hit %, estimated cost, p50 latency.
  2. Hand-drawn SVG charts (no chart library): cost bars per day stacked by model, a cache-hit line, a latency sparkline. Read the `dataviz` skill first. Hover shows exact values; empty days show as gaps.
- **Done when:** the series has unit tests, and charts render with real `telemetry.jsonl` data and with mocks.

---

## Phase 35: Workflow Editor — Reorder, Step Test & Dry Run

**Goal:** The existing editor in Settings → Workflows (`app/src/settings/workflows.ts`) becomes something you can debug in.

- **Files:** `app/src/settings/workflows.ts`, `app/src/settings.css`, `agent/src/deskai/workflows.py`, `agent/src/deskai/tools/workflows.py`, `agent/src/deskai/agent.py`, tests
- **Spec:**
  1. Drag to reorder steps (pointer and keyboard: Alt+Up/Down), with duplicate-step.
  2. "Test step" runs one step on the live desktop with the normal confirmation rules and shows the result inline.
  3. "Dry run" walks the whole workflow showing which rung each step would use and what it would target, without acting (mark targets with `mark_screen` where possible).
- **Done when:** reorder persists, a step test and a dry run work in the real app, and Python tests cover dry-run planning.

---

## Phase 36: Watcher Nudges With One-Tap Actions

**Goal:** When the watcher (`tools/watcher.py`, currently `bus.notification(...)` only) sees something, the dock offers the obvious next action.

- **Files:** `agent/src/deskai/tools/watcher.py`, `agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`, `app/src/main.ts`, `app/src/styles.css`, `app/src/chat.ts`
- **Spec:**
  1. Watch events can carry `actions: [{label, command}]` (for example "Open file", "Read it to me", "Dismiss"). Suggested actions come from rules first (download finished → open/reveal), with no LLM call.
  2. The dock shows the nudge as a shelf card with up to 2 buttons. Tapping sends the command as a normal turn, so all confirmation rules apply. Nudges never steal focus and expire after 30 s.
  3. Per-watch "Don't suggest actions" toggle; global off switch in Settings (`DESKAI_WATCH_NUDGES`).
- **Done when:** a real download-finished watch shows a nudge, the action runs, and tests cover rule mapping.

---

## Recommended Execution Order

One phase per session, in order: **25 → 26 → 27 → 28 → 29 → 30 → 31 → 32 → 33 → 34 → 35 → 36.**
Phases 28–36 are independent of each other, so the order after 27 can change if priorities do. Phases 28, 29 and 31 all edit `chat.ts`, so don't run them in parallel sessions. Phase 26 needs the user at the machine.
