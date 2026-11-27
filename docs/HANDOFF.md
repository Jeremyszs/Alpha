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

---

## 2026-11-25 — Phase 12: Dock Confirmations, Standing Approvals & Result Shelf

### Status
- `Done` (implementation and automated verification complete; live hardware smoke test deferred).

### Done
- `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`: prompt IDs tie the first valid voice or UI reply to its own confirmation. Stale replies are ignored, timeout declines, and failed rule writes do not approve an action. Reminders, watcher results and scheduled completions emit shelf items; scheduled completions attach Undo when available.
- `agent/src/deskai/safety.py`, `agent/src/deskai/tools/system.py`: atomic approval storage, exact matching, and protection against ordinary file tools modifying the approval store. Settings supports revocation of one or all rules. Shell commands and deletes always ask in this implementation.
- `agent/src/deskai/tools/browser.py`, `extension/background.js`: domain rules cover ordinary, non-submitting typing only, bound to the exact inspected HTTP(S) origin. Clicks, sensitive fields and explicit form submission still ask. Reload the unpacked extension to enable origin-scoped approvals.
- `agent/src/deskai/tools/scheduler.py`: workflow scheduling still requires confirmation when a workflow argument overrides a nominal reminder kind. Eligible workflow rules bind the workflow revision and exact schedule; downstream execution retains its own confirmation gates.
- `app/index.html`, `app/src/main.ts`, `app/src/styles.css`: non-activating dock reply buttons and a three-item result shelf with hover pause, dismissal and Undo. Card-specific hit regions preserve click-through in the gaps. Black surfaces match the dock, and the blue outline singles out one-time Yes without emphasizing persistence.
- `app/settings.html`, `app/src/settings.ts`, `app/src/settings.css`: keyboard-accessible pending confirmations and a Privacy & Safety approval list with refresh, individual revoke, and bulk revoke.
- `agent/tests/test_approvals.py`, `agent/tests/test_local_security.py`: tested matching, revocation, failure, cancellation, stale replies, browser scope, and shelf payloads; isolated security-test trash artifacts in the test temporary directory.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: PASS (109 passed, 2 skipped, 111 total).
- `cd app; npx tsc --noEmit`: PASS.
- `cd app; npm run build`: PASS.
- `cargo check --manifest-path app/src-tauri/Cargo.toml`: PASS (Rust changes were present at start; none made in this phase).
- `node --check extension/background.js`: PASS.
- Mocked Chromium Settings checks passed: keyboard replies and focus, remote clearing, failed-save recovery, single/bulk revocation, and layout at 200% zoom.

### Missed / Deferred
- Live Windows WebView2 focus/click-through, physical microphone confirmations, and the paired Chrome extension still need a hardware smoke test. The dock remains pointer-operated by design; use voice or the focusable Settings confirmation controls, and Activity for keyboard Undo.

### Mistakes / Unresolved Issues
- Two existing symlink tests remain skipped without Windows symlink privilege (`WinError 1314`).

### Next Recommended Step
- Smoke-test the dock in Windows with a harmless confirmation, reminder, and reversible scheduled action, then proceed to Phase 13.


---

## 2026-11-25 — Phase 13: Sound Cues, Model Presets & Display Awake

### Status
- `Done` (All Phase 13 deliverables — synthesized sound cues, model presets + local Ollama/LM Studio auto-detection + live `/v1/models` dropdown, Windows display-awake lease guard, Settings UI, and unit tests — implemented and verified.)

