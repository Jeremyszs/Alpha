# Alpha (Deskai) — Agent Operating Guide

> **Read this file and `docs/ARCHITECTURE.md` before making changes to this repository.**
> For active phase tracking and session handoffs, also read `docs/ROADMAP.md` and the latest entry in `docs/HANDOFF.md`. For visual/UI tokens and behavior, read `DESIGN.md`.

---

## Mandatory Documentation Maintenance Rule

**EVERY agent that modifies this application MUST update the documentation as part of the same task — never leave docs stale.**

Before finishing any change that adds, modifies, renames, or removes behavior, code structure, routes, tools, commands, events, or configuration, you **MUST** update the corresponding sections in:

| What you changed | Documentation you MUST update |
|---|---|
| Added/changed/removed a Python agent module or core function | `docs/ARCHITECTURE.md` (§4 Core Modules or §5 Audio Subsystem) |
| Added/changed/removed an agent tool (`@tool(...)`), rung, group, risk check, or routing regex | `docs/ARCHITECTURE.md` (§6 Tool Registry & Dynamic Routing) |
| Added/changed/removed a UI ↔ Agent WebSocket message (`bus.py` / `agent.py:on_ui`) | `docs/ARCHITECTURE.md` (§7.1 UI Bus WebSocket Protocol) and `bus.py` module docstring |
| Added/changed/removed a Chrome Bridge RPC/event or extension behavior | `docs/ARCHITECTURE.md` (§7.2 Chrome Bridge & §9 Chrome Extension) |
| Added/changed/removed a Tauri Rust command (`#[tauri::command]`), event, or window | `docs/ARCHITECTURE.md` (§8 Tauri v2 Desktop App) |
| Added/changed/removed a frontend module, Settings page, or `LIVE_KEYS` entry | `docs/ARCHITECTURE.md` (§8.5–§8.6 Frontend & Settings UI) |
| Added/changed/removed a `DESKAI_*` env var or `~/.deskai/` data file | `docs/ARCHITECTURE.md` (§2 Storage & §10 Environment Variables) + `.env.example` |
| Changed visual design, dock geometry, animations, or themes | `DESIGN.md` and `docs/ARCHITECTURE.md` (§8) |
| Completed or progressed a roadmap phase / session | `docs/ROADMAP.md` (status table) and `docs/HANDOFF.md` (append dated entry) |
| Changed test commands, architecture boundaries, or cross-cutting guardrails | `AGENTS.md` (this file) and `docs/ARCHITECTURE.md` |

**Verification requirement:** Treat documentation drift as an incomplete task. Before reporting completion to the user, verify that every new/edited route, tool, Tauri command, event, env var, and file path is accurately reflected in `docs/ARCHITECTURE.md` (and `AGENTS.md` if top-level rules or layout changed).

---

## What This App Is

**Alpha** (repo/package name: **Deskai**) is a voice-controlled Windows desktop agent built from three cooperating components:

1. **Python Agent (`agent/`)** — Sidecar process (`uv run --project agent --extra gpu deskai`). Owns voice I/O (local `faster-whisper` STT + `piper`/`SAPI` TTS + optional OpenAI-compatible cloud STT/TTS + adaptive barge-in + synthesized earcons), OpenAI-compatible LLM brain (`brain.py`), 68 built-in tools + dynamic MCP tools, safety/confirmation gates, adaptive workflows, personal memory, cron/timer scheduler, local-only window watcher, DPAPI/CLI secret vault, background process registry, multi-profile switching, saved endpoints, and usage/latency telemetry.
2. **Tauri v2 Desktop Shell & UI (`app/`)** — Rust shell (`app/src-tauri/`) + vanilla TypeScript/HTML/CSS Vite multi-page app (`app/src/`). Manages four window types: click-through non-activating per-monitor **Overlay** (`index.html`, hosting the OpenBot-style morphing edge dock, plush mascot, status panel, result shelf, ghost cursor, edge glow, "Show me" marks, and paint-splash launch animation), **Settings** (`settings.html`, 12 modular pages), Spotlight **Quick Command Bar** (`command.html`), and floating **Mini Chat** (`chat.html`). Owns the system tray, global Win32 `RegisterHotKey` bindings, `WM_DISPLAYCHANGE` monitor hot-plug reconciliation, `.env` persistence, auto-updater, and Python sidecar lifecycle (bound via Win32 Job Object).
3. **Chrome MV3 Extension (`extension/`)** — **Alpha Bridge** (fixed extension ID `kmnondacoaocpjcbppnbahjhkamdmida`). Auto-pairs via per-user Chrome Native Messaging host (`com.deskai.bridge`, `agent/src/deskai/native_host.py`), authenticates with mutual HMAC-SHA256 over `ws://127.0.0.1:8766/`, enforces inspect-ticket-act DOM fingerprinting, detects CAPTCHA/2FA/login challenges, and injects the Shadow DOM Web Workflow Teach Bar during recording.

---

## Quick Map

- **Full technical reference (routes, tools, functions, IPC, events, env vars, data files):** `docs/ARCHITECTURE.md`
- **Visual design tokens, dock physics, themes, launch animation:** `DESIGN.md`
- **Product scope & principles:** `PRODUCT.md`
- **Engineering phases & remaining work:** `docs/ROADMAP.md`
- **Session-by-session handoff history:** `docs/HANDOFF.md`
- **Environment variable template:** `.env.example`
- **MCP server config template:** `mcp.example.json`

### Key Entrypoints

