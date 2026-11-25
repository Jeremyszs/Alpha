# Deskai Session Handoff Log

> **Rule for every agent:** Before ending your session, append a new dated entry at the bottom of this file using the template below, and update the status table in `docs/ROADMAP.md`. Be brutally honest about anything missed, deferred, or broken so the next session doesn't lose context.

## Entry Template

```markdown
## YYYY-MM-DD — Phase X: <Short Title>

### Status
- `Done` | `Partial` | `Blocked`

### Done
- ...

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: PASS/FAIL (...)
- `cd app; npx tsc --noEmit`: PASS/FAIL
- Other checks / manual smoke tests: ...

### Missed / Deferred
- ...

### Mistakes / Unresolved Issues
- ...

### Next Recommended Step
- ...
```

---

## 2026-11-23 — Baseline Audit (Pre-Phase 0)

### Status
- `Partial` (Phase 1 + Security/Chrome pairing hardening are built in the working tree, uncommitted and pending live smoke tests.)

### Done
- Audited `git status` (22 modified files, 5 untracked paths on `main`), `README.md`, `PRODUCT.md`, `DESIGN.md`, `docs/NEXT-UPDATE.md`, and core agent/Tauri modules.
- Created `docs/ROADMAP.md` (Phases 0–5) and this `docs/HANDOFF.md` log.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (24 passed, 2 skipped due to Windows symlink privilege `WinError 1314`).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).

### Missed / Deferred
- Live end-to-end voice smoke test for Phase 1 ("Show me" `mark_screen` / `clear_marks`).
- Live Chrome extension pairing (`extension/pairing.html`) and click/type/close approval smoke check.
- Live hardware mic, barge-in, wake-word, and cloud STT/TTS fallback checks.
- Committing the 22 modified + 5 untracked files on `main`.

### Mistakes / Unresolved Issues
1. **`.env.example` is in `.gitignore`** (from commit `052b2ff`), even though `README.md` step 1 and `app/src-tauri/src/lib.rs` (`settings_load`/`settings_save`) rely on `.env.example` as the default config template. Must sanitize and re-track it in Phase 0.
2. **Doc mismatch on mark lifetime:** `DESIGN.md` says marks fade after **3 minutes**, while `agent/src/deskai/tools/marks.py` (`LIFE = 60.0`) and `docs/NEXT-UPDATE.md` say **60 seconds**.
3. **Unused frontend dependency:** `app/package.json` still lists `@fontsource-variable/atkinson-hyperlegible-next` after switching to Inter Variable.
4. **Test runner note:** `pytest` is not installed in the `uv` venv; use `uv run --project agent python -m unittest discover -s agent/tests -v`.

### Next Recommended Step
- Start **Phase 0** in `docs/ROADMAP.md` (fix `.env.example`, doc/dependency drift, run manual smoke tests with the user, and split/commit current changes cleanly).


---

## 2026-11-24 — Phase 0: Housekeeping, Zero-Touch Chrome Bridge, Live Smoke Tests & Clean Baseline

### Status
- `Done` (Phase 0 and Phase 1 are verified on live hardware and cleanly committed on `main`.)

### Done
- **0.1 Restored `.env.example`:** Audited `.env.example` (zero secrets/personal paths) and removed it from `.gitignore`.
- **0.2 Reconciled doc & dependency drift:**
  - Updated `DESIGN.md` mark lifetime from `3 minutes` to `60 seconds` and documented click/scroll/window-move/focus auto-dismiss to match `agent/src/deskai/tools/marks.py`.
  - Uninstalled unused `@fontsource-variable/atkinson-hyperlegible-next` from `app/package.json` / `app/package-lock.json`.
- **Upgraded Chrome Bridge to Zero-Touch Auto-Paired Native Messaging (per user request for no manual pairing/connection):**
  - Added deterministic public RSA `"key"` in `extension/manifest.json` (fixed ID `kmnondacoaocpjcbppnbahjhkamdmida`, matched in `agent/src/deskai/config.py` `DEFAULT_BRIDGE_EXTENSION_ID`).
  - Added stdlib-only Chrome Native Messaging host `agent/src/deskai/native_host.py` and automatic per-user HKCU registration + HMAC secret generation (`ensure_bridge_pairing`) in `agent/src/deskai/tools/browser.py`.
  - Updated `extension/background.js` to fetch `{extensionId, secret, port}` via `chrome.runtime.sendNativeMessage("com.deskai.bridge", ...)` and authenticate with the existing mutual HMAC-SHA256 challenge-response + `Origin` pinning.
  - Restored `"host_permissions": ["http://*/*", "https://*/*"]` (still excluding `chrome://`, `file://`, and extension pages) while keeping inspected-DOM verification and user confirmation on `browser_click`, `browser_type`, and tab close.
  - Removed manual pairing UI (`extension/pairing.html`, `extension/pairing.js`, Extension ID/Connect UI in `app/src/settings.ts`, `browser_connect` and `getrandom` in `app/src-tauri/`), and updated `README.md` and `agent/adapters/chrome.md`.
  - Added 2 unit tests in `agent/tests/test_browser_security.py` (`test_manifest_key_matches_default_extension_id`, `test_auto_pairing_and_native_host_protocol`).
