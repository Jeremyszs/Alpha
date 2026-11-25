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
  {"type": "watching", "active": bool, "count": int, "label": str, "mode": str}
                                             live background window watcher indicator

UI -> agent messages:
  {"type": "panic"}                          stop everything
  {"type": "command", "text": str}           typed command (tray / Spotlight / dev)
  {"type": "get_history"}                    request recent Activity history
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
        self.loop: asyncio.AbstractEventLoop | None = None

    # -- outbound ---------------------------------------------------------
    def emit(self, type_: str, **payload: Any) -> None:
        """Fire-and-forget broadcast. Safe to call from any thread."""
        loop = self.loop
        if loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not loop:
            loop.call_soon_threadsafe(lambda: self.emit(type_, **payload))
            return
        msg = {"type": type_, **payload}
        if type_ == "state":
            self._last_state = msg
        elif type_ == "recording":
            self._last_recording = msg
        elif type_ == "watching":
            self._last_watching = msg
        if not self.clients:
            return
        data = json.dumps(msg)
        for ws in list(self.clients):
            asyncio.ensure_future(self._send(ws, data))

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

    def watching(self, active: bool, *, count: int = 0, label: str = "", mode: str = "") -> None:
        self.emit("watching", active=bool(active), count=int(count), label=label, mode=mode)

    # -- server -----------------------------------------------------------
    def _check(self, conn: ServerConnection, request: Request) -> Response | None:
        origin = request.headers.get("Origin")
        token = parse_qs(urlparse(request.path).query).get("token", [""])[0]
        if origin not in ALLOWED_ORIGINS or not secrets.compare_digest(token, self.token):
            log.warning("refused ws client origin=%s", origin)
            return Response(403, "Forbidden", Headers(), b"forbidden\n")
        return None

    async def _handler(self, ws: ServerConnection) -> None:
        self.clients.add(ws)
        await self._send(ws, json.dumps(self._last_state))
        if self._last_recording.get("active"):
            await self._send(ws, json.dumps(self._last_recording))
        if self._last_watching.get("active"):
            await self._send(ws, json.dumps(self._last_watching))
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if self.on_message:
                    await self.on_message(msg)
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