- Agent CLI / loop: `agent/src/deskai/__main__.py` → `agent/src/deskai/agent.py` (`Agent.run`)
- Agent WebSocket bus: `agent/src/deskai/bus.py` (`Bus`, port `48765`) + `agent/src/deskai/agent.py` (`Agent.on_ui`)
- LLM provider layer (sole file touching `openai` chat completions): `agent/src/deskai/brain.py`
- System prompt (strictly static-to-dynamic for prompt caching): `agent/src/deskai/prompt.py`
- Tool registry & dynamic subsetting: `agent/src/deskai/tools/base.py` (`REGISTRY`, `select_tools`, `COM_POOL`)
- Chrome bridge server & tools: `agent/src/deskai/tools/browser.py` (port `8766`) + `agent/src/deskai/native_host.py`
- Tauri Rust shell & IPC commands: `app/src-tauri/src/lib.rs`, `win.rs`, `hotkeys.rs`
- Overlay dock UI: `app/index.html` → `app/src/main.ts`
- Modular Settings UI: `app/settings.html` → `app/src/settings.ts` + `app/src/settings/*.ts`
- Quick Command Bar: `app/command.html` → `app/src/command.ts`
- Floating Mini Chat: `app/chat.html` → `app/src/chat.ts`
- Chrome Extension: `extension/manifest.json`, `extension/background.js`, `extension/content.js`

---

## Cross-Cutting Guardrails (Do Not Violate)

1. **Overlay never steals focus or blocks unrelated clicks:** Overlay windows (`overlay`, `overlay-*`) use `WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST`. Click-through (`WS_EX_TRANSPARENT | WS_EX_LAYERED`) is toggled in `app/src-tauri/src/win.rs` (`set_click_through`) ONLY when the cursor enters rects reported via `dock_regions` (never use tao's `set_ignore_cursor_events` at runtime on Windows). Interactive text input belongs in `settings.html`, `command.html`, or `chat.html`.
2. **Enforce safety in Python, never prompt-only:** Every destructive, external, or irreversible tool must declare `Tool.risk` or call `agent.confirm(...)`. File operations must enforce `safety.ensure_allowed`, `safety.readable_text_path`, `safety.is_private_part`, `safety.protect_approvals`, and `safety.has_risky_extension`.
3. **Wrap all untrusted data:** Content from web pages, files, clipboard, window titles, UIA trees, screenshots, skills, app guides, memory, workflows, and MCP tools must return `Result(..., untrusted=True)` or be escaped with `escape_untrusted(...)` inside `<untrusted>...</untrusted>`.
4. **Never leak secrets to LLMs, logs, or UI:** Outbound tool output and log records pass through `safety.redact_secrets(...)` and `SecretRedactingFilter`. Vault credentials (`vault.py`, `tools/vault.py`) are resolved and injected locally only; saved endpoint API keys (`endpoints.py`) are encrypted via Windows DPAPI and masked in list payloads.
5. **COM apartment thread discipline:** All `pywinauto` UI Automation, `pycaw`, and `WMI` calls must execute on `COM_POOL` (`com_thread=True` in `tools/base.py`, or `COM_POOL.submit(...)`).
6. **Prompt-cache stability:** Keep `prompt.build()` strictly ordered from static to dynamic (`BASE` → `Environment` → `Personal memory` → `App guides` → `Saved skills` → `Saved workflows` → `Relevant guides` → `Context` at the very end). Keep `select_tools()` output deterministically sorted (`core` first, then `(group, name)`).
7. **Live settings vs. restart settings:** Keys in `LIVE_KEYS` (`app/src/settings/state.ts`) apply immediately without restarting the Python sidecar (`settings_save` + WS message or `ui-settings-changed` event). If you add a new live-applied key, update `LIVE_KEYS`, `lib.rs` (if UI-broadcast), `ui-prefs.ts` (if visual), and `agent.py:on_ui` (if agent-side).
8. **Browser guardrails:** Never bypass CAPTCHAs, 2FA/OTP prompts, or password login walls; `detect_challenge` pauses cleanly and notifies the user. Keep `extension/background.js` single-use inspect tickets and DOM fingerprinting intact.
9. **Reduced motion & visual language:** Respect `prefers-reduced-motion` across all animations/springs/mascot/intro. Use Lucide icons via `app/src/icons.ts` and follow `DESIGN.md`.

---

## Development & Verification Commands

### Running Locally
```powershell
# Full app (Tauri overlay + auto-spawned Python agent)
cd app; npx tauri dev

# Agent standalone (voice + hotkeys)
uv run --project agent --extra gpu deskai

# Agent text REPL (no mic/hotkeys, good for prompt/tool testing)
uv run --project agent deskai --text

# Tauri overlay against a manually started agent
$env:DESKAI_NO_AGENT="1"; cd app; npx tauri dev

# Diagnostics CLIs
uv run --project agent deskai-probe
uv run --project agent deskai-mics
```

### Required Checks Before Finishing Changes
```powershell
# 1. Python agent unit tests (pytest is NOT installed; use stdlib unittest)
uv run --project agent python -m unittest discover -s agent/tests -v

# 2. Frontend TypeScript typecheck, production build, and Settings unit tests
cd app; npx tsc --noEmit; npm run build; node --experimental-strip-types --test tests/settings.test.ts

# 3. Rust shell checks & unit tests (required whenever app/src-tauri/** changes)
cargo check --manifest-path app/src-tauri/Cargo.toml
cargo test --manifest-path app/src-tauri/Cargo.toml --lib

# 4. Chrome extension syntax check (required whenever extension/** changes)
node --check extension/background.js extension/content.js
```
*(Note: On Windows without Developer Mode / symlink privilege, 2 symlink tests in `agent/tests/test_local_security.py` skip with `WinError 1314`; all other tests must pass.)*