- **0.3 Live Smoke Tests:** User confirmed both Phase 1 ("Show me" blue/orange screen marks + auto-dismiss + `Esc Esc` panic clear) and zero-touch Chrome Native Messaging auto-connect + approval flow work on live hardware.
- **0.4 Split & Committed Work:** Created two clean commits on `main` separating security/bridge hardening from Phase 1 ("Show me") + docs.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (26 passed, 2 skipped due to Windows symlink privilege `WinError 1314`).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cargo check --manifest-path app/src-tauri/Cargo.toml`: **PASS** (`dev` profile).
- `node --check extension/background.js`: **PASS**.
- Live Native Messaging `.cmd` launcher + HKCU registry test: **PASS** (`kmnondacoaocpjcbppnbahjhkamdmida`, port `8766`, empty stderr).
- Live manual smoke tests (Phase 1 "Show me" + Chrome bridge): **PASS** (confirmed by user).

### Missed / Deferred
- Live hardware mic, barge-in, wake-word, and cloud STT/TTS fallback checks remain scheduled for **Phase 4.3**.
- Commits were created locally on `main` (not pushed to `origin/main` unless requested).

### Mistakes / Unresolved Issues
- During live testing of the new Native Messaging bridge, a stale `DESKAI_BRIDGE_EXTENSION_ID` entry in the local untracked `.env` overrode `DEFAULT_BRIDGE_EXTENSION_ID`; cleared it from local `.env`. Anyone upgrading from an older `.env` with `DESKAI_BRIDGE_EXTENSION_ID` set should remove that line to use the fixed extension ID.
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Begin **Phase 2 (Accuracy, Latency & Cost)** in `docs/ROADMAP.md`, starting with **2.1 Cache-Friendly Prompt Ordering** and **2.2 Filter Background / Shell Noise Windows**.


---

## 2026-11-24 — Phase 2: Accuracy, Latency & Cost

### Status
- `Done` (All 5 Phase 2 deliverables implemented with unit tests; full test suite and TypeScript typecheck pass.)

### Done
- **2.1 Cache-Friendly Prompt Ordering (`agent/src/deskai/prompt.py`, `agent/src/deskai/tools/skills.py`, `agent/tests/test_prompt.py`):**
  - Reordered `prompt.build(command, foreground)` strictly from static to dynamic: `BASE` + vision-off note → `Environment` (`Home folder` & `Approved folders`) → `App guides` (`adapter_index()`) → `Saved skills` (`skill_index()`) → `Guides for the apps in play` (`adapters_for(...)`) → `Context` (`Now`, `Foreground window`, `Open windows`).
  - Sorted `ADAPTERS_DIR.glob("*.md")` in `skills.adapters_for()` for deterministic ordering.
  - Updated `BASE` instructions to document Set-of-Mark numbered screenshots and post-action verification.
  - Added 2 unit tests in `agent/tests/test_prompt.py` asserting byte-identical static prefixes across different timestamps/foregrounds and verifying strict ordering.
- **2.2 Background / Cloaked Window Filtering (`agent/src/deskai/tools/desktop.py`, `agent/tests/test_desktop_windows.py`):**
  - Added `_is_cloaked(hwnd)` querying `DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED=14, ...)` via `ctypes.windll.dwmapi` with graceful error fallback.
  - Added `IGNORED_PROCESSES` filtering (`TextInputHost.exe`, `Nahimic3.exe`, `NVIDIA Overlay.exe`, `SearchHost.exe`, `ShellExperienceHost.exe`, `StartMenuExperienceHost.exe`) in `_windows()`.
  - Added 2 unit tests in `agent/tests/test_desktop_windows.py`.
- **2.3 Dynamic Tool Subsetting (`agent/src/deskai/tools/base.py`, `agent/src/deskai/tools/__init__.py`, `agent/src/deskai/tools/{browser,controls,marks,mcpbridge,skills,system,uia,vision}.py`, `agent/src/deskai/agent.py`, `agent/tests/test_tool_routing.py`):**
  - Added `group: str = "core"` to `Tool` and `@tool(...)` and tagged all 50 built-in tools plus dynamic MCP tools across `core`, `system_controls`, `files`, `browser`, `uia`, `vision`, `marks`, `learning`, and `mcp`.
  - Implemented deterministic `select_tools(command, foreground, history, has_vision, step, force_all=False)` with `core`-first `(group, name)` ordering, foreground/intent/last-3-turns routing, vision gating, and automatic widening on `step >= 2` or when the model calls an unloaded tool.
  - Wired `Agent._think_and_act` and `Agent._schemas` to use `select_tools`.
  - Added 6 unit tests in `agent/tests/test_tool_routing.py` verifying group tagging, >=40% schema reduction on common commands, deterministic ordering, vision gating, and widening fallback.
- **2.4 Set-of-Mark Numbered Screenshots (`agent/src/deskai/tools/uia.py`, `agent/src/deskai/tools/vision.py`, `agent/src/deskai/tools/marks.py`, `agent/tests/test_set_of_mark.py`):**
  - Added `uia.foreground_controls()` (running `_collect_foreground_controls()` on `COM_POOL`) returning up to 60 visible, non-overlapping interactive controls with physical rects while populating `uia._cache`.
  - Added `vision.screen_to_image()` and `vision.annotate_image()` drawing crisp numbered boxes `[1]`, `[2]`, ... onto resized PNGs via `PIL.ImageDraw`, and updated `screenshot(annotate: bool = True)` to return the annotated image and compact legend (`untrusted=True`).
  - Updated `marks.py` `MARK` schema description so `id` references both `ui_inspect` and annotated screenshots.
  - Added 3 unit tests in `agent/tests/test_set_of_mark.py` covering DPI/downscale coordinate mapping, box drawing, overlap deduplication, and `screenshot()` legend output.
- **2.5 Post-Action Verification (`agent/src/deskai/tools/desktop.py`, `agent/src/deskai/tools/uia.py`, `agent/src/deskai/prompt.py`, `agent/tests/test_post_action.py`):**
  - Enriched `focus_window`, `window_action`, `press_keys`, `type_text`, and `ui_act` with ~100ms settle + post-action state (`foreground_info()`, focus confirmation, minimize/maximize/close state, `el.get_value()` on `set_text`, `el.get_toggle_state()` on `toggle`), returning `Result(..., untrusted=True)`.
  - Added 3 unit tests in `agent/tests/test_post_action.py` including graceful fallback when controls do not support `get_value()` or `get_toggle_state()`.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (42 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).

### Missed / Deferred
- Live voice/UI smoke test of Set-of-Mark screenshots and dynamic tool routing against a live LLM endpoint (not yet run on live hardware).
- Changes are left uncommitted in the working tree for review/commit.

### Mistakes / Unresolved Issues
- Initial run of `test_prompt.py` and `test_saved_instructions.py` hit `KeyError: '"id"'` because `{"id": ...}` inside `prompt.BASE` needed doubled braces `{{"id": ...}}` for `.format(...)`; fixed and verified.
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Commit Phase 2 changes (or run a quick live smoke test of annotated `screenshot` + tool routing first), then proceed to **Phase 3 (Everyday Capability & Multi-Monitor)** in `docs/ROADMAP.md`.


---

## 2026-11-24 — Phase 3: Everyday Capability & Multi-Monitor

### Status
- `Done` (All Phase 3 deliverables implemented with unit tests; Python, TypeScript, and Cargo checks all pass.)

### Done
- **3.1 Everyday Utility Tools (`agent/src/deskai/safety.py`, `agent/src/deskai/tools/system.py`, `agent/src/deskai/tools/desktop.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/prompt.py`):**
  - **Clipboard (`clipboard_read`, `clipboard_write`):** Replaced `get_clipboard`/`set_clipboard` with `clipboard_read` (returns `Result(text[:4000], untrusted=True)`) and `clipboard_write` (saves previous clipboard text to `safety.UNDO` when readable).
  - **Allowlist-Safe File Search (`find_files`):** Upgraded `find_files(query, folder="", modified_within_days=None, limit=20)` with substring & glob matching, strict `safety.ensure_allowed(...)` enforcement, symlink/private-path skipping via shared `safety.is_private_part()`, `mtime` descending sort, `limit` clamping (max 50), and `Result(..., untrusted=True)`.
  - **Window Snap & Arrange (`snap_window`):** Added Win32 monitor helpers (`monitor_info_for_window`, `list_monitors`, `compute_snap_rect`) using `MonitorFromWindow`, `GetMonitorInfoW` (`rcWork`), `EnumDisplayMonitors`, and `SetWindowPos` supporting `left`, `right`, `top_left`, `top_right`, `bottom_left`, `bottom_right`, `center`, `maximize`, and `next_monitor`.
  - Added Dynamic Island status `LABELS` in `agent.py` for `clipboard_read`, `clipboard_write`, `find_files`, and `snap_window`, and updated `prompt.py`.
- **3.2 Multi-Monitor Support (`agent/src/deskai/tools/vision.py`, `agent/src/deskai/tools/marks.py`, `app/src-tauri/src/win.rs`, `app/src-tauri/src/lib.rs`, `app/src/main.ts`, `app/src/styles.css`):**
  - Updated `vision.capture(monitor="active")` and `screenshot(annotate=True, monitor="active")` to default to the foreground window's monitor (`MonitorFromWindow`), with `"primary"`, `"all"`, and 1-based index options; `_last["left"]`/`_last["top"]` preserve negative offsets for left/above-primary screens.
  - Updated `marks.py` to validate mark bounds against virtual desktop metrics (`GetSystemMetrics(76..79)`) instead of primary-only dimensions.
  - Added per-monitor DPI-exact click-through, non-activating (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST`, `focused(false)`) secondary overlay windows in Tauri (`win::list_monitors`, `win::make_overlay_bounds`, `overlay_bounds` command) so Dynamic Island stays on the primary monitor while `marks` and `ghost` render with exact DPI on whichever monitor they target.
