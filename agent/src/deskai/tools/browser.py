"""Chrome control in the user's own, already-open Chrome.

Preferred path: the Deskai Bridge extension (Deskai/extension) connects to
ws://127.0.0.1:8766 and runs commands in the user's real tabs: open, read,
click, type, tabs, back/forward. Without it, Deskai still uses the open Chrome
window through the keyboard (address bar, tab shortcuts); reading and clicking
inside pages then falls back to screenshots.

Deskai never starts a separate Chrome. If no Chrome window is open, a URL opens
in the default browser.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import time
from urllib.parse import quote_plus

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from ..bus import bus
from ..config import settings
from .base import Result, S, tool

log = logging.getLogger("deskai.browser")

NO_EXTENSION = ("Reading and clicking inside pages needs the Deskai Bridge extension in Chrome "
                "(Settings > Privacy & Safety shows how to add it). For now, use screenshot and "
                "vision_click, or press_keys with window='chrome'.")


# ---------------------------------------------------------------- extension bridge

class Bridge:
    def __init__(self) -> None:
        self.ws: ServerConnection | None = None
        self.pending: dict[int, asyncio.Future] = {}
        self.ids = itertools.count(1)

    @property
    def connected(self) -> bool:
        return self.ws is not None

    def _check(self, conn: ServerConnection, request: Request) -> Response | None:
        # only a Chrome extension can send this Origin; web pages cannot fake it
        origin = request.headers.get("Origin") or ""
        if not origin.startswith("chrome-extension://"):
            return Response(403, "Forbidden", Headers(), b"forbidden\n")
        return None

    async def _handler(self, ws: ServerConnection) -> None:
        self.ws = ws
        log.info("Chrome extension connected")
        bus.emit("extension", connected=True)
        keepalive = asyncio.create_task(self._keepalive(ws))
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                fut = self.pending.pop(msg.get("id"), None)
                if fut and not fut.done():
                    fut.set_result(msg)
        finally:
            keepalive.cancel()
            if self.ws is ws:
                self.ws = None
                log.info("Chrome extension disconnected")
                bus.emit("extension", connected=False)

    async def _keepalive(self, ws: ServerConnection) -> None:
        # Chrome stops idle extension workers after 30 s; a message every 20 s keeps it up
        while True:
            await asyncio.sleep(20)
            try:
                await ws.send(json.dumps({"type": "ping"}))
            except Exception:  # noqa: BLE001
                return

    async def serve(self) -> None:
        async with serve(self._handler, "127.0.0.1", settings.bridge_port, process_request=self._check):
            log.info("chrome bridge on ws://127.0.0.1:%s", settings.bridge_port)
            await asyncio.Future()

    async def call(self, kind: str, timeout: float = 25, **args) -> dict:
        if self.ws is None:
            raise RuntimeError(NO_EXTENSION)
        msg_id = next(self.ids)
        fut = asyncio.get_running_loop().create_future()
        self.pending[msg_id] = fut
        await self.ws.send(json.dumps({"id": msg_id, "type": kind, **args}))
        try:
            reply = await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(msg_id, None)
        if not reply.get("ok"):
            raise RuntimeError(reply.get("error") or "Chrome extension error")
        return reply.get("result") or {}


bridge = Bridge()


# ---------------------------------------------------------------- keyboard fallback

def _chrome_hwnd() -> int | None:
    from .desktop import _windows
    for hwnd, _title, proc in _windows():
        if proc.lower() == "chrome.exe":
            return hwnd
    return None


def _keys(*combos: str) -> None:
    from .desktop import press_combo
    for c in combos:
        press_combo(c)
        time.sleep(0.08)


def _focus_chrome() -> bool:
    from .desktop import focus_hwnd
    hwnd = _chrome_hwnd()
    if hwnd is None:
        return False
    focus_hwnd(hwnd)
    return True


def _chrome_title() -> str:
    import win32gui
    hwnd = _chrome_hwnd()
    return win32gui.GetWindowText(hwnd).removesuffix(" - Google Chrome") if hwnd else ""


def _open_by_keyboard(url: str, new_tab: bool) -> str:
    from .desktop import kb
    if not _focus_chrome():
        os.startfile(url)
        return f"No Chrome window was open, so {url} opened in the default browser."
    _keys("ctrl+t" if new_tab else "ctrl+l")
    time.sleep(0.15)
    kb.type(url)
    _keys("enter")
    time.sleep(1.5)
    return f"Opened {url} in your Chrome. Now showing: \"{_chrome_title()}\"."


# ---------------------------------------------------------------- tools

def _target(url: str, search: str) -> str:
    target = url or f"https://www.google.com/search?q={quote_plus(search)}"
    return target if "://" in target else "https://" + target


@tool("browser_open", "Open a URL or run a web search in the user's open Chrome (the current tab, "
      "or a new tab with new_tab=true).",
      {"url": S("URL to open"), "search": S("Search terms instead of a URL"),
       "new_tab": S("Open in a new tab", "boolean")}, rung=1, drives_ui=True)
async def browser_open(url: str = "", search: str = "", new_tab: bool = False) -> str:
    target = _target(url, search)
    if bridge.connected:
        r = await bridge.call("open", url=target, newTab=new_tab)
        return f"Opened {r.get('url')} — \"{r.get('title')}\" in your Chrome. Use browser_read to see it."
    return await asyncio.to_thread(_open_by_keyboard, target, new_tab)


@tool("browser_read", "Read the current tab of the user's Chrome: title, visible text and "
      "numbered clickable elements.", {"max_chars": S("Text budget, default 4000", "integer")}, rung=1)
async def browser_read(max_chars: int = 4000) -> Result:
    r = await bridge.call("read", maxChars=max_chars)
    return Result(f"URL: {r.get('url')}\nTitle: {r.get('title')}\n\nText:\n{r.get('text')}\n\n"
                  f"Elements:\n{r.get('elements')}", untrusted=True)


def _risky_click(args: dict) -> str | None:
    label = str(args.get("text", "")).lower()
    words = ("buy", "purchase", "place order", "pay", "checkout", "send", "submit", "delete", "confirm")
    return f"Click \"{args['text']}\"? That may be irreversible." if any(w in label for w in words) else None


@tool("browser_click", "Click an element in the current Chrome tab by its number from browser_read, "
      "or by its visible text. Give the visible text too so risky clicks can be checked.",
      {"element": S("Element number", "integer"), "text": S("Visible text of the element")},
      rung=1, drives_ui=True, risk=_risky_click)
async def browser_click(element: int | None = None, text: str = "") -> str:
    r = await bridge.call("click", element=element or 0, text=text)
    return f"Clicked \"{r.get('clicked')}\". Now at {r.get('url')}."


@tool("browser_type", "Type into a field in the current Chrome tab (by element number or label "
      "text). submit=true submits it.",
      {"element": S("Element number", "integer"), "label": S("Field label/placeholder"),
       "text": S("Text to type"), "submit": S("Submit after typing", "boolean")},
      ["text"], rung=1, drives_ui=True)
async def browser_type(text: str, element: int | None = None, label: str = "",
                       submit: bool = False) -> str:
    await bridge.call("type", element=element or 0, label=label, text=text, submit=submit)
    return f"Typed into the field{' and submitted' if submit else ''}."


@tool("browser_tabs", "List, switch to, or close tabs in the user's Chrome.",
      {"action": S("list|switch|close", enum=["list", "switch", "close"]),
       "index": S("Tab number for switch/close (from list, starting at 0)", "integer")},
      ["action"], rung=1)
async def browser_tabs(action: str, index: int = 0) -> str:
    if bridge.connected:
        r = await bridge.call("tabs", action=action, index=index)
        if action == "list":
            return "\n".join(f"[{t['index']}] {'* ' if t['active'] else ''}{t['title']} — {t['url']}" for t in r)
        return f"{action.title()}ed tab: {r.get('title') or r.get('closed')}."

    def by_keys() -> str:
        if not _focus_chrome():
            return "No Chrome window is open."
        if action == "list":
            return f"Without the extension only the current tab is visible: \"{_chrome_title()}\"."
        if action == "switch":
            _keys(f"ctrl+{min(index + 1, 8)}" if index < 8 else "ctrl+9")
        else:
            _keys("ctrl+w")
        time.sleep(0.3)
        return f"Done. Chrome now shows \"{_chrome_title()}\"."
    return await asyncio.to_thread(by_keys)


@tool("browser_nav", "Go back, forward, reload, or scroll the current Chrome tab.",
      {"action": S("back|forward|reload|scroll_down|scroll_up",
                   enum=["back", "forward", "reload", "scroll_down", "scroll_up"])},
      ["action"], rung=1, drives_ui=True)
async def browser_nav(action: str) -> str:
    if bridge.connected:
        r = await bridge.call("nav", action=action)
        return f"{action} done. Now at {r.get('url')}."
    keys = {"back": "alt+left", "forward": "alt+right", "reload": "f5",
            "scroll_down": "pagedown", "scroll_up": "pageup"}[action]

    def by_keys() -> str:
        if not _focus_chrome():
            return "No Chrome window is open."
        _keys(keys)
        time.sleep(0.4)
        return f"{action} done. Chrome shows \"{_chrome_title()}\"."
    return await asyncio.to_thread(by_keys)