### Done
- **Subtle Sound Cues (`agent/src/deskai/audio/cues.py`, `agent/src/deskai/config.py`, `.env.example`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`):**
  - Created `SoundCues` synthesizing lightweight (<100ms, 24 kHz float32 mono, smooth attack/decay envelopes) earcons for `listen_start`, `confirm`, `done`, `error`, and `panic` using NumPy and playing non-blocking via a dedicated `sounddevice.OutputStream` thread with 20ms cancel granularity.
  - Added `DESKAI_SOUND_CUES` (`subtle` | `minimal` | `off`, default `subtle`) and `DESKAI_SOUND_VOLUME` (`0.0..1.0`, default `0.35`) to `config.py` and `.env.example`.
  - Wired cues into `Agent` (`ptt_down`, `barge_in`, `_wake_listen`, `confirm`, `_command` done/error, and `panic` which cancels any in-flight cue before playing the stop earcon) and added `preview_cue` and live `set_sound_cues` WebSocket handlers.
- **Model Presets & Local Server Auto-Detection (`agent/src/deskai/probe.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`):**
  - Added `MODEL_PRESETS` covering OpenAI, Gemini, Anthropic, Grok / xAI, DeepSeek, OpenRouter, Ollama (`http://localhost:11434/v1`), and LM Studio (`http://localhost:1234/v1`).
  - Implemented stdlib-only (`urllib.request` via `asyncio.to_thread`) `list_models(base_url, api_key)` and concurrent `detect_local_providers()` probing Ollama and LM Studio, wired over `bus.py` via `detect_providers` → `providers` and `list_models` → `models`.
- **Windows Display-Awake Guard (`agent/src/deskai/awake.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/workflows.py`, `agent/src/deskai/tools/watcher.py`):**
  - Created thread-safe, lease-keyed `DisplayAwakeGuard` wrapping Windows `SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED)` with `atexit` registration and `hold(...)` `try/finally` safety.
  - Acquired leases during active command execution (`agent.py`), workflow demonstration recording (`workflows.py`), and active window watching (`tools/watcher.py`), releasing cleanly on idle, panic (`release_all()`), or shutdown.
- **Settings UI (`app/src/settings.ts`, `app/src/settings.css`):**
  - Added **Presets** (cloud provider chips + Ollama/LM Studio detection badges and **Detect** button) and a live `/v1/models` selector dropdown with **Fetch Models** alongside manual `DESKAI_MODEL` text entry in Settings → Model.
  - Added **Sound cues** (`Subtle` / `Minimal` / `Off`, volume slider, and cue picker + **Preview** button) in Settings → Voice, applying sound cue changes live over WebSocket without requiring a restart.
- **Tests (`agent/tests/test_cues_and_presets.py`):**
  - Added 10 unit tests across 4 test classes covering earcon duration/normalization/mode filtering/cancellation, presets + `/v1/models` parsing + local server detection, display-awake lease refcounting/`hold`/`release_all`, and `Agent.on_ui` / `panic()` integration.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (119 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 121 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 555ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live Windows hardware audio playback check of the 5 synthesized earcons and live local Ollama / LM Studio server probe (deterministic logic verified via unit tests).

### Mistakes / Unresolved Issues
- Initial implementation of `probe.py` imported `httpx` (which is not in `agent/pyproject.toml`); replaced with stdlib `urllib.request` + `asyncio.to_thread` and re-verified all 121 tests pass.
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 14 (Secret Redaction, Usage Telemetry & Diagnostics Export)** in `docs/ROADMAP.md`.


---

## 2026-11-25 — Phase 14: Secret Redaction, Usage Telemetry & Diagnostics Export

### Status
- `Done` (Outbound secret/PII redaction across tool outputs, history, and `deskai.log`, rolling 500-turn token/cache/voice-latency telemetry, scrubbed diagnostics zip export, portable backup export/import, Settings → Activity & About UI, and unit tests all implemented and verified.)

### Done
- **Outbound Secret & PII Redaction (`agent/src/deskai/safety.py`, `agent/src/deskai/__main__.py`, `agent/src/deskai/agent.py`):**
  - Implemented `redact_secrets(text, known_secrets=..., include_env=True)` and `collect_env_secrets()` in `safety.py` stripping `sk-*`, `AIza*`, `gh[pousr]_*` / `github_pat_*`, `xox*`, `AKIA*`, `Bearer` tokens, Luhn-valid payment card numbers (13–19 digits), and secret values loaded from settings / `.env` files while leaving non-secret config values untouched.
  - Added `SecretRedactingFilter` attached to all logging handlers in `__main__.py` so secrets never reach `deskai.log` or stdout.
  - Applied `redact_secrets` in `Agent._execute`, `Agent._workflow_chat_locked`, and `safety.record_history` before tool outputs (clipboard, files, UIA, browser, shell, MCP) enter LLM context, logs, or `history.jsonl`.
- **Usage & Latency Telemetry (`agent/src/deskai/telemetry.py`, `agent/src/deskai/config.py`, `agent/src/deskai/brain.py`, `agent/src/deskai/agent.py`):**
  - Added `TELEMETRY_FILE` (`~/.deskai/telemetry.jsonl`) and `EXPORTS_DIR` (`~/.deskai/exports`) in `config.py`.
  - Extended `brain.Thought` and `brain.think` with `stream_options={"include_usage": True}` (with automatic fallback for endpoints rejecting `stream_options`) to capture `input_tokens`, `output_tokens`, `cached_tokens` (`prompt_tokens_details.cached_tokens`, `cached_tokens`, `prompt_cache_hit_tokens`), and `ttft_ms`.
  - Wired per-turn `stt_ms`, `ttft_ms`, `tts_ms`, and token/cache metrics in `Agent._handle_audio`, `Agent._command`, `Agent._think_and_act`, `Agent._speak`, and `Agent._on_tts_start`, persisted atomically in `telemetry.jsonl` (rolling 500 entries) via `telemetry.record_turn` and summarized by `telemetry.summarize_telemetry`.
- **Diagnostics Export & Portable Backup/Restore (`agent/src/deskai/telemetry.py`, `agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`):**
  - Added `telemetry.export_diagnostics(...)` generating a scrubbed zip (`deskai.log`, `config.redacted.json`, `probe.json`, `telemetry_summary.json`) with zero secrets.
  - Added `telemetry.export_backup(...)` and `telemetry.import_backup(...)` for portable zip/JSON backup & restore of `workflows/`, `memory.json`, `schedules.json`, and `approvals.json` with zip-slip path rejection, schema validation before atomic writes, and live UI refresh broadcasts.
  - Wired `get_telemetry`, `export_diagnostics`, `export_backup`, and `import_backup` over `bus.py` in `Agent.on_ui`.
- **Settings UI (`app/src/settings.ts`, `app/src/settings.css`):**
  - Added a compact **Usage & Latency** summary card (Today / Last 7 days token totals, cache hit rate, average voice latency with STT/TTFT/TTS breakdown) in Settings → Activity.
  - Added **Diagnostics & Backup** actions (**Export Diagnostics**, **Export Backup**, **Import Backup** with file picker and optional Save Copy download) in Settings → About.
- **Tests (`agent/tests/test_redaction_telemetry.py`):**
  - Added 10 unit tests across 4 test classes covering API key/Bearer/Luhn/env redaction, log filtering, 500-entry rolling telemetry & today/7-day/latency aggregation, zero-secret diagnostics zip verification, backup export/import roundtrip & zip-slip rejection, `brain.think` usage/TTFT capture, and `Agent._execute` redaction + `on_ui` handlers.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (129 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 131 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 411ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live end-to-end smoke test in the running Tauri Settings window clicking Export Diagnostics, Export Backup, and Import Backup against a live model endpoint (covered deterministically by unit tests and TypeScript/Vite build checks).

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 15 (Visual MCP Server Manager in Settings)** in `docs/ROADMAP.md`.


---

## 2026-11-25 — Phase 15: Visual MCP Server Manager in Settings

### Status
- `Done` (Atomic `mcp.json` CRUD, local stdio + remote HTTP/SSE transport support, live server probing, per-tool `safe` flags with immediate `REGISTRY` updates, WebSocket bus integration, Settings → Integrations (MCP) pane, and unit tests all implemented and verified.)

### Done
- **MCP Config CRUD, Multi-Transport & Live Probe (`agent/src/deskai/tools/mcpbridge.py`):**
  - Extended `mcpbridge.py` with thread-safe atomic `.tmp` + `os.replace` read/write of `mcp.json` (`load_config`, `save_config`, `upsert_server` with rename support, `delete_server`, `set_server_enabled`, `set_tool_safe`, `list_servers`, `reload`), preserving extra top-level keys and validating server names, transports (`stdio`, `http`, `sse`), commands, and `http(s)` URLs.
  - Added remote **Streamable HTTP** (`streamable_http_client` + `create_mcp_http_client(headers=...)`) and **SSE** (`sse_client`) transport support alongside local **stdio** (`StdioServerParameters`).
  - Added ephemeral `probe_server(name_or_spec, timeout=15.0)` to test saved servers or unsaved drafts and discover tools without leaking connections.
  - Preserved default-deny confirmation posture (`Tool.risk` asks before running unless explicitly listed in `safe_tools`) and `Result(..., untrusted=True)` wrapping; `set_tool_safe` updates both `mcp.json` and any live registered `REGISTRY[reg_name].risk` immediately.
- **WebSocket Bus & Agent Handlers (`agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`):**
  - Documented and wired `get_mcp_servers`, `mcp_save_server`, `mcp_delete_server`, `mcp_toggle_server`, `mcp_set_tool_safe`, `mcp_probe`, and `mcp_reload` → `mcp_servers`, `mcp_result`, and `mcp_probe_result`, guarded by a serialized `_reload_mcp()` lock.
- **Settings → Integrations (MCP) Pane (`app/src/icons.ts`, `app/src/settings.ts`, `app/src/settings.css`):**
  - Exported Lucide `Plug` icon in `app/src/icons.ts` and added the **Integrations** sidebar item in `app/src/settings.ts`.
  - Built the server list with Connected / Error / Disabled status pills, transport badges, command/URL display, discovered tool counts, enable/disable switch, **Test Connection**, **Edit**, and **Delete** controls.
  - Built the Add/Edit Server form supporting **Local (stdio)** (`command`, `args`, `env`), **Remote HTTP**, and **Remote SSE** (`url`, `headers`), with inline **Test Connection** probing before saving.
  - Added expandable per-server discovered tool lists with per-tool **Require confirmation** / **Always safe** segmented toggles.
- **Tests (`agent/tests/test_mcp_manager.py`):**
  - Added 6 unit tests across 3 test classes covering atomic `mcp.json` CRUD/validation/rename/delete, multi-transport startup (`connected` / `error` / `disabled`), default confirmation + `untrusted=True` + live `set_tool_safe` flipping, saved & draft `probe_server`, and `Agent.on_ui` WebSocket handlers.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (135 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 137 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 436ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live end-to-end smoke test in the running Tauri Settings window against a real local stdio MCP server and remote HTTP/SSE MCP server (covered deterministically by unit tests and TypeScript/Vite builds).

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 16 (Command Queue, Mid-Task Steering & Context Compaction)** in `docs/ROADMAP.md`.


---

## 2026-11-25 — Phase 16: Command Queue, Mid-Task Steering & Context Compaction

### Status
- `Done` (FIFO command queue with `queue`/`steer`/`interrupt` modes, mid-task steering injection preserving completed steps, automatic rolling context compaction into `<session_summary>` with static-prefix cache preservation, dock queue count pill + Clear control, Settings live controls, and 13 unit tests all implemented and verified.)

### Done
- **Configuration & WebSocket Protocol (`agent/src/deskai/config.py`, `.env.example`, `agent/src/deskai/bus.py`):**
  - Added `DESKAI_BUSY_MODE` (`queue` | `steer` | `interrupt`, default `queue`), `DESKAI_CONTEXT_LIMIT` (default `32000`, min `4000`), `DESKAI_COMPACT_THRESHOLD` (default `0.60`), `DESKAI_COMPACT_MAX_TURNS` (default `20`), and `DESKAI_COMPACT_KEEP_TURNS` (default `6`) in `config.py` and `.env.example`.
  - Added `bus.queue(items)` (`{"type": "queue", "count": int, "items": [{"id", "text"}]}`) with reconnect replay (`_last_queue`) and documented `clear_queue` and `set_session_prefs` UI→agent messages in `bus.py`.
- **FIFO Command Queue & Mid-Task Steering (`agent/src/deskai/agent.py`):**
  - Updated `start_command`, `_run_command_queue`, `ptt_down`, `ptt_up`, `barge_in`, `_hands_free_done`, and `_handle_audio_while_busy` so non-panic voice and Spotlight commands arriving while Deskai is busy follow `DESKAI_BUSY_MODE`:
    - `queue` (default): enqueues commands FIFO, emits live `queue` updates, and drains sequentially after the active command completes without flashing `idle` between queued runs.
    - `steer` (or explicit steering prefixes such as `"actually…"`, `"wait, also…"`, `"instead of that…"` detected by `is_steer_command` even in `queue` mode): injects the user update into `_think_and_act` before the next model turn (and keeps the loop alive if it arrives mid-final-stream) without discarding completed steps, widening tool selection as needed.
    - `interrupt`: cancels the active task and runs the new command immediately.
  - Kept `"stop"` (`STOP_WORDS`) and `Esc Esc` (`panic()`) aborting immediately and clearing both `_command_queue` and `_steer_queue`.
  - Wired `clear_queue` (clears pending queued commands without cancelling the active task) and `set_session_prefs` (updates `busy_mode` and `context_limit` live) in `Agent.on_ui`.
- **Automatic Context Compaction (`agent/src/deskai/brain.py`, `agent/src/deskai/agent.py`):**
  - Added deterministic `brain.estimate_tokens` (accounting for text, `tool_calls` JSON, and fixed ~800-token image estimates instead of raw base64 lengths) and `brain.summarize_history` with deterministic `_fallback_summary` fallback if the LLM call fails.
  - Added atomic turn segmentation (`Agent._split_turns`), threshold checks (`_needs_compaction` triggering above `compact_threshold * context_limit` or `> compact_max_turns`), and `Agent._maybe_compact` compressing older turns into `self._session_summary` while keeping the last N raw turns intact.
  - Updated `Agent._trimmed` to inject `<session_summary>` as a stable `user`/`assistant` message pair right after `system`, preserving the static cacheable prompt prefix byte-for-byte.
- **Dock Queue Pill & Settings Controls (`app/index.html`, `app/src/main.ts`, `app/src/styles.css`, `app/src/settings.ts`):**
  - Added `#queue-row` (`#queue-pill` showing `N queued` with tooltip preview + `#queue-clear` button sending `{"type": "clear_queue"}`) inside `#panel` with `tabindex="-1"`, `reportRegions` hit-testing strictly on `#queue-row` when visible, and disconnect cleanup, keeping the overlay non-activating and click-through everywhere else.
  - Added **When busy** (`Queue` | `Steer` | `Interrupt`) in Settings → General → Interrupting and **Context budget** (`16k` / `32k` / `64k` / `128k`) in Settings → Model → Capabilities, both applied live via `LIVE_KEYS` + `set_session_prefs` without restarting Deskai.
- **Tests (`agent/tests/test_queue_compaction.py`):**
  - Added 13 unit tests across 3 test classes covering FIFO execution order & `queue` events, `clear_queue` without stopping the active task, immediate `"stop"` abort + queue clearing, `interrupt` mode, live `set_session_prefs`, steering prefix detection & mid-loop injection without losing completed steps, token estimation for text/images, atomic turn splitting, turn-limit and token-limit compaction with static-prefix preservation, and LLM-error extractive fallback.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (148 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 150 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 488ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live Windows desktop end-to-end smoke test of queuing/steering multiple voice or Spotlight commands and clicking the dock queue `Clear` button against a live LLM endpoint (covered deterministically by unit tests and TypeScript/Vite builds).

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 17 (Browser Guardrails: Challenge Detection, Press Guard & Teach Bar)** in `docs/ROADMAP.md`.


---

## 2026-11-25 — Phase 17: Browser Guardrails (Challenge Detection, Press Guard & Teach Bar)

### Status
- `Done` (Challenge/2FA/login wall detection with clean pause + voice/dock notification, Press Guard high-risk element classification with exact label & domain confirmation, Chrome Web Workflow Teach Bar with live recording badge & Stop control, and 12 unit tests all implemented and verified.)

### Done
- **Challenge / Login / 2FA Detection (`extension/background.js`, `agent/src/deskai/tools/browser.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/prompt.py`):**
  - Added `detectChallenge()` inside `extension/background.js` (`pageCommand`) scanning visible CAPTCHA iframes and widgets (reCAPTCHA, Cloudflare Turnstile, hCaptcha, Arkose/DataDome/generic CAPTCHA), bot-check interstitials, 2FA/OTP inputs (`autocomplete="one-time-code"`, OTP labels, multi-digit single-char code inputs), and password login walls, returning structured `challenge` metadata on both `read` and `inspect`.
  - Added defense-in-depth `detect_challenge(payload, context=...)` and `_notify_challenge()` in `agent/src/deskai/tools/browser.py` plus `CHALLENGE_NOTICE` (`"This page needs you to sign in or complete a check — tell me when you're ready."`).
  - Updated `browser_read` to pause cleanly, notify via `bridge.on_challenge`, and omit clickable elements when a challenge is detected; updated `browser_click` and `browser_type` to pause before confirmation or acting when a challenge is detected.
  - Wired `Agent._on_browser_challenge` in `agent/src/deskai/agent.py` to speak `CHALLENGE_NOTICE` (with 4s deduplication cooldown) and emit non-focus-stealing dock notifications (`bus.notification` + `bus.shelf_item`, `kind="challenge"`), and added browser guardrails guidance in `agent/src/deskai/prompt.py`.
- **Press Guard (`extension/background.js`, `agent/src/deskai/tools/browser.py`):**
  - Enriched `describe(el)` in `extension/background.js` with `role`, `aria_label`, `href`, and `form_context` (form `action`/`name`/`id`/`aria-label`, container headings, `formaction`, `data-testid`, `data-action`, `inputmode`) alongside `origin` and `url`.
  - Added `classify_press_guard(target, action)` in `agent/src/deskai/tools/browser.py` classifying `payment/checkout`, `password/sensitive field`, `destructive/delete action`, `send/publish/submit`, and `unlabeled or uncertain target` elements.
  - Updated `browser_click` and `browser_type` confirmation prompts to include the exact sanitized element label, domain, and risk category, never allowing standing approvals on high-risk Press Guard targets or form submissions.
- **Web Workflow Teach Bar (`extension/manifest.json`, `extension/content.js`, `extension/background.js`, `agent/src/deskai/tools/browser.py`, `agent/src/deskai/workflows.py`, `agent/src/deskai/agent.py`):**
  - Created `extension/content.js` (registered in `extension/manifest.json` `content_scripts`, bumped extension to `0.3.0`) rendering a minimal non-intrusive closed Shadow DOM pill (`data-deskai-ui="true"`, ignored by `pageCommand`) at bottom-right matching `DESIGN.md` with pulsing red dot (`prefers-reduced-motion` safe), live step counter, and a **Stop** button.
  - Added `Bridge.set_recording(active, events)` (with reconnect replay) and inbound `{"type": "event", "event": "stop_recording"}` handling via `Bridge.on_event`.
  - Wired `WorkflowRecorder.start()`, `_append_locked()`, and `stop()` in `agent/src/deskai/workflows.py` to sync recording state to Chrome, and wired `Agent._on_browser_event` to stop recording, distill the trace into `workflow_draft`, and announce completion when the user clicks Stop on the Chrome Teach Bar.
- **Tests (`agent/tests/test_browser_guardrails.py`):**
  - Added 12 unit tests across 3 test classes (`ChallengeDetectionTests`, `PressGuardTests`, `TeachBarTests`) covering extension + Python fallback challenge detection, read/click/type pause behavior, Agent voice + dock notifications, Press Guard categorization + exact label/domain confirmation + standing-approval blocking, recorder → bridge Teach Bar broadcasts, reconnect replay + Stop event dispatch, and manifest/content script integrity.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (160 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 162 total, 0 failures, 0 errors).
- `node --check extension/background.js` & `node --check extension/content.js`: **PASS**.
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live Chrome manual smoke test after reloading the unpacked `extension/` in `chrome://extensions` (verifying CAPTCHA/2FA/login wall pause, Press Guard confirmation prompt, and Teach Bar Stop button on a live tab; deterministic logic covered by unit tests and `node --check`).

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).
- Note: Users with the unpacked Chrome extension already loaded should click **Reload** on Deskai Bridge in `chrome://extensions` to pick up `manifest.json` (`0.3.0`), `content.js`, and the updated `background.js`.

### Next Recommended Step
- Proceed to **Phase 18 (Secret Vault Connectors & Background Process Manager)** in `docs/ROADMAP.md`.


---

## 2026-11-25 — Phase 18: Secret Vault Connectors & Background Process Manager

### Status
- `Done` (Secret Vault DPAPI & password manager CLI connectors, confirmation-gated `fill_secret` zero-leak injection tool, unified `ProcessRegistry` tracking shell/watcher/scheduled tasks, Settings Privacy & Activity UI panes, and 13 unit tests all implemented and verified.)

### Done
- **Secret Vault & Password Manager Connectors (`agent/src/deskai/vault.py`, `agent/src/deskai/config.py`, `agent/src/deskai/safety.py`):**
  - Added `VAULT_BIN_FILE` (`~/.deskai/vault.bin`) and `VAULT_CONFIG_FILE` (`~/.deskai/vault-config.json`) in `config.py` and added `vault.bin`, `vault.bin.tmp`, `vault-config.json`, and `vault-config.tmp` to `safety._PRIVATE_PARTS`.
  - Implemented Windows DPAPI (`CryptProtectData` / `CryptUnprotectData` with `CRYPTPROTECT_UI_FORBIDDEN` and app entropy) encrypted local vault with atomic writes, metadata-only `list_local_entries()` (never returning secrets), `save_local_entry()`, and `delete_local_entry()`.
  - Implemented CLI detection and non-shell (`shell=False`) secret resolution for **1Password (`op`)**, **Bitwarden (`bw`)**, and **Proton Pass (`pass-cli`)** (including `op://` and `pass://` references), with per-provider enable/disable persistence in `vault-config.json`.
- **Confirmation-Gated `fill_secret` Tool (`agent/src/deskai/tools/vault.py`, `agent/src/deskai/tools/__init__.py`, `agent/src/deskai/tools/base.py`, `agent/src/deskai/prompt.py`, `agent/src/deskai/agent.py`):**
  - Registered `fill_secret(entry_name, target, field="password", provider="", submit=False)` in the `vault` tool group with `_VAULT_RE` routing and mandatory confirmation (`risk=_fill_secret_risk`, never eligible for standing approvals).
  - Supports direct local injection into the focused desktop field (via `desktop.kb.type`, bypassing clipboard) or a Chrome element (via `browser.bridge.call("type", ...)` while still blocking CAPTCHA/2FA challenges), guaranteeing resolved secret values never appear in LLM tool results, logs, or exception messages.
  - Added `LABELS["fill_secret"]` in `agent.py` and brief Secret Vault guidance in `prompt.py`.
- **Unified Background Process Manager (`agent/src/deskai/processes.py`, `agent/src/deskai/tools/system.py`, `agent/src/deskai/tools/watcher.py`, `agent/src/deskai/agent.py`):**
  - Created thread-safe `ProcessRegistry` (`registry`) tracking running and recent `shell`, `watcher`, and `scheduled_workflow` tasks with live elapsed time, scrubbed rolling 40-line tail output (`redact_secrets`), `stop()`, `stop_all()`, `clear_finished()`, and throttled `bus.emit("processes", ...)` updates.
  - Upgraded `run_powershell(command, background=False)` in `tools/system.py` to stream `Popen` output into `ProcessRegistry`, support `background=True` detached execution, and terminate/kill cleanly on Stop or `panic()`.
  - Integrated `WindowWatcher` (`tools/watcher.py`) and scheduled workflow/command runs (`Agent._drain_scheduled_queue`) with `ProcessRegistry` so all background tasks can be monitored and stopped from one place.
- **Bus Protocol & Settings UI (`agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`, `app/src/icons.ts`, `app/src/settings.ts`, `app/src/settings.css`):**
  - Added WebSocket handlers for `get_vault`, `vault_toggle_provider`, `vault_save_entry`, `vault_delete_entry`, `get_processes`, `stop_process`, and `clear_processes`.
  - Added **Secret Vault & Password Managers** section in Settings → Privacy & Safety (provider detection badges, enable/disable switches, Local DPAPI entry list, and inline Add Local Credential form).
  - Added **Background Processes** section in Settings → Activity showing kind/status badges, live-ticking elapsed time, PID/exit code, expandable tail output, **Stop / Kill**, **Refresh**, and **Clear Finished** controls.
- **Tests (`agent/tests/test_vault_and_processes.py`, `agent/tests/test_tool_routing.py`):**
  - Added 13 unit tests across `VaultTests`, `FillSecretToolTests`, and `ProcessRegistryTests` covering DPAPI encryption round-trip & zero plaintext on disk, CLI detection & resolution (`op`/`bw`/`pass-cli`), `_PRIVATE_PARTS` protection, confirmation gate & no standing approval, desktop & Chrome zero-leak injection + CAPTCHA blocking + error scrubbing, `ProcessRegistry` lifecycle & secret redaction, `run_powershell` foreground/background tracking, watcher stop-via-registry, and `Agent.on_ui` bus handlers.
  - Added `"vault"` to `VALID_GROUPS` in `agent/tests/test_tool_routing.py`.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (173 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 175 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 525ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live end-to-end smoke test against real installed `op` / `bw` / `pass-cli` binaries and a live Chrome login tab (covered deterministically by unit tests and real Windows DPAPI round-trip tests).

### Mistakes / Unresolved Issues
- Initial test run hit `ImportError: cannot import name 'DATA_DIR' from '_deskai_local_security.config'` when `processes.py` eagerly imported `bus.py` at module import time; fixed via lazy `bus` import inside `ProcessRegistry._broadcast()`.
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 19 (Multi-Profile Switching & Auto-Updater)** in `docs/ROADMAP.md`.


---

## 2026-11-25 — Phase 19: Multi-Profile Switching & Auto-Updater

### Status
- `Done` (Multi-profile mode switching persisted in `~/.deskai/profiles.json`, voice + Spotlight `/mode` + Settings → General switching, non-activating dock mode badge, Tauri v2 `tauri-plugin-updater` GitHub Releases integration with graceful Python sidecar shutdown before restart, Settings → About Updates UI, and 7 unit tests all implemented and verified.)

### Done
- **Multi-Profile / Mode Switching Core (`agent/src/deskai/config.py`, `agent/src/deskai/profiles.py`, `agent/src/deskai/safety.py`, `agent/src/deskai/brain.py`, `agent/src/deskai/audio/tts.py`):**
  - Added `PROFILES_FILE = DATA_DIR / "profiles.json"` in `config.py` and added `"profiles.json"` / `"profiles.tmp"` to `safety._PRIVATE_PARTS`.
  - Created `agent/src/deskai/profiles.py` with thread-safe atomic `.tmp` + `os.replace` persistence seeding built-in profiles (`Default`, `Coding`, `Research`) and supporting custom profiles (up to 20).
  - Each profile overrides `persona`, `base_url`, `model`, `voice` (cloud TTS voice or local Piper voice), and an optional `allowlist` **subset** (strictly validated so profiles can only narrow — never expand — the base `.env` allowlist or access private paths).
  - Added `brain.reconfigure_client()` and `Speaker.apply_voice_change()` so switching profiles applies endpoint, model, persona, voice, and allowlist overrides live without restarting the Python agent.
  - Added `parse_mode_command()` recognizing Spotlight `/mode <name>`, `/profile <name>`, bare `/mode`, and explicit voice phrases (`"switch to coding mode"`, `"change my mode to research"`).
- **Agent & Bus Integration (`agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`):**
  - Added `bus.profiles()` / `_last_profiles` replay on WebSocket connect and documented `profiles`, `profile_result`, `get_profiles`, `switch_profile`, `save_profile`, and `delete_profile`.
  - Wired `Agent.run()` to restore and apply the persisted active profile across restarts and broadcast `profiles`.
  - Wired `Agent.start_command()` to intercept `/mode` / voice mode-switch commands immediately (zero LLM tokens) with spoken + dock notifications, and wired `Agent.on_ui()` CRUD handlers.
- **Tauri v2 Auto-Updater (`app/src-tauri/Cargo.toml`, `app/src-tauri/tauri.conf.json`, `app/src-tauri/capabilities/default.json`, `app/src-tauri/src/lib.rs`, `.env.example`):**
  - Added `tauri-plugin-updater = "2"` to `Cargo.toml`, `"updater:default"` to `capabilities/default.json`, and `"createUpdaterArtifacts": true` + `plugins.updater` targeting `https://github.com/Jeremyszs/Deskai/releases/latest/download/latest.json` with minisign signature verification in `tauri.conf.json`.
  - Extracted `stop_agent_sync()` in `lib.rs` and added `app_version`, `updater_check`, `updater_download` (streaming `"updater-progress"` events to Settings), and `updater_restart_to_update` (which gracefully shuts down the managed Python sidecar before installing and calling `app.restart()`).
  - Added `DESKAI_AUTO_UPDATE_CHECK=1` to `.env.example`.
- **Dock & Settings UI (`app/index.html`, `app/src/main.ts`, `app/src/styles.css`, `app/src/icons.ts`, `app/src/settings.ts`, `app/src/settings.css`):**
  - Added a subtle non-activating `#p-mode` pill badge inside the dock panel header (`.p-head`) when a non-default profile is active, preserving strict click-through and zero focus steal.
  - Added **Mode & Profiles** group in Settings → General with active mode badge, quick-switch pills, profile cards showing override chips, inline New/Edit Profile form, and Delete for non-default profiles.
  - Added **Updates** group in Settings → About with current version, automatic startup check toggle (`DESKAI_AUTO_UPDATE_CHECK`, applied live via `LIVE_KEYS`), **Check for Updates**, version & scrollable release notes display, live download progress bar, and one-click **Restart to Update**.
- **Tests (`agent/tests/test_profiles.py`):**
  - Added 7 unit tests across `ProfilesCoreTests`, `ProfilesAgentIntegrationTests`, and `UpdaterConfigTests` covering built-in seeding & persistence, live overrides (persona/endpoint/model/voice/allowlist subset), allowlist expansion rejection & `default` deletion guard, `parse_mode_command`, `Agent.start_command` voice & `/mode` switching, `Agent.on_ui` CRUD, and `tauri.conf.json` updater configuration validity.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (180 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 182 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 650ms).
- `cargo check --manifest-path app/src-tauri/Cargo.toml`: **PASS** (`dev` profile, 0 warnings).
- `cargo test --manifest-path app/src-tauri/Cargo.toml --lib`: **PASS** (7 passed, 0 failed).

### Missed / Deferred
- Live end-to-end signed GitHub Release update download & restart test (requires publishing a signed `latest.json` release artifact with a real minisign private/public keypair).
- Replace the placeholder minisign `pubkey` in `app/src-tauri/tauri.conf.json` with the real key generated by `npx tauri signer generate` before cutting a public release.

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- All Phases 12–19 are now `Done`. The only remaining `Not Started` roadmap item is **Phase 5 (Engineering Quality & Distribution)** (`.github/workflows/ci.yml` + NSIS packaging & first-run onboarding), which is also the natural place to wire the real Tauri updater signing key and release pipeline.


---

## 2026-11-25 — Phase 20: Saved Custom Endpoints & Model-ID Probing

### Status
- `Done` (Saved custom endpoints with DPAPI key encryption, model-ID-level probing for both active form and individual saved endpoints, Settings → Model UI, `safety._PRIVATE_PARTS` protection, roadmap Phases 21–24 planned, and unit tests passing.)

### Done
- **Saved Custom Endpoints Store (`agent/src/deskai/endpoints.py`, `agent/src/deskai/config.py`, `agent/src/deskai/safety.py`):**
  - Added `ENDPOINTS_FILE = DATA_DIR / "endpoints.json"` and protected `"endpoints.json"` / `"endpoints.json.tmp"` in `safety._PRIVATE_PARTS`.
  - Implemented atomic JSON CRUD (`list_endpoints`, `get_endpoint_resolved`, `save_endpoint`, `delete_endpoint`) with Windows DPAPI encryption for saved API keys, masked metadata (`api_key_masked`), and `keep_api_key` preservation when editing.
- **Model-ID-Aware Probing (`agent/src/deskai/probe.py`):**
  - Updated `check_all()` to accept explicit `base_url`, `api_key`, `model`, and `vision_model` using an ephemeral `AsyncOpenAI` client (closed in `finally`).
  - Added an explicit `model` check executing a real completion against the target model ID first, classifying auth (`401/403`) vs. model-not-found (`404`) errors and short-circuiting `streaming`, `tool calling`, and `vision` on fatal failures.
- **Agent & Bus Wiring (`agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`):**
  - Added `get_endpoints`, `save_endpoint`, `delete_endpoint`, `use_endpoint`, and extended `probe` to accept either `endpoint_id` or explicit `(base_url, api_key, model)`.
- **Settings → Model UI (`app/src/settings.ts`, `app/src/settings.css`):**
  - Added **Saved endpoints** section with Save Current, New Endpoint, inline editor, Use, per-endpoint **Test** with inline check results, Edit, and Delete.
  - Updated Connection **Test** to immediately test the current form's endpoint, API key, and model ID.
- **Roadmap Extended (`docs/ROADMAP.md`):**
  - Added Phases 20–24 and documented the remaining execution order (`21 → 22 → 23 → 24 → 5`).

### Verification Run
- `agent/.venv/Scripts/python.exe -m unittest agent/tests/test_endpoints_and_probe.py agent/tests/test_cues_and_presets.py -v`: **PASS** (16 passed).
- `cd app; npm run build` (`tsc && vite build`): **PASS** (0 errors).

### Missed / Deferred
- Full `unittest discover` run after adding `"endpoints.json"` to `safety._PRIVATE_PARTS` (will verify right after).

### Mistakes / Unresolved Issues
- None known.

### Next Recommended Step
- Proceed to **Phase 21 (Live Model Switching, Auto-Capabilities & Spotlight `/model`)** in `docs/ROADMAP.md`.

---

## 2026-11-25 — Phase 21: Live Model Switching, Auto-Capabilities & Spotlight `/model`

### Status
- `Done` (Live model/endpoint/capability hot-swap without restarts, one-click Apply detected capabilities under probe results, Spotlight `/model` & voice model switching, and 6 unit tests all implemented and verified.)

### Done
- **Live Model Hot-Swap (`agent/src/deskai/brain.py`, `agent/src/deskai/profiles.py`, `agent/src/deskai/bus.py`, `agent/src/deskai/agent.py`):**
  - Added `brain.apply_model_live(base_url, api_key, model, vision, tool_mode)` validating inputs, updating `settings` live, and rebuilding `brain.client` via `reconfigure_client` without restarting the Python sidecar.
  - Added `profiles.update_base_model()` so `_BASE_SETTINGS` stays synchronized after a live model/endpoint hot-swap.
  - Added `set_model_live` (UI → agent) and `model_live_result` (agent → UI) over `bus.py` and wired `Agent.on_ui` to handle both direct field hot-swaps and `endpoint_id`-based saved endpoint activation.
- **Spotlight `/model` & Voice Model Switch (`agent/src/deskai/endpoints.py`, `agent/src/deskai/agent.py`, `app/command.html`):**
  - Added `endpoints.find_endpoint()` (resolving by ID, exact name, exact model ID, unique prefix, or unique substring) and `endpoints.parse_model_command()` (matching `/model`, `/models`, `/model <name>`, and explicit voice phrases like *"switch model to <name>"*).
  - Wired `Agent.start_command()` to intercept `/model` and voice model switches with zero LLM tokens, listing saved endpoints on bare `/model` or hot-swapping the matching saved endpoint live with spoken + dock notification + `model_live_result` broadcast.
  - Updated `app/command.html` placeholder to mention `(/model, /mode)`.
- **Settings UI Live Swap & Auto-Capabilities (`app/src/settings.ts`, `app/src/settings.css`):**
  - Added `MODEL_KEYS` (`DESKAI_BASE_URL`, `DESKAI_API_KEY`, `DESKAI_MODEL`, `DESKAI_VISION`, `DESKAI_TOOL_MODE`) to `LIVE_KEYS` so editing model settings saves via `settings_save` and sends `set_model_live` without calling `agent_restart`.
  - Updated `endpoint_loaded` (clicking **Use** on a Saved Endpoint) to persist to `.env` via `settings_save` and activate live immediately via `set_model_live`, and synced `model_live_result` back into Settings state.
  - Added `detectedCapabilities()` and `renderProbeApplyRow()` under both Connection and per-endpoint probe results, showing an **Apply detected capabilities** button whenever `tool calling` or `vision` differs from current settings and applying `DESKAI_TOOL_MODE` (`native`/`json`) and `DESKAI_VISION` (`1`/`0`) live + persisted.
- **Tests (`agent/tests/test_live_model_switch.py`):**
  - Added 6 unit tests covering `brain.apply_model_live` + validation + `profiles.update_base_model`, `parse_model_command` + `find_endpoint`, `Agent.on_ui` `set_model_live` (direct & `endpoint_id`), and `Agent.start_command` `/model` list/switch/unknown + voice switch with zero LLM calls.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (194 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 196 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit; npm run build`: **PASS** (0 errors, Vite production bundle built in 513ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live UI smoke test against a running Tauri desktop app and real LLM endpoint (deterministic logic and TypeScript/Vite build verified).
- Note: Spotlight `/model` and voice model switches apply live in memory (`brain.client`, `settings`, `profiles._BASE_SETTINGS`); persisting Spotlight-triggered switches back to `.env` can be done from Settings or if desired later.

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 22 (Profile-Linked Endpoints, Auto-Fallback & Cloud Audio Tests)** in `docs/ROADMAP.md`.

---

## 2026-11-25 — Phase 22: Profile-Linked Endpoints, Auto-Fallback & Cloud Audio Tests

### Status
- `Done` (Profile-linked Saved Endpoints with live API-key/endpoint/model switching, automatic fallback endpoint on `ModelTimeout` / HTTP `429` / `5xx`, Cloud TTS & STT connection test probes + Settings UI, and 6 unit tests all implemented and verified.)

### Done
- **Profile → Saved Endpoint Binding (`agent/src/deskai/profiles.py`, `app/src/settings.ts`):**
  - Added `endpoint_id` to `BUILTIN_PROFILES`, `_normalize_profile()`, and `save_profile()`, and captured `api_key` in `capture_base_settings()` / `update_base_model()` so switching back to `default` restores the base `.env` API key alongside `base_url` and `model`.
  - Updated `apply_active_profile()` to resolve `endpoint_id` via `endpoints.get_endpoint_resolved()` (inheriting `base_url`, decrypted `api_key`, and `model`) and rebuild `brain.client` whenever either `base_url` or `api_key` changes.
  - Added the **Saved Endpoint** selector to the Profile Editor in Settings → General (disabling manual `base_url`/`model` fields while linked) and displayed the linked endpoint chip on profile cards.
- **Automatic Fallback Endpoint (`agent/src/deskai/config.py`, `.env.example`, `agent/src/deskai/brain.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`):**
  - Added `DESKAI_FALLBACK_ENDPOINT_ID` (`settings.fallback_endpoint_id`) in `config.py` and `.env.example`, wired into `set_model_live` and `MODEL_KEYS` (`LIVE_KEYS`) so it applies live without restarting.
  - Extracted `_think_once()` and `_retryable_reason()` in `brain.py`; `think()` now retries once on `TimeoutError`, HTTP `429`, or `5xx`, and if still failing, automatically fails over to the configured Saved Endpoint for that turn (closing the ephemeral fallback client in `finally`) while emitting a non-intrusive dock notification + caption notice.
  - Added the **Fallback endpoint** selector in Settings → Model → Capabilities.
- **Cloud TTS & STT Test Buttons (`agent/src/deskai/probe.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`):**
  - Added `probe.probe_tts()` (verifying `/audio/speech` reachability, auth, model ID, voice ID, non-empty audio, and MP3-vs-PCM/WAV mismatch) and `probe.probe_stt()` (verifying `/audio/transcriptions` reachability, auth, and model ID with a silent 0.25s 16kHz WAV).
  - Wired `probe_tts` / `tts_probe_result` and `probe_stt` / `stt_probe_result` in `bus.py` and `Agent.on_ui`, and added **Test** buttons + inline result rows in Settings → Voice (Cloud voice) and Settings → Listening (Cloud transcription).
- **Tests (`agent/tests/test_fallback_and_audio_probe.py`):**
  - Added 6 unit tests covering profile → saved endpoint binding & base `.env` restoration, `brain.think()` failover on `429` and `TimeoutError` (plus non-retryable `401` pass-through), `probe_tts`, `probe_stt`, and `Agent.on_ui` `probe_tts` / `probe_stt` / `set_model_live(fallback_endpoint_id=...)`.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (200 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 202 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit; npm run build`: **PASS** (0 errors, Vite production bundle built in 428ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live end-to-end smoke test against real Cloud TTS/STT and fallback LLM endpoints (deterministic behavior verified via unit tests).

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 23 (Smart/Vision Model Routing & Per-Model Cost Telemetry)** in `docs/ROADMAP.md`.

---

## 2026-11-25 — Phase 23: Smart/Vision Model Routing & Per-Model Cost Telemetry

### Status
- `Done` (Vision/heavy multi-step model & endpoint routing, optional per-1M token pricing on Saved Endpoints, per-model usage & estimated cost telemetry in `~/.deskai/telemetry.jsonl` + Settings → Activity, and 5 unit tests all implemented and verified.)

### Done
- **Vision / Heavy Endpoint Routing (`agent/src/deskai/config.py`, `.env.example`, `agent/src/deskai/brain.py`, `agent/src/deskai/agent.py`, `agent/src/deskai/bus.py`, `app/src/settings.ts`):**
  - Added `DESKAI_VISION_ENDPOINT_ID` (`settings.vision_endpoint_id`) in `config.py` and `.env.example`, wired into `apply_model_live` and `MODEL_KEYS` (`LIVE_KEYS`) alongside `DESKAI_VISION_MODEL`.
  - Added `_messages_have_images()`, `_resolve_route()`, `set_heavy_turn()`/`reset_heavy_turn()` (`ContextVar`), and `used_model`/`used_endpoint_id` on `Thought` in `brain.py`: turns containing `image_url` blocks or multi-step `heavy` turns (`step >= 2`) automatically route to `DESKAI_VISION_ENDPOINT_ID` (with ephemeral client cleanup) or `DESKAI_VISION_MODEL`, while simple direct-tool turns stay on the fast primary model.
  - Added the **Vision & complex tasks** selector (Saved Endpoint dropdown + optional custom `DESKAI_VISION_MODEL` input) under Settings → Model → Capabilities.
- **Per-Model Telemetry & Optional Pricing (`agent/src/deskai/endpoints.py`, `agent/src/deskai/telemetry.py`, `agent/src/deskai/agent.py`, `app/src/settings.ts`, `app/src/settings.css`):**
  - Added optional `input_cost_per_1m` and `output_cost_per_1m` fields on Saved Endpoints (`endpoints.py`) with validation and unified `_resolve_record()` usage in `get_endpoint_resolved()`.
  - Updated `telemetry.record_turn()` to record `endpoint_id` alongside `model`, and updated `telemetry.summarize_telemetry()` to compute `by_model` (turns, tokens, cache hit %, and `estimated_cost_usd`) plus `estimated_cost_usd` on `today` and `last_7_days`.
  - Added pricing inputs & cost chips to Saved Endpoints in Settings → Model, and rendered the compact **Per-model breakdown** list under Settings → Activity.
- **Tests (`agent/tests/test_routing_and_cost.py`):**
  - Added 5 unit tests covering fast vs. vision (`image_url`) vs. heavy (`heavy=True`) routing to `DESKAI_VISION_ENDPOINT_ID` and `DESKAI_VISION_MODEL`, endpoint pricing persistence/validation, per-model telemetry aggregation & cost math, and `Agent.on_ui` `set_model_live` routing updates.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (205 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 207 total, 0 failures, 0 errors).
- `cd app; npx tsc --noEmit; npm run build`: **PASS** (0 errors, Vite production bundle built in 496ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live UI smoke test against a running Tauri desktop app and real multi-endpoint routing (deterministic routing, pricing, and telemetry verified via unit tests).

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 24 (Settings UI Modularization)** in `docs/ROADMAP.md`.


---

## 2026-11-25 — Phase 24: Settings UI Modularization

### Status
- `Done` (Refactored the 3,924-line `app/src/settings.ts` monolith into 14 clean, acyclic TypeScript modules under `app/src/settings/` plus a 496-line orchestrator entry point, added live focus/caret/scroll preservation across WebSocket re-renders, and verified with Python + TypeScript unit tests, `tsc --noEmit`, and `vite build`.)

### Done
- **Shared State, Helpers & Focus/Scroll Preservation (`app/src/settings/state.ts`):**
  - Extracted all Settings TypeScript interfaces/types, constants (`DEFAULT_MODEL_PRESETS`, `CUE_CHOICES`, `LIVE_KEYS`, `MODEL_KEYS`, etc.), shared mutable `state`, DOM/formatting utilities (`esc`, `labelHtml`, `formatTime`, `formatElapsed`, `dirtyKeys`, `onlyHotkeysDirty`, `onlyLiveDirty`, `updateSavebar`, `set`), and a render callback hook (`registerRender` / `requestRender`) with zero sibling imports.
  - Added `computeFocusSelector()`, `captureFocusSnapshot()`, and `restoreFocusSnapshot()` to preserve `#content` scroll position, inner scrollable container offsets (such as `#wf-chat-log`), active element focus, and text input/textarea caret selection (`selectionStart` / `selectionEnd` / `selectionDirection`) whenever a background WebSocket event re-renders the active page.
- **WebSocket Bus & Dispatch (`app/src/settings/bus.ts`):**
  - Extracted `connect()`, `send()`, `setStatus()`, confirmation panel rendering/handling (`updateConfirmation`, `handleConfirmationClick`), all `request*` helpers, and `handleBusMessage()` into `app/src/settings/bus.ts` (importing only `./state`, using `registerApprovalsUpdater` and `registerPageEnterHandler` to avoid circular dependencies).
- **Per-Page Settings Modules (`app/src/settings/{general,appearance,model,voice,listening,privacy,workflows,memory,schedules,integrations,activity,about}.ts`):**
  - Split all 12 Settings pages into uniform `SettingsPageModule` implementations owning their page schema, `renderCustom`, `afterRender`, `onEnter`, and delegated `onInput` / `onClick` / `onChange` / `onKeydown` handlers without changing user-facing behavior or visual styling.
- **Slim Entry Orchestrator (`app/src/settings.ts`):**
  - Reduced `app/src/settings.ts` from 3,924 lines to 496 lines, registering the 12 page modules, generic field rendering (`fieldHtml`), focus/scroll-preserving `render()`, top-level event delegation, savebar Revert/Apply, and Tauri/browser-preview bootstrap.
- **Tests (`app/tests/settings.test.ts`, `agent/tests/test_settings_modularization.py`):**
  - Added 8 TypeScript unit tests in `app/tests/settings.test.ts` (bundled via `rolldown` and executed via `node --test`) covering `computeFocusSelector`, `captureFocusSnapshot`/`restoreFocusSnapshot`, `dirtyKeys`/`onlyHotkeysDirty`/`onlyLiveDirty`, `formatElapsed`/`esc`, `formatHotkeyEvent`, `detectedCapabilities`, `parseKvLines`/`formatKvLines`/`buildMcpPayload`, and `handleBusMessage` dispatch.
  - Added 4 structural & integration tests in `agent/tests/test_settings_modularization.py` verifying all 14 modules exist, `settings.ts` stays slim, dependency graph is acyclic, every custom field ID has a matching renderer, and the TypeScript unit test suite passes.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v`: **PASS** (207 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 209 total, 0 failures, 0 errors — including `test_settings_modularization.py` + `app/tests/settings.test.ts`).
- `cd app; npx tsc --noEmit`: **PASS** (0 errors).
- `cd app; npm run build`: **PASS** (Vite production bundle built cleanly in 505ms).
- Rust files were not modified (`cargo check` not required).

### Missed / Deferred
- Live manual click-through of all 12 Settings panes inside the running Tauri desktop window (all page modules, schemas, custom renderers, bus dispatch, focus/scroll preservation, and production bundle are verified by automated tests and `tsc && vite build`).

### Mistakes / Unresolved Issues
- Two existing symlink tests in `agent/tests/test_local_security.py` remain skipped on Windows without Developer Mode / symlink privilege (`WinError 1314`).

### Next Recommended Step
- Proceed to **Phase 5 (Engineering Quality & Distribution)** in `docs/ROADMAP.md` — the final remaining `Not Started` phase (`.github/workflows/ci.yml`, NSIS/WiX packaging, first-run onboarding, and Tauri updater release signing).

---

## 2026-11-27 — Planning: Second Wave (Phases 25–36)

### Status
- `Done` (planning only, no code changed)

### Done
- Added Phases 25–36 to `docs/ROADMAP.md` (tracker rows, specs, execution order). Phase 5 is marked `Superseded` and split into Phase 25 (Windows CI) and Phase 27 (first-run onboarding and installer). Phase 26 is a real-screen verification pass for the live checks deferred since Phase 12.
- Added `docs/SESSION-PROMPT.md`, a reusable prompt that starts each session on the next `Not Started` phase.

### Verification Run
- Docs only; no checks run.

### Missed / Deferred
- None.

### Mistakes / Unresolved Issues
- `AGENTS.md`, `CLAUDE.md` and `docs/ARCHITECTURE.md` are still untracked in git and should be committed.

### Next Recommended Step
- Phase 25 (Windows CI), started with `docs/SESSION-PROMPT.md`.

---

## 2026-11-27 — Phase 25: Windows CI

### Status
- `Partial` (CI workflow, frontend `npm test` runner, and docs are complete and all local checks pass; awaiting user OK to push and observe the workflow pass on GitHub Actions.)

### Done
- **GitHub Actions Windows CI (`.github/workflows/ci.yml`):**
  - Added `CI` workflow triggered on `push` and `pull_request` to `main` with `concurrency` cancellation and `DESKAI_CI=1`.
  - Configured three `windows-latest` (`pwsh`) jobs with caching for `uv` (`agent/uv.lock`), `npm` (`app/package-lock.json`), and `cargo` (`app/src-tauri`):
    - `python`: sets up Node 22 + `uv`, runs `npm ci --prefix app`, `uv sync --project agent --locked`, and `uv run --project agent python -m unittest discover -s agent/tests -v`.
    - `frontend`: runs `npm ci`, `npx tsc --noEmit`, `npm run build`, `npm test` in `app/`, and `node --check extension/background.js extension/content.js`.
    - `rust`: runs `cargo check --manifest-path app/src-tauri/Cargo.toml` and `cargo test --manifest-path app/src-tauri/Cargo.toml --lib`.
- **Frontend Test Runner (`app/scripts/run-tests.mjs`, `app/package.json`):**
  - Added `app/scripts/run-tests.mjs` and `"test": "node scripts/run-tests.mjs"` in `app/package.json` to bundle `app/tests/settings.test.ts` with `rolldown` into a temp directory (with `{"type":"module"}`) and execute `node --test`, fixing the `ERR_MODULE_NOT_FOUND` failure from running `node --experimental-strip-types --test tests/settings.test.ts` directly on extensionless TS imports.
- **Docs (`AGENTS.md`, `docs/ARCHITECTURE.md` §12, `docs/ROADMAP.md`):**
  - Updated `AGENTS.md` and `docs/ARCHITECTURE.md` §12 to use `npm test` and documented the CI workflow and `DESKAI_CI=1` behavior.

### Verification Run
- `uv run --project agent python -m unittest discover -s agent/tests -v` (with `DESKAI_CI=1`): **PASS** (207 passed, 2 skipped due to Windows symlink privilege `WinError 1314`, 209 total).
- `cd app; npx tsc --noEmit; npm run build; npm test`: **PASS** (0 TS errors, Vite build succeeded, 8/8 Settings TS tests passed).
- `cargo check --manifest-path app/src-tauri/Cargo.toml` & `cargo test --manifest-path app/src-tauri/Cargo.toml --lib`: **PASS** (7/7 Rust lib tests passed).
- `node --check extension/background.js extension/content.js`: **PASS**.

### Missed / Deferred
- Pushing a branch to GitHub and observing the `CI` workflow pass on `windows-latest` runners (requires user OK to commit and push).
- **Tests that skip in CI:** `test_local_security.py` skips 2 symlink tests on Windows without Developer Mode / symlink privilege (`WinError 1314`). All microphone, display, COM/UIA, and network model tests are mocked and run without skips.

### Mistakes / Unresolved Issues
- `docs/ROADMAP.md`, `AGENTS.md`, and `docs/ARCHITECTURE.md` §12 previously listed `node --experimental-strip-types --test tests/settings.test.ts`, which fails directly due to extensionless imports; replaced with `npm test` (`app/scripts/run-tests.mjs`).
- `AGENTS.md`, `CLAUDE.md`, and `docs/ARCHITECTURE.md` remain untracked from earlier sessions alongside the new Phase 25 files until committed.

### Next Recommended Step
- Commit and push to verify `.github/workflows/ci.yml` on GitHub Actions (marking Phase 25 `Done` once green), or proceed to **Phase 26 (Real-Screen Verification Pass)** with the user at the machine.