- **3.3 Guided-Task Auto-Advance & Island Step Progress (`agent/src/deskai/tools/marks.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/index.html`, `app/src/main.ts`, `app/src/styles.css`):**
  - Added `auto_next: bool = False` to `mark_screen` and wired `_Watcher` click detection to trigger `on_auto_next` after `AUTO_NEXT_SETTLE = 0.6s` (cancelled cleanly by `clear_marks()` / `panic()`), launching a silent-ack continuation turn in `Agent._on_mark_auto_next`.
  - Added `bus.progress(step, total, label="")` emitting `{"type": "progress", "step": int, "total": int, "label": str}`, emitted from multi-step `_think_and_act` and `_run_skill` (and cleared on `finally`/`panic`).
  - Added subtle `Step X of Y` progress badge inside the `working` Dynamic Island state in `app/index.html`, `app/src/main.ts`, and `app/src/styles.css` (cleared on `idle` or `total <= 0`).
- **Tests (`agent/tests/test_utilities.py`):** Added 9 unit tests covering clipboard truncation/untrusted/undo, `find_files` allowlist/private-path/glob/mtime/limit enforcement, `compute_snap_rect` math (including negative-left monitors), multi-monitor `vision._select_monitor` + negative coordinate mapping + `marks` virtual desktop bounds, `_Watcher` auto-advance settle timer, `bus.progress`, and `Agent._on_mark_auto_next`.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (51 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cargo check --manifest-path app/src-tauri/Cargo.toml`: **PASS** (`dev` profile, 0 warnings).

### Missed / Deferred
- Dynamic hot-plug monitor re-enumeration (plugging/unplugging a secondary monitor while Deskai is already running) is not yet handled; secondary overlays are currently created at app startup.
- Live multi-monitor hardware verification (secondary overlay DPI alignment, `snap_window(..., "next_monitor")`, and live auto-advance guided walkthrough) has not yet been run on physical multi-monitor hardware.
- Phase 2 and Phase 3 changes remain uncommitted in the working tree.

### Mistakes / Unresolved Issues
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).
- Note for `onGhost`: uses explicit `x === -1 && y === -1` sentinel to hide so real negative coordinates on monitors positioned left-and-above primary are not mistakenly hidden.

### Next Recommended Step
- Review and commit Phase 2 + Phase 3 changes (and optionally live-test multi-monitor overlays & auto-advance), then proceed to **Phase 4 (App UX, Trust & Hardware Verification)** in `docs/ROADMAP.md`.


---

## 2026-11-24 — Phase 4: App UX, Trust & Hardware Verification

### Status
- `Partial` (4.1 Spotlight quick text-command input and 4.2 Activity History + one-click Undo are implemented and verified by automated checks; 4.3 Live Hardware & Cloud Voice Verification is pending manual execution on physical hardware by the user.)

### Done
- **4.1 Quick Text-Command Input (`app/command.html`, `app/src/command.css`, `app/src/command.ts`, `app/vite.config.ts`, `app/src-tauri/capabilities/default.json`, `app/src-tauri/Cargo.toml`, `app/src-tauri/src/win.rs`, `app/src-tauri/src/lib.rs`, `DESIGN.md`):**
  - Added a `"Type a command… (Ctrl+Alt+Space)"` tray menu item and a global Windows `RegisterHotKey` (`Ctrl+Alt+Space`, `MOD_CONTROL | MOD_ALT | MOD_NOREPEAT`, `VK_SPACE`) listener in `win::watch_command_hotkey`.
  - Created a compact `520×64` borderless transparent Spotlight-style dark glass command window (`command.html`) positioned centered near the top-third of the primary monitor, with Inter Variable typography, Siri orb indicator, and reduced-motion support.
  - On `Enter`, sends `{"type": "command", "text": value}` over the authenticated `ws_url` WebSocket and hides immediately via `hide_command` so focus returns to the user's active app before the agent acts. Hides automatically on `Esc` or window blur (`WindowEvent::Focused(false)`).
  - Registered `command.html` in `app/vite.config.ts` and `"command"` in `app/src-tauri/capabilities/default.json`.
- **4.2 Activity History & One-Click Undo (`agent/src/deskai/safety.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`, `app/src/settings.css`, `DESIGN.md`):**
  - Added unique `id` to `UndoEntry` in `safety.py`, thread-safe `_UNDO_LOCK`, `has_undo(id)`, and `undo_by_id(id)` alongside `pop_undo()`.
  - Added atomic JSONL persistence (`~/.deskai/history.jsonl`, trimmed to last 50 completed commands) via `record_history`, `load_history` (newest-first, annotated with live `can_undo`), and `mark_history_undone`.
  - Wired `Agent._command` and `Agent._think_and_act` to record completed commands, tool action traces, summaries, and associated `undo_id`/`undo_label`, pushing live `"history"` updates over `bus.py`.
  - Wired `get_history` / `history` and `undo` / `undo_result` over `bus.py` in `Agent.on_ui` (and synced voice `"undo"` with `mark_history_undone`).
  - Added the **Activity** sidebar pane (indigo squircle icon) in Settings matching `DESIGN.md` macOS System Settings style, showing timestamped commands, summaries, expandable `<details>` tool steps, live refresh, and one-click **Undo** with inline status feedback.
- **Tests (`agent/tests/test_activity_undo.py`):**
  - Added 4 unit tests covering `UndoEntry` unique IDs, `undo_by_id` success/re-undo/error handling, `history.jsonl` 50-entry trimming and `mark_history_undone`, and `Agent.on_ui` `get_history`/`undo` WebSocket message flows.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (55 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (`dist/command.html`, `dist/settings.html`, `dist/index.html` built cleanly in 206ms).
- `cargo check --manifest-path app/src-tauri/Cargo.toml`: **PASS** (`dev` profile, 0 warnings).

### Missed / Deferred
- **4.3 Live Hardware & Cloud Voice Verification:** Requires physical mic/speakers, GPU, and live cloud STT/TTS credentials; guided verification checklist provided to the user.
- Spotlight command bar shortcut is currently fixed to `Ctrl+Alt+Space` (not yet user-configurable in Settings).
- Phases 2, 3, and 4 changes remain uncommitted in the working tree.

### Mistakes / Unresolved Issues
- Initial Python test run hit `ImportError: cannot import name 'DATA_DIR' from '_deskai_local_security.config'` because `test_local_security.py` stubs `deskai.config` with only `settings`; fixed in `safety.py` via `getattr(_config, "DATA_DIR", Path.home() / ".deskai")` and verified all 55 tests pass.
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Complete the **4.3 Live Hardware & Cloud Voice Verification** checklist (and quick live smoke test of Spotlight `Ctrl+Alt+Space` + Settings → Activity → Undo), mark Phase 4 `Done` in `docs/ROADMAP.md`, commit Phases 2–4 cleanly, then proceed to **Phase 5 (Engineering Quality & Distribution)**.


---

## 2026-11-24 — Phase 4.3: Live Hardware & Voice Verification + Spotlight Hotkey Fix

### Status
- `Done` (Phase 4 is now fully verified on live Windows hardware and marked `Done` in `docs/ROADMAP.md`.)

### Done
- **Spotlight Hotkey & Foreground Focus Fix (`app/src-tauri/src/win.rs`, `app/src-tauri/src/lib.rs`, `app/src/command.ts`, `DESIGN.md`, `docs/ROADMAP.md`):**
  - Diagnosed why the `Ctrl+Alt+Space` global hotkey did not open the Spotlight command bar while the tray menu item worked (global hotkey conflict + Windows foreground activation lock + immediate `Focused(false)` / `blur` self-hide race on initial show).
  - Changed the global hotkey from `Ctrl+Alt+Space` to **`Ctrl+Shift+Space`** (`MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, VK_SPACE`) in `win::watch_command_hotkey`, updated the tray menu label (`"Type a command… (Ctrl+Shift+Space)"`), and updated `DESIGN.md` and `docs/ROADMAP.md`.
  - Added `win::focus_command_window(raw)` (`AttachThreadInput` + `ShowWindow(SW_SHOW)` + `BringWindowToTop` + `SetForegroundWindow`) so Windows reliably transfers foreground focus to the Spotlight bar when invoked from another app via global hotkey.
  - Added a 250ms open grace window (`CommandOpenedAt` in `lib.rs` and `openedAt` in `command.ts`) so transient `Focused(false)` / `blur` events during focus handoff do not immediately hide the bar.
- **4.3 Live Hardware & Voice Verification (confirmed passing by user on Windows):**
  - Spotlight quick command bar (`Ctrl+Shift+Space` + tray item + `Esc`/blur dismiss + `Enter` submit & hide).
  - Settings → Activity History & one-click Undo.
  - Local Whisper GPU STT + mic health (`deskai-mics`).
  - Barge-in interrupting both spoken answers and confirmation prompts.
  - Wake-word hands-free trigger + 3s silence follow-up window.
- **Docs Updated:** Marked **Phase 4** as `Done` in `docs/ROADMAP.md` and logged this handoff entry in `docs/HANDOFF.md`.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (62 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 64 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cargo check --manifest-path app/src-tauri/Cargo.toml`: **PASS** (`dev` profile, 0 warnings).
- Live Windows hardware verification checklist (Spotlight, Activity/Undo, GPU Whisper STT + mic health, Barge-in, Wake-word + 3s silence follow-up): **PASS** (confirmed by user).

### Missed / Deferred
- Cloud STT/TTS endpoints (`DESKAI_STT_BASE_URL` / `DESKAI_TTS_BASE_URL`) were not configured in `.env` during this session; local voice path was verified live.
- User-configurable Spotlight/Panic shortcuts remain scheduled for **Phase 9**.

### Mistakes / Unresolved Issues
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).
- `Ctrl+Shift+Space` can overlap with VS Code's parameter hints shortcut when VS Code is focused (user-selected trade-off; will be customizable in Phase 9).

