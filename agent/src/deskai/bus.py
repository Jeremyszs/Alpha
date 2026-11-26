"""Local WebSocket bridge to the Tauri overlay.

Agent -> UI messages (JSON):
  {"type": "state", "state": "idle|listening|working|confirm|speaking", "text": str}
  {"type": "level", "value": 0..1}           mic level while listening
  {"type": "caption", "text": str, "streaming": bool, "final": bool}
                                             spoken/streamed reply, shown as a live subtitle
  {"type": "ghost", "x": int, "y": int}      physical screen px of the next click; x=-1 hides it
  {"type": "glow", "on": bool}               agent is driving the machine
  {"type": "marks", "items": [{x, y, w, h, label, note, tone}]}
                                             rings drawn on screen, physical px; [] clears them
  {"type": "progress", "step": int, "total": int, "label": str}
                                             step progress shown inside the working island; total=0 clears it
  {"type": "history", "items": [dict]}       recent completed commands for Settings -> Activity
  {"type": "undo_result", "id": str, "ok": bool, "message": str}
                                             result of a one-click Undo request
  {"type": "recording", "active": bool, "events": int, "status": str}
                                             workflow demonstration recorder indicator
  {"type": "workflows", "items": [dict]}     saved adaptive workflows for Settings -> Workflows
  {"type": "workflow_draft", "draft": dict}  distilled workflow draft awaiting user name/save
  {"type": "workflow_result", "ok": bool, "action": str, "message": str}
                                             result of a Settings workflow CRUD/run action
  {"type": "workflow_chat_reply", "id": str, "role": "assistant", "text": str, "tools": [str], "ok": bool}
                                             reply from the scoped Workflow Assistant chat
  {"type": "memory", "items": [dict]}        saved personal memories for Settings -> Memory
  {"type": "memory_result", "ok": bool, "action": str, "message": str}
                                             result of a Settings memory save/delete action
  {"type": "notification", "title": str, "body": str, "kind": str}
                                             non-focus-stealing Dynamic Island notification (reminders, schedules)
  {"type": "schedules", "items": [dict]}     active timers and recurring schedules for Settings -> Schedules
  {"type": "schedule_result", "ok": bool, "action": str, "message": str}
                                             result of a Settings schedule toggle/delete action
  {"type": "confirm", "id": str, "question": str, "always_target": str}
                                              empty question clears the pending confirmation
  {"type": "approvals", "items": [dict], "error": str?, "confirm_id": str?}
  {"type": "shelf_item", "id": str, "title": str, "body": str, "kind": str, "undo_id": str?}
  {"type": "watching", "active": bool, "count": int, "label": str, "mode": str}
                                             live background window watcher indicator
  {"type": "providers", "presets": [dict], "local": [dict]}
                                             model presets and detected local Ollama / LM Studio servers
  {"type": "models", "ok": bool, "base_url": str, "models": [str], "error": str}
                                             available model IDs fetched from /v1/models
  {"type": "endpoints", "items": [dict]}     saved custom endpoints (id, name, base_url, model, has_api_key, api_key_masked)
  {"type": "endpoint_result", "ok": bool, "action": str, "id": str?, "message": str}
                                             result of a saved endpoint save/delete/use action
  {"type": "endpoint_loaded", "ok": bool, "endpoint": dict}
                                             resolved saved endpoint (including api_key) loaded into Settings form
  {"type": "model_live_result", "ok": bool, "base_url": str, "model": str, "vision": bool, "tool_mode": str, "endpoint_id": str?, "endpoint_name": str?, "message": str}
                                             result of a live model/endpoint/capability hot-swap
  {"type": "probe_result", "results": dict, "endpoint_id": str?, "base_url": str?, "model": str?}
                                             connection & model ID test results (model, streaming, tool calling, vision)
  {"type": "tts_probe_result", "ok": bool, "detail": str, "base_url": str, "model": str, "voice": str}
                                             cloud TTS /audio/speech connection test result
  {"type": "stt_probe_result", "ok": bool, "detail": str, "base_url": str, "model": str}
                                             cloud STT /audio/transcriptions connection test result
  {"type": "telemetry", "summary": dict}     aggregated token usage, cache hit %, and voice latency summary
  {"type": "diagnostics_result", "ok": bool, "path": str?, "filename": str?, "bytes_b64": str?, "message": str}
                                             result of scrubbed diagnostics zip export
  {"type": "backup_export_result", "ok": bool, "path": str?, "filename": str?, "counts": dict?, "bytes_b64": str?, "message": str}
                                             result of portable backup export
  {"type": "backup_import_result", "ok": bool, "restored": dict?, "warnings": [str]?, "message": str}
                                             result of portable backup restore
  {"type": "mcp_servers", "items": [dict]}   configured MCP servers with live status & discovered tools
  {"type": "mcp_result", "ok": bool, "action": str, "name": str?, "message": str}
                                             result of an MCP server CRUD/toggle/safe-flag/reload action
  {"type": "mcp_probe_result", "ok": bool, "name": str, "status": str, "error": str, "tools": [dict], "tool_count": int}
                                             live connection test & tool discovery result for an MCP server
  {"type": "queue", "count": int, "items": [{"id": str, "text": str}]}
                                             pending FIFO command queue while Deskai is busy
  {"type": "vault_status", "providers": [dict], "entries": [dict]}
                                             connected password-manager CLIs and local DPAPI vault metadata (no secrets)
  {"type": "vault_result", "ok": bool, "action": str, "message": str}
                                             result of a Settings vault provider toggle or local entry CRUD action
  {"type": "processes", "items": [dict]}     running and recent background shell, watcher, and scheduled workflow processes
  {"type": "process_result", "ok": bool, "id": str, "action": str, "message": str}
                                             result of a Stop/Kill or Clear finished background process action
  {"type": "profiles", "active": str, "active_name": str, "items": [dict]}
                                             configured assistant profiles / modes and the active profile
  {"type": "profile_result", "ok": bool, "action": str, "message": str}
                                             result of a profile switch/save/delete action

UI -> agent messages:
  {"type": "panic"}                          stop everything
  {"type": "clear_queue"}                    cancel all queued commands without stopping the active task
  {"type": "set_session_prefs", "busy_mode": str?, "context_limit": int?}
                                             apply busy mode / context budget live without restart
  {"type": "confirm_reply", "id": str, "decision": "yes|no|always"}
  {"type": "get_approvals"} | {"type": "revoke_approval", "id": str} | {"type": "revoke_all_approvals"}
  {"type": "command", "text": str}           typed command (tray / Spotlight / dev)
  {"type": "detect_providers"}               probe local Ollama / LM Studio and return presets
  {"type": "list_models", "base_url": str?, "api_key": str?}
                                             fetch live model list from /v1/models
  {"type": "probe", "endpoint_id": str?, "base_url": str?, "api_key": str?, "model": str?}
                                             test endpoint, API key, and model ID (model, streaming, tool calling, vision)
  {"type": "probe_tts", "base_url": str?, "api_key": str?, "model": str?, "voice": str?, "format": str?}
                                             test Cloud TTS /audio/speech endpoint, key, model, and voice
  {"type": "probe_stt", "base_url": str?, "api_key": str?, "model": str?}
                                             test Cloud STT /audio/transcriptions endpoint, key, and model
  {"type": "get_endpoints"}                  request saved custom endpoints
  {"type": "save_endpoint", "old_id": str?, "endpoint": dict}
                                             create or update a saved custom endpoint in ~/.deskai/endpoints.json
  {"type": "delete_endpoint", "id": str}     delete a saved custom endpoint
  {"type": "use_endpoint", "id": str}        resolve a saved custom endpoint into Settings connection fields
  {"type": "set_model_live", "endpoint_id": str?, "base_url": str?, "api_key": str?, "model": str?, "vision": bool?, "tool_mode": str?, "fallback_endpoint_id": str?, "vision_endpoint_id": str?, "vision_model": str?}
                                             apply model, endpoint, and capability settings live without restart
  {"type": "preview_cue", "cue": str?, "volume": float?, "mode": str?}
                                             preview a sound cue from Settings
  {"type": "set_sound_cues", "mode": str?, "volume": float?}
                                             apply sound cue mode/volume live without restart
  {"type": "get_history"}                    request recent Activity history
  {"type": "get_telemetry"}                  request aggregated usage & latency telemetry summary
  {"type": "export_diagnostics"}             build scrubbed diagnostics zip (logs + redacted config + probe)
  {"type": "export_backup"}                  build portable backup zip of workflows/memory/schedules/approvals
  {"type": "import_backup", "data_b64": str?, "bundle": dict?}
                                             restore workflows/memory/schedules/approvals from a backup zip/JSON
  {"type": "undo", "id": str}                trigger one-click Undo by undo_id (or latest if empty)
  {"type": "get_workflows"}                  request saved workflows + recorder status
  {"type": "workflow_record_start"}          start demonstration recording from Settings
  {"type": "workflow_record_stop"}           stop demonstration recording and distill draft
  {"type": "workflow_save", "workflow": dict, "old_slug": str?}
                                             create/update/rename a workflow from Settings
  {"type": "workflow_delete", "slug": str}   delete a workflow from Settings
  {"type": "workflow_run", "slug": str, "params": dict?}
                                             run a saved workflow adaptively via the agent loop
  {"type": "workflow_chat", "text": str, "reset": bool?}
                                             scoped Workflow Assistant text chat message
  {"type": "get_memory"}                     request saved personal memories
  {"type": "save_memory", "id": str?, "key": str, "value": str, "category": str?}
                                             create or update a personal memory entry from Settings
  {"type": "delete_memory", "id": str}       delete a personal memory entry from Settings
  {"type": "get_schedules"}                  request active timers and recurring schedules
  {"type": "toggle_schedule", "id": str, "enabled": bool?}
                                             enable/disable a schedule from Settings
  {"type": "delete_schedule", "id": str}     cancel/delete a schedule from Settings
  {"type": "get_mcp_servers"}                request configured MCP servers, status & discovered tools
  {"type": "mcp_save_server", "name": str, "old_name": str?, "server": dict}
                                             create, update, or rename an MCP server in mcp.json and reload
  {"type": "mcp_delete_server", "name": str} delete an MCP server from mcp.json and reload
  {"type": "mcp_toggle_server", "name": str, "enabled": bool}
                                             enable or disable an MCP server in mcp.json and reload
  {"type": "mcp_set_tool_safe", "server": str, "tool": str, "safe": bool}
                                             toggle per-tool confirmation requirement in mcp.json
  {"type": "mcp_probe", "name": str?, "server": dict?}
                                             test connection and discover tools for a saved or draft MCP server
  {"type": "mcp_reload"}                     reconnect all enabled MCP servers from mcp.json
  {"type": "get_vault"}                      request detected vault providers and local DPAPI entry metadata
  {"type": "vault_toggle_provider", "provider": str, "enabled": bool}
                                             enable or disable a secret vault provider
  {"type": "vault_save_entry", "name": str, "secret": str, "username": str?, "url": str?}
                                             encrypt and save an entry into the local Windows DPAPI vault
  {"type": "vault_delete_entry", "name": str}
                                             delete an entry from the local Windows DPAPI vault
  {"type": "get_processes"}                  request unified background process list
  {"type": "stop_process", "id": str}        stop/kill a running background process by id
  {"type": "clear_processes"}                clear completed/stopped/failed processes from the list
  {"type": "get_profiles"}                   request configured profiles and active profile
  {"type": "switch_profile", "id": str}      switch active profile live (persisted across restarts)
  {"type": "save_profile", "profile": dict, "old_id": str?}
                                             create or update a profile in ~/.deskai/profiles.json
  {"type": "delete_profile", "id": str}      delete a custom profile from ~/.deskai/profiles.json

Only clients that know the token can connect, and browser origins are refused,
so a web page cannot drive the agent through localhost.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qs, urlparse

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from .config import DATA_DIR, settings

log = logging.getLogger("deskai.bus")

ALLOWED_ORIGINS = {None, "http://tauri.localhost", "https://tauri.localhost", "tauri://localhost",
                   "http://localhost:1420"}


class Bus:
    def __init__(self) -> None:
        self.clients: set[ServerConnection] = set()
        self.token = settings.ws_token or secrets.token_urlsafe(24)
        self.on_message: Callable[[dict[str, Any]], Awaitable[None]] | None = None
        self._last_state: dict[str, Any] = {"type": "state", "state": "idle", "text": ""}
        self._last_recording: dict[str, Any] = {"type": "recording", "active": False, "events": 0, "status": ""}
        self._last_watching: dict[str, Any] = {"type": "watching", "active": False, "count": 0, "label": "", "mode": ""}
        self._last_extension: dict[str, Any] = {"type": "extension", "connected": False}
        self._last_confirm: dict[str, Any] = {"type": "confirm", "id": "", "question": "", "always_target": ""}
        self._last_queue: dict[str, Any] = {"type": "queue", "count": 0, "items": []}
        self._last_profiles: dict[str, Any] = {"type": "profiles", "active": "default", "active_name": "Default", "items": []}
        self._tasks: set[asyncio.Task[Any]] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def _track(self, coro: Awaitable[Any]) -> asyncio.Task[Any]:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # -- outbound ---------------------------------------------------------
    def emit(self, type_: str, **payload: Any) -> None:
        """Fire-and-forget broadcast. Safe to call from any thread."""
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not loop:
            try:
                loop.call_soon_threadsafe(lambda: self.emit(type_, **payload))
            except RuntimeError:
                pass
            return
        msg = {"type": type_, **payload}
        if type_ == "state":
            self._last_state = msg
        elif type_ == "recording":
            self._last_recording = msg
        elif type_ == "watching":
            self._last_watching = msg
        elif type_ == "extension":
            self._last_extension = msg
        elif type_ == "confirm":
            self._last_confirm = msg
        elif type_ == "queue":
            self._last_queue = msg
        elif type_ == "profiles":
            self._last_profiles = msg
        if not self.clients:
            return
        data = json.dumps(msg)
        for ws in list(self.clients):
            self._track(self._send(ws, data))

    async def _send(self, ws: ServerConnection, data: str) -> None:
        try:
            await ws.send(data)
        except Exception:
            self.clients.discard(ws)

    def state(self, state: str, text: str = "") -> None:
        self.emit("state", state=state, text=text)

    def caption(self, text: str, *, streaming: bool = False, final: bool = False) -> None:
        self.emit("caption", text=text, streaming=bool(streaming), final=bool(final))

    def progress(self, step: int, total: int, label: str = "") -> None:
        self.emit("progress", step=int(step), total=int(total), label=label)

    def recording(self, active: bool, *, events: int = 0, status: str = "") -> None:
        self.emit("recording", active=bool(active), events=int(events), status=status)

    def notification(self, title: str, body: str = "", *, kind: str = "reminder") -> None:
        self.emit("notification", title=title, body=body, kind=kind)

    def shelf_item(self, title: str, body: str, *, kind: str, undo_id: str | None = None) -> None:
        payload = {"undo_id": undo_id} if undo_id else {}
        self.emit("shelf_item", id=secrets.token_hex(16), title=title, body=body, kind=kind, **payload)

    def watching(self, active: bool, *, count: int = 0, label: str = "", mode: str = "") -> None:
        self.emit("watching", active=bool(active), count=int(count), label=label, mode=mode)

    def queue(self, items: list[dict[str, Any]]) -> None:
        compact = [{"id": str(it.get("id") or ""), "text": str(it.get("text") or "")[:120]} for it in items]
        self.emit("queue", count=len(compact), items=compact)

    def profiles(self, active: str, active_name: str, items: list[dict[str, Any]]) -> None:
        self.emit("profiles", active=active, active_name=active_name, items=items)

    # -- server -----------------------------------------------------------
    def _check(self, conn: ServerConnection, request: Request) -> Response | None:
        origin = request.headers.get("Origin")
        token = parse_qs(urlparse(request.path).query).get("token", [""])[0]
        if origin not in ALLOWED_ORIGINS or not secrets.compare_digest(token, self.token):
            log.warning("refused ws client origin=%s", origin)
            return Response(403, "Forbidden", Headers(), b"forbidden\n")
        return None

    async def _dispatch_message(self, msg: dict[str, Any]) -> None:
        try:
            if self.on_message:
                await self.on_message(msg)
        except Exception:  # noqa: BLE001
            log.exception("ui message handler failed for type=%s", msg.get("type"))

    async def _handler(self, ws: ServerConnection) -> None:
        self.clients.add(ws)
        await self._send(ws, json.dumps(self._last_state))
        await self._send(ws, json.dumps(self._last_extension))
        if self._last_confirm["id"]:
            await self._send(ws, json.dumps(self._last_confirm))
        if self._last_recording.get("active"):
            await self._send(ws, json.dumps(self._last_recording))
        if self._last_watching.get("active"):
            await self._send(ws, json.dumps(self._last_watching))
        if self._last_queue.get("count", 0) > 0:
            await self._send(ws, json.dumps(self._last_queue))
        if self._last_profiles.get("items"):
            await self._send(ws, json.dumps(self._last_profiles))
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if self.on_message:
                    if msg.get("type") == "panic":
                        await self._dispatch_message(msg)
                    else:
                        self._track(self._dispatch_message(msg))
        finally:
            self.clients.discard(ws)

    async def serve(self) -> None:
        self.loop = asyncio.get_running_loop()
        (DATA_DIR / "ws.json").write_text(json.dumps({
            "url": f"ws://{settings.ws_host}:{settings.ws_port}/?token={self.token}",
        }))
        async with serve(self._handler, settings.ws_host, settings.ws_port,
                         process_request=self._check):
            log.info("ui bridge on ws://%s:%s", settings.ws_host, settings.ws_port)
            await asyncio.Future()


bus = Bus()
