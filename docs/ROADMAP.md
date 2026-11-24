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
| Phase 4 | App UX, Trust & Hardware Verification | `Partial` | 2026-11-24 |
| Phase 5 | Engineering Quality & Distribution | `Not Started` | 2026-11-23 |
| Phase 6 | True Streaming Voice & Low-Latency Pipeline | `Not Started` | 2026-11-24 |
| Phase 7 | Adaptive Recorded & AI-Authored Workflows | `Not Started` | 2026-11-24 |
| Phase 8 | Personal Memory & Aliases | `Not Started` | 2026-11-24 |
| Phase 9 | Dynamic Monitor Hot-Plug & Custom Hotkeys | `Not Started` | 2026-11-24 |
| Phase 10 | Timers, Reminders & Scheduled Workflows | `Not Started` | 2026-11-24 |
| Phase 11 | Live Window / Screen Watcher | `Not Started` | 2026-11-24 |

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
- **Visual language:** Follow `DESIGN.md` (Apple Dynamic Island / Apple Intelligence / macOS System Settings, Inter Variable, reduced-motion support).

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
  2. Make Spotlight (`Ctrl+Alt+Space`) and Panic shortcuts configurable in `.env` / Settings → General, re-registering `RegisterHotKey` live with conflict feedback.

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