### Next Recommended Step
- Proceed to **Phase 5 (Engineering Quality & Distribution)** in `docs/ROADMAP.md`: add `.github/workflows/ci.yml` (5.1) and Windows packaging / first-run onboarding (5.2).


---

## 2026-11-24 — Phase 6: True Streaming Voice & Low-Latency Pipeline

### Status
- `Done` (All Phase 6 streaming TTS, sentence splitting, live caption streaming, and unit test deliverables implemented and verified.)

### Done
- **Chunked Cloud TTS Streaming (`agent/src/deskai/audio/tts.py`):**
  - Added `_Cloud.stream(text, cancelled)` iterating `resp.iter_bytes(4096)` directly, handling incremental `RIFF` WAV header parsing (including split headers and sample rate updates), odd-byte PCM chunk boundaries, early MP3 detection, and mid-stream `cancelled` checks while keeping `_Cloud.synth()` for cache prewarming.
  - Added `_AudioStream` chunk pipe and upgraded `Speaker._produce` / `Speaker._play_stream` to stream PCM chunks directly into `sounddevice.OutputStream` in `BLOCK_SECONDS` slices as they arrive, preserving look-ahead queueing, `recent_level()` barge-in tracking, instant per-generation `stop()` cancellation (waking blocked streams immediately), and seamless local (`_Piper` / `_Sapi`) fallback if cloud fails before first audio.
