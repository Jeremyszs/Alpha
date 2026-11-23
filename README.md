# Deskai

A voice-controlled Windows desktop agent. Hold a key, say what you want ("open Chrome and search for cheap flights to Tokyo", "open my Downloads folder and extract that zip"), and it does it on your real desktop, then answers out loud.

## Setup

1. Copy `.env.example` to `.env` and fill in `DESKAI_BASE_URL`, `DESKAI_API_KEY`, `DESKAI_MODEL`.
2. Check what your endpoint supports and copy the two suggested lines into `.env`:
   ```powershell
   uv run --project agent deskai-probe
   ```
3. Start everything (overlay + agent):
   ```powershell
   cd app; npx tauri dev
   ```

First run downloads the Whisper model (~500 MB) and the Piper voice (~60 MB).

Other ways to run the agent:

```powershell
uv run --project agent --extra gpu deskai
```
```powershell
uv run --project agent deskai --text
```

The first runs the agent alone with mic and hotkeys. The second lets you type commands instead of speaking, which is handy for testing prompts. To run the overlay against an agent you started yourself, set `DESKAI_NO_AGENT=1` before `npx tauri dev`.

## Using it

| | |
|---|---|
| Hold **Right Ctrl** | talk (change with `DESKAI_PTT_KEY`) |
| Say the wake word | hands-free, if `DESKAI_WAKE_WORD` is set |
| **Esc Esc** | panic: stops actions and speech at once |
| Just start talking while it answers | it stops and listens (no key needed; turn off or tune in Settings → General → Interrupting) |
| "stop" / "undo" | handled instantly, no model call |
| Click the tray icon | opens Settings (also opens by itself on first run, or with `DESKAI_OPEN_SETTINGS=1`) |
| Right-click the tray icon | stop, restart assistant, open logs, quit |

Risky actions (delete, overwrite, shell commands, "buy"/"send"/"submit" clicks, MCP tools you haven't marked safe) ask first. Answer "yes" or "no" out loud; silence means no.

Treat model output as untrusted: review what Deskai is about to do before approving it. Confirmations and file restrictions reduce risk; they are not a sandbox.

## How it works

```
hotkey/wake word → faster-whisper → brain.think() → tool executor → Piper (sentence by sentence)
                                         ↑______________ results ______________|
```

- Speech in and out are local by default (Whisper on the GPU, Piper). Set `DESKAI_STT_*` or `DESKAI_TTS_*` in `.env` to use any OpenAI-compatible cloud transcription or voice endpoint instead; if it fails, Deskai drops back to the local engine on its own.
- `agent/src/deskai/brain.py` is the only file that knows about the model provider. Native tool calling, or JSON actions parsed from text (`DESKAI_TOOL_MODE=json`).
- Control ladder, cheapest first: direct tools (`tools/system.py`, `tools/browser.py`) → keyboard (`tools/desktop.py`) → UI Automation (`tools/uia.py`) → vision (`tools/vision.py`).
- Chrome: in `chrome://extensions`, turn on Developer mode and load `extension/`. When Deskai runs, it registers a per-user Chrome Native Messaging host (`com.deskai.bridge`) pinned to the extension's fixed ID and automatically exchanges a local HMAC secret — no manual pairing or per-tab icon click is required. Deskai still asks before clicking, typing, or closing a tab through the bridge. Without the extension loaded, browser tools can open a URL in the default browser but cannot act in existing tabs.
- App guides: `agent/adapters/<app>.md`, one per app (shortcuts, quirks). The agent can write new ones.
- Skills: `agent/skills/<name>.json`, tool-call macros the agent saves after solving something the slow way. Each step still goes through the confirmation checks.
- MCP: copy `mcp.example.json` to `mcp.json` to add existing MCP servers as tools.
- Safety: file changes only inside `DESKAI_ALLOWLIST` (default: your Desktop, Documents, Downloads, Pictures, Music, Videos). Deletes go to `~/.deskai/trash` and can be undone. Page, file and screen content is wrapped as untrusted data in the prompt. The overlay's WebSocket needs a per-launch token and refuses browser origins.

The overlay (`app/`) is one transparent, click-through, never-activating window over the primary monitor: the pill, captions, ghost cursor and edge glow. It hides for true fullscreen apps and shrinks when a window sits behind it. Design notes are in `DESIGN.md`; product notes are in `PRODUCT.md`.

Logs and data: `%USERPROFILE%\.deskai` (deskai.log, trash, voices).