- **Abbreviation-Safe Sentence & First-Clause Splitting (`agent/src/deskai/agent.py`):**
  - Upgraded `Sentences` to avoid false splits on abbreviations (`Dr.`, `Mr.`, `Mrs.`, `e.g.`, `i.e.`, `etc.`, `vs.`, `U.S.`, `Ph.D.`, etc.), decimals (`3.5`), version numbers (`v2.0`, `v1.2.3`), file paths (`C:\...`, `C:\Users\report.pdf`), and numbered list markers (`1.`).
  - Added fast first-clause flushing on `,` / `:` / `;` once the first buffer reaches `first_clause_chars=80` (with `min_clause_chars=20`), reducing time-to-first-audio on long replies without over-chopping subsequent sentences.
- **Incremental Live Streaming Captions (`agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`, `app/src/main.ts`, `app/src/styles.css`):**
  - Added `bus.caption(text, streaming=False, final=False)` emitting `{"type": "caption", "text": str, "streaming": bool, "final": bool}`.
  - Wired `Agent._think_and_act` to emit coalesced (~50ms) single-window (`_caption_window`) streaming captions as `brain.think(on_text=...)` streams tokens, emitting a final caption on completion and avoiding backward overwrites from `Speaker.on_start` while streaming; cleared live captions on `panic()`.
  - Updated Dynamic Island (`app/src/main.ts`, `app/src/styles.css`) to coalesce caption DOM updates via `requestAnimationFrame`, hold a stable `min(520px, calc(100vw - 48px))` container with `pointer-events: none` and `contain: layout style` while streaming to prevent focus steal and horizontal/vertical layout jitter, and clear cleanly on `Stopped` or socket close.
- **Unit Tests (`agent/tests/test_streaming_voice.py`):**
  - Added 12 unit tests covering incremental Cloud PCM streaming + odd-byte boundaries, split WAV header parsing, MP3 rejection, first-chunk playback before HTTP response completion, mid-stream `stop()` cancellation, local fallback on cloud error, abbreviation/decimal/version/path/list-safe sentence splitting, first-clause flushing on `,` / `:` / `;`, `_caption_window`, and incremental + final caption emission from `_think_and_act`.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (74 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 76 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly).

### Missed / Deferred
- Live hardware verification against a real Cloud TTS endpoint (`DESKAI_TTS_BASE_URL`) was not run in this session (verified via deterministic streaming unit tests).

### Mistakes / Unresolved Issues
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 5 (Engineering Quality & Distribution)** or **Phase 7 (Adaptive Recorded & AI-Authored Workflows)** in `docs/ROADMAP.md`.

---

## 2026-11-24 — Phase 7: Adaptive Recorded & AI-Authored Workflows

### Status
- `Done` (Demonstration recorder with password redaction, LLM distillation, full voice/text CRUD tools, adaptive playbook execution, Dynamic Island red recording indicator, Settings → Workflows pane + scoped "Edit with Deskai" chat, and unit tests all implemented and verified.)

### Done
- **Demonstration Recorder, Storage & LLM Distillation (`agent/src/deskai/config.py`, `agent/src/deskai/workflows.py`):**
  - Added atomic JSON persistence under `~/.deskai/workflows/<slug>.json` (`name`, `slug`, `description`, `preconditions`, `params`, `steps` with `goal`, `preferred_rung` in `tool|shortcut|browser|uia|click`, `fallback_hint`, timestamps) with full CRUD (`list_workflows`, `get_workflow`, `save_workflow` including rename via `old_slug`, `delete_workflow`, `workflow_index`, `format_workflow_playbook`).
  - Built `WorkflowRecorder` capturing physical click coordinates + UIA control metadata (`name`, `role`, `automation_id`, `is_password`) on `COM_POOL`, hotkeys, typed text bursts with strict password/secret field redaction (`[REDACTED]` via UIA `is_password` and sensitive control/window regexes + `sanitize_trace` defense-in-depth), foreground window transitions, and active Chrome URL via `browser_bridge` when connected.
  - Added `distill_trace` calling `brain.think` to upgrade raw traces into flexible semantic workflow drafts (with deterministic `_fallback_distill` if the LLM is unreachable), emitting `workflow_draft` so the user names the workflow before saving.
- **Full Agent CRUD & Adaptive Execution (`agent/src/deskai/tools/workflows.py`, `agent/src/deskai/tools/__init__.py`, `agent/src/deskai/tools/base.py`, `agent/src/deskai/prompt.py`):**
  - Registered `list_workflows`, `get_workflow`, `start_workflow_recording`, `stop_workflow_recording`, `save_workflow`, `delete_workflow` (enforcing Python `risk="Delete workflow {name}?"` confirmation), and `run_workflow` in the `learning` tool group and expanded `_LEARNING_RE` routing.
  - Wrapped workflow reads, distilled drafts, and `run_workflow` adaptive playbooks with `Result(..., untrusted=True)` and injected `Saved workflows (run_workflow):` into the cache-friendly static prefix of `prompt.py` via `escape_untrusted(workflow_index())`.
- **Bus, Dynamic Island Recording Indicator & Scoped Workflow Assistant (`agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`, `app/src/main.ts`, `app/src/styles.css`, `app/src/settings.ts`, `app/src/settings.css`):**
  - Added `bus.recording(active, events, status)` and wired Settings WebSocket handlers (`get_workflows`, `workflow_record_start`, `workflow_record_stop`, `workflow_save`, `workflow_delete`, `workflow_run`, `workflow_chat`) plus `panic()` stopping any active recording.
  - Added non-activating red pulsing recording indicator (`data-state="recording"`) to the Dynamic Island (`app/src/main.ts`, `app/src/styles.css`) respecting `prefers-reduced-motion`.
  - Added macOS System Settings-style **Workflows** sidebar pane (`#30b0c7` squircle icon) with Record/Stop, manual & recorded-draft editor, workflow cards (preconditions, params, color-coded rung badges, fallback hints, Run/Edit/Delete), and the toggleable **"Edit with Deskai"** text chat scoped strictly to `WORKFLOW_CHAT_TOOLS = {"list_workflows", "get_workflow", "save_workflow", "delete_workflow"}` (rejecting all desktop/execution tools) with live list refresh.
- **Tests (`agent/tests/test_workflows.py`):**
  - Added 7 unit tests covering CRUD/persistence/rename, `<untrusted>` wrapping & prompt escaping, `delete_workflow` confirmation gate & `learning` routing, trace capture + UIA + Chrome URL + password redaction, LLM distillation + secret redaction, scoped Workflow Assistant tool restriction, and Settings bus message flows.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (81 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 83 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 209ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live Windows desktop end-to-end smoke test of `pynput` demonstration recording + Settings "Edit with Deskai" against a live LLM endpoint (covered deterministically by unit tests).

### Mistakes / Unresolved Issues
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 8 (Personal Memory & Aliases)** or **Phase 5 (Engineering Quality & Distribution)** in `docs/ROADMAP.md`.

---

## 2026-11-24 — Phase 8: Personal Memory & Aliases

### Status
- `Done` (Atomic JSON memory persistence, `remember_fact` / `forget_fact` / `list_memories` tools in `learning` group, cache-friendly `Personal memory` static-prefix prompt injection with `escape_untrusted`, Settings → Memory pane over `bus.py`, and unit tests all implemented and verified.)

### Done
- **Atomic Persistence (`agent/src/deskai/config.py`, `agent/src/deskai/memory.py`):**
  - Added `MEMORY_FILE = DATA_DIR / "memory.json"` in `config.py` and created `memory.py` with thread-safe atomic `.tmp` + `os.replace` JSON persistence storing `{id, key, value, category, updated_at}`.
  - Enforced `MAX_MEMORIES = 100` (evicting oldest `updated_at` entries when exceeded), case-insensitive key upsert on save, explicit-id edit with duplicate-key conflict detection, deletion by `id` or case-insensitive `key`, deterministic `(category, key, id)` sorting, and compact `memory_block()` formatting.
- **Agent Tools & Routing (`agent/src/deskai/tools/memory.py`, `agent/src/deskai/tools/__init__.py`, `agent/src/deskai/tools/base.py`, `agent/src/deskai/agent.py`):**
  - Registered `remember_fact`, `forget_fact`, and `list_memories` in the `learning` tool group (`list_memories` returns `Result(..., untrusted=True)`), broadcasting live `"memory"` updates over `bus.py` on mutations.
  - Expanded `_LEARNING_RE` routing keywords (`forget`, `memory`, `memories`, `alias`, `aliases`, `fact`, `facts`) and added Dynamic Island `LABELS` in `agent.py`.
- **Cache-Friendly Prompt Injection (`agent/src/deskai/prompt.py`):**
  - Injected compact `Personal memory:` block right after `Environment` inside the static prefix, wrapped with `escape_untrusted(memory_block())` inside `<untrusted>...</untrusted>` so prompt caching stays byte-identical across turns when memory hasn't changed.
  - Added concise `Personal memory` usage guidance to `BASE`.
- **Bus CRUD & Settings → Memory Pane (`agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`, `app/src/settings.ts`, `app/src/settings.css`):**
  - Wired `get_memory`, `save_memory`, and `delete_memory` UI→agent messages and `memory` / `memory_result` agent→UI responses.
  - Added macOS System Settings-style **Memory** sidebar pane (`#34c759` squircle icon) with live search filter, category badges (`general`, `alias`, `preference`, `path`, `contact`, `app`), Add/Edit inline editor, and Delete confirmation.
- **Tests (`agent/tests/test_memory.py`):**
  - Added 4 unit tests covering atomic CRUD/upsert/conflict/100-entry cap, `learning` group routing + `untrusted=True` reads, prompt static-prefix byte-identical cache stability + `</untrusted>` escaping, and `Agent.on_ui` bus CRUD flows.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (86 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 88 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 213ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live voice end-to-end smoke test of `"remember that..."` / `"forget..."` against a live LLM endpoint (covered deterministically by unit tests).

### Mistakes / Unresolved Issues
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 9 (Dynamic Monitor Hot-Plug & Custom Hotkeys)** or **Phase 5 (Engineering Quality & Distribution)** in `docs/ROADMAP.md`.

---

## 2026-11-25 — Phase 9: Dynamic Monitor Hot-Plug & Custom Hotkeys

### Status
- `Done` (Event-driven Win32 `WM_DISPLAYCHANGE` monitor hot-plug reconciliation, configurable Spotlight & Panic hotkeys with live `RegisterHotKey` re-registration and conflict rollback, Settings → General Shortcuts UI with interactive key recorder, and Rust + Python unit tests all implemented and verified.)

### Done
- **Dynamic Monitor Hot-Plug (`app/src-tauri/src/win.rs`, `app/src-tauri/src/lib.rs`, `app/src-tauri/Cargo.toml`):**
  - Replaced the 1-second monitor polling thread with a hidden top-level Win32 listener window (`DeskaiSystemListener`, `WS_POPUP`, `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` — not `HWND_MESSAGE` so Windows delivers broadcast messages) handling `WM_DISPLAYCHANGE`, `WM_DPICHANGED`, `WM_SETTINGCHANGE` (`SPI_SETWORKAREA`), and `WM_DEVICECHANGE` (`DBT_DEVNODES_CHANGED`) with a 180ms `SetTimer` debounce and a 3s drift fallback timer.
  - Added deterministic `win::plan_overlay_reconciliation` to compute primary refits, secondary overlay creations/updates (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST`, `focused(false)`, click-through), and stale `overlay-*` closures when monitors are plugged in, unplugged, repositioned, or change DPI without restarting Deskai.
- **Customizable Spotlight & Panic Hotkeys with Live Re-Registration (`app/src-tauri/src/hotkeys.rs`, `app/src-tauri/src/win.rs`, `app/src-tauri/src/lib.rs`, `agent/src/deskai/config.py`, `agent/src/deskai/hotkeys.py`, `.env.example`):**
  - Added `DESKAI_COMMAND_HOTKEY` (default `Ctrl+Alt+Space`) and `DESKAI_PANIC_HOTKEY` (default `""`, meaning double-Esc `Esc Esc` only; optional single-chord global stop) to `.env.example`, `config.py`, and Tauri `settings_load`/`settings_save`.
  - Built cross-platform hotkey parser/validator (`hotkeys::parse_hotkey` / `parse_hotkey_pair` in Rust, mirrored by `normalize_hotkey` in Python `hotkeys.py`) canonicalizing chords, blocking unmodified typing keys and duplicate Spotlight/Panic chords, and allowing `Esc Esc` / `Off` / empty for Panic.
  - Added `SystemListenerHandle::apply_hotkeys` via `WM_APP_APPLY_HOTKEYS` to unregister old bindings and register new `RegisterHotKey` chords live on the Win32 listener thread, rolling back to the previous working bindings and returning a clear error message on conflict (`ERROR_HOTKEY_ALREADY_REGISTERED` → `"already in use by another application"`).
  - Exposed `hotkeys_status` Tauri command and live-updated tray menu item labels (`Type a command… (...)` and `Stop (...)`) via `TrayItems` state.
- **Settings → General Shortcuts UI (`app/src/settings.ts`, `app/src/settings.css`):**
  - Added a **Shortcuts** group in Settings → General with Spotlight and Panic inputs, interactive **Record** key-capture buttons, live `Active` / `Conflict` / `Off` / `Esc Esc` status badges, inline conflict/success feedback banner, and **Apply Shortcuts** live persistence via `settings_save` without restarting the assistant (the bottom savebar also skips `agent_restart` when only shortcut keys changed).
- **Tests (`app/src-tauri/src/hotkeys.rs`, `app/src-tauri/src/win.rs`, `agent/tests/test_hotkeys.py`):**
  - Added 7 Rust unit tests covering hotkey parsing/canonicalization/validation/duplicate rejection and monitor hot-plug reconciliation (plug-in, unplug, reposition, DPI change).
  - Added 3 Python unit tests in `agent/tests/test_hotkeys.py` covering `Settings` hotkey defaults/overrides/explicit-empty disable and `normalize_hotkey` validation.

### Verification Run
- `cargo check --manifest-path app/src-tauri/Cargo.toml`: **PASS** (`dev` profile, 0 warnings).
- `cargo test --manifest-path app/src-tauri/Cargo.toml --lib`: **PASS** (7 passed, 0 failed).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 271ms).
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (89 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 91 total, 0 failures, 0 errors).

### Missed / Deferred
- Live physical multi-monitor hot-plug and live OS hotkey conflict smoke test on physical hardware (deterministic logic covered by Rust & Python unit tests).

### Mistakes / Unresolved Issues
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).
- Note: Default `DESKAI_COMMAND_HOTKEY` is set to `Ctrl+Alt+Space` per Phase 9 spec; users who have another app bound to `Ctrl+Alt+Space` will see a clear conflict badge/message in Settings → General and can switch to `Ctrl+Shift+Space` (or any chord) live without restarting.

### Next Recommended Step
- Proceed to **Phase 10 (Timers, Reminders & Scheduled Workflows)** or **Phase 5 (Engineering Quality & Distribution)** in `docs/ROADMAP.md`.

---

## 2026-11-25 — Phase 10: Timers, Reminders & Scheduled Workflows

### Status
- `Done` (Atomic JSON schedule persistence, natural duration/clock/5-field cron engine, `set_timer` / `schedule_task` / `list_schedules` / `cancel_schedule` tools with routing keywords, background asyncio scheduler loop with spoken + non-focus-stealing Dynamic Island notifications and queued workflow execution, Settings → Schedules pane over `bus.py`, and unit tests all implemented and verified.)

### Done
- **Scheduler Core & Atomic Persistence (`agent/src/deskai/config.py`, `agent/src/deskai/scheduler.py`):**
  - Added `SCHEDULES_FILE = DATA_DIR / "schedules.json"` in `config.py` and created `scheduler.py` with thread-safe atomic `.tmp` + `os.replace` persistence capped at `MAX_SCHEDULES = 100`.
  - Built stdlib-only one-shot parser (`parse_one_shot`, `parse_duration_seconds`) supporting relative durations (`in 20 minutes`, `1h 30m`, `half an hour`), clock times (`at 5pm`, `tomorrow at 9am`, automatic next-day rollover when bare time has passed), and ISO-8601 timestamps.
  - Built stdlib-only 5-field POSIX cron & natural recurrence engine (`parse_cron`, `next_cron_run`, `parse_recurrence`, `describe_cron`) supporting `every weekday at 9am`, `daily at 17:30`, `every 15 minutes`, `every monday and wednesday at 14:30`, and arbitrary 5-field cron expressions (`0 9 * * 1-5`, `*/15 * * * *`).
  - Added `list_schedules`, `add_timer`, `add_schedule`, `toggle_schedule` (recomputing stale `next_run_at` on re-enable), `cancel_schedule` (by id, exact label, or unique substring), and `pop_due_schedules` (removing fired one-shots and advancing recurring jobs strictly past `now`).
- **Agent Tools, Routing & Prompt Guidance (`agent/src/deskai/tools/scheduler.py`, `agent/src/deskai/tools/__init__.py`, `agent/src/deskai/tools/base.py`, `agent/src/deskai/prompt.py`):**
  - Registered `set_timer`, `schedule_task`, `list_schedules` (returning `Result(..., untrusted=True)`), and `cancel_schedule` in the `learning` tool group, broadcasting live `"schedules"` updates over `bus.py`.
  - Added `_SCHEDULE_RE` routing keywords in `tools/base.py` (`timer`, `remind`, `reminder`, `alarm`, `schedule`, `cron`, `weekday`, `daily`, `weekly`, `hourly`, `countdown`, etc.) and concise `Timers, reminders & schedules` guidance in `prompt.py`.
- **Background Scheduler Loop & Dynamic Island Notifications (`agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/main.ts`, `app/src/styles.css`):**
  - Added `bus.notification(title, body, kind)` emitting `{"type": "notification", ...}` and wired `get_schedules`, `toggle_schedule`, and `delete_schedule` in `Agent.on_ui`.
  - Added lightweight 1-second background `_scheduler_loop` in `Agent.run()`:
    - Due reminders/timers speak via `tts.say` and emit a non-focus-stealing Dynamic Island `notification` (warm amber clock glyph + caption, auto-settling after 6s when idle) without interrupting active commands.
    - Due workflows/commands enqueue into `_scheduled_queue`, wait cleanly if another command/listening/confirmation is active, and execute through `start_command(..., silent_ack=True)` so all confirmation/safety gates, history, and `Esc Esc` panic apply automatically (`panic()` also clears queued scheduled runs).
- **Settings → Schedules Pane (`app/src/settings.ts`, `app/src/settings.css`):**
  - Added macOS System Settings-style **Schedules** sidebar pane (`#ff3b30` alarm squircle icon) showing kind/recurrence badges, schedule descriptions, cron expressions, next-run timestamps, live enable/pause toggle switches, Refresh, and Delete confirmation over `bus.py`.
- **Unit Tests (`agent/tests/test_scheduler.py`):**
  - Added 5 test methods across 3 test classes covering one-shot duration/clock parsing, weekday rollover & 5-field cron calculation, atomic persistence/toggle/pop/cancel, tool registration/routing/`untrusted=True` reads, reminder vs. queued workflow firing while busy, and Settings `Agent.on_ui` CRUD.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (94 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 96 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 148ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live voice end-to-end smoke test of `"remind me in 1 minute..."` and scheduled workflow firing against a live LLM endpoint (covered deterministically by unit tests).

### Mistakes / Unresolved Issues
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 11 (Live Window / Screen Watcher)** or **Phase 5 (Engineering Quality & Distribution)** in `docs/ROADMAP.md`.


---

## 2026-11-25 — Phase 11: Live Window / Screen Watcher

### Status
- `Done` (Zero-LLM local window watcher with `text_match` on `COM_POOL` and `stabilize` perceptual dHash + pixel-diff detection, `watch_window` / `stop_watching` tools, Dynamic Island active-watch indicator, voice `"stop watching"` & `Esc Esc` panic cancellation, voice + Island completion/timeout announcements, and unit tests all implemented and verified.)

### Done
- **Zero-LLM Window Watcher & Tools (`agent/src/deskai/tools/watcher.py`, `agent/src/deskai/tools/__init__.py`, `agent/src/deskai/tools/base.py`, `agent/src/deskai/prompt.py`):**
  - Created `WindowWatcher` (`watcher` singleton) and registered `watch_window(window, condition, mode="stabilize"|"text_match", poll_seconds=4, timeout_minutes=60)` and `stop_watching(window="")` in the `learning` tool group (with `_WATCH_RE` routing keywords in `tools/base.py` and concise `Live window watcher` guidance in `prompt.py`).
  - **`text_match` mode:** Polls window title and visible UI Automation text/values on `COM_POOL` (`_collect_window_text_com`) with case-insensitive regex / literal matching and zero LLM calls.
  - **`stabilize` mode:** Captures lightweight downscaled RGB snapshots of the target window rect via `mss` + Pillow, computes a 64-bit dHash (`compute_dhash` / `hamming_distance`) and 64×36 grayscale normalized pixel diff (`frame_diff_ratio`), and triggers once the window remains unchanged for `K` consecutive polls (~16s default).
  - Handles window-closed detection, timeout cleanup, replacing duplicate watches on the same `hwnd`, and `Result(..., untrusted=True)` wrapping.
- **Bus, Agent Lifecycle & Cancellation (`agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`):**
  - Added `bus.watching(active, count, label, mode)` with `_last_watching` replay on overlay reconnect.
  - Wired `window_watcher.on_event = self._on_watch_event` in `Agent.run()` to announce matches, stabilization, window closure, and timeouts via `tts.say` + non-focus-stealing `bus.notification(..., kind="watch")`.
  - Added zero-LLM `STOP_WATCH_WORDS` fast-path (`"stop watching"`, `"cancel watching"`, etc.) in `Agent._command`, `LABELS` for `watch_window` / `stop_watching`, and `window_watcher.stop_all(reason="panic")` in `Agent.panic()`.
- **Dynamic Island Active-Watch Indicator (`app/src/main.ts`, `app/src/styles.css`):**
  - Added `"watching"` `ViewState` and `watching` WebSocket message handling with a subtle pulsing sky-blue ring/dot glyph (`32px` compact pill, `prefers-reduced-motion` safe, strictly non-activating and click-through), settling cleanly behind `recording` and clearing on completion, panic, or disconnect.
  - Added `.pill[data-state="watching"] .line-row` and `.pill[data-state="notification"] .line-row` visibility rules in `app/src/styles.css`.
- **Unit Tests (`agent/tests/test_watcher.py`):**
  - Added 6 unit tests covering tool registration/routing, dHash + pixel-diff helpers, `text_match` polling with mocked UIA text and zero LLM calls, `stabilize` detection with mocked changing-then-static frames and zero LLM calls, timeout announcement + cleanup, and cancellation via `Esc Esc` panic, voice `"stop watching"` fast-path, and `stop_watching` tool.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (100 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 102 total, 0 failures, 0 errors, 0 warnings).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 148ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live desktop end-to-end smoke test watching a real terminal build or render window on Windows (deterministic polling, UIA text matching, stabilization, timeout, and cancellation are verified by unit tests).

### Mistakes / Unresolved Issues
- 2 symlink security tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 5 (Engineering Quality & Distribution)** in `docs/ROADMAP.md` (the only remaining `Not Started` phase).
