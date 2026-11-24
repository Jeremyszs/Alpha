"""Control the user's Chrome through the paired, per-tab Deskai Bridge."""

from __future__ import annotations

import asyncio
import hmac
import itertools
import json
import logging
import os
import re
import secrets
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

from ..bus import bus
from ..config import BROWSER_PAIRING_FILE, DATA_DIR, settings
from .base import Result, S, tool

log = logging.getLogger("deskai.browser")

NATIVE_HOST_NAME = "com.deskai.bridge"
_NATIVE_HOST_REG_PATHS = (
    rf"Software\Google\Chrome\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    rf"Software\Microsoft\Edge\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    rf"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\{NATIVE_HOST_NAME}",
)

NO_EXTENSION = ("Browser tab control needs the Deskai Bridge Chrome extension loaded in "
                "chrome://extensions (Developer mode -> Load unpacked -> Deskai/extension). "
                "Once loaded, it connects automatically.")


# ---------------------------------------------------------------- extension bridge

_EXTENSION_ID = re.compile(r"[a-p]{32}")
_HEX = re.compile(r"[a-f0-9]{64}")


def _proof(key: bytes, role: str, client_nonce: str, server_nonce: str) -> str:
    message = f"deskai-browser-v1:{role}:{client_nonce}:{server_nonce}".encode("ascii")
    return hmac.digest(key, message, "sha256").hex()


def _pairing_key() -> bytes | None:
    try:
        with BROWSER_PAIRING_FILE.open(encoding="utf-8") as file:
            record = json.loads(file.read(1024))
    except (OSError, ValueError, RecursionError):
        return None
    if (isinstance(record, dict) and record.get("extensionId") == settings.bridge_extension_id
            and record.get("port") == settings.bridge_port):
        key = record.get("secret")
        if isinstance(key, str) and _HEX.fullmatch(key):
            return bytes.fromhex(key)
    return None


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".tmp")
    staging.write_text(content, encoding="utf-8")
    os.replace(staging, path)


def _register_native_host(manifest_path: Path) -> None:
    if os.name != "nt":
        return
    import winreg

    for subkey in _NATIVE_HOST_REG_PATHS:
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest_path))
        except OSError as exc:
            log.debug("Could not register native host key %s: %s", subkey, exc)


def ensure_bridge_pairing(data_dir: Path | None = None,
                          pairing_file: Path | None = None,
                          register_registry: bool = True) -> Path | None:
    """Ensure local HMAC pairing secret and Chrome Native Messaging host are ready."""
    ext_id = settings.bridge_extension_id
    port = settings.bridge_port
    if not _EXTENSION_ID.fullmatch(ext_id) or not (1 <= port <= 65535):
        log.warning("Skipping browser bridge auto-pairing: invalid extension ID or port")
        return None
    base_dir = data_dir or DATA_DIR
    target_pairing = pairing_file or BROWSER_PAIRING_FILE

    # Reuse existing valid secret if it already matches this extension ID and port.
    existing_secret = None
    try:
        record = json.loads(target_pairing.read_text(encoding="utf-8"))
        if (isinstance(record, dict)
                and record.get("extensionId") == ext_id
                and record.get("port") == port
                and isinstance(record.get("secret"), str)
                and _HEX.fullmatch(record["secret"])):
            existing_secret = record["secret"]
    except (OSError, ValueError, RecursionError):
        pass

    if existing_secret is None:
        record = {"extensionId": ext_id, "secret": secrets.token_hex(32), "port": port}
        _atomic_write(target_pairing, json.dumps(record))

    host_script = Path(__file__).resolve().parents[1] / "native_host.py"
    launcher = base_dir / "chrome-native-host.cmd"
    manifest_path = base_dir / "chrome-native-host.json"
    _atomic_write(launcher, f'@echo off\r\n"{sys.executable}" "{host_script}"\r\n')
    manifest = {
        "name": NATIVE_HOST_NAME,
        "description": "Deskai Bridge local pairing host",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{ext_id}/"],
    }
    _atomic_write(manifest_path, json.dumps(manifest, indent=2) + "\n")
    if register_registry:
        _register_native_host(manifest_path)
    return manifest_path


def _message(raw: str | bytes) -> dict:
    try:
        msg = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return msg if isinstance(msg, dict) else {}


def _hex(msg: dict, key: str) -> str:
    value = msg.get(key)
    return value if isinstance(value, str) and _HEX.fullmatch(value) else ""


class Bridge:
    def __init__(self) -> None:
        self.ws: ServerConnection | None = None
        self.key: bytes | None = None
        self.confirm: Callable[[str], Awaitable[bool]] | None = None
        self.pending: dict[int, asyncio.Future] = {}
        self.ids = itertools.count(1)

    @property
    def connected(self) -> bool:
        return self.ws is not None

    def _check(self, conn: ServerConnection, request: Request) -> Response | None:
        extension_id = settings.bridge_extension_id
        if (not _EXTENSION_ID.fullmatch(extension_id)
                or request.headers.get_all("Origin") != [f"chrome-extension://{extension_id}"]
                or request.path != "/"):
            return Response(403, "Forbidden", Headers(), b"forbidden\n")
        if self.connected:
            return Response(409, "Conflict", Headers(), b"already connected\n")
        if _pairing_key() is None:
            return Response(403, "Forbidden", Headers(), b"pairing required\n")
        return None

    async def _authenticate(self, ws: ServerConnection) -> bool:
        if self.connected or (key := _pairing_key()) is None:
            return False
        async with asyncio.timeout(5):
            hello = _message(await ws.recv())
            client_nonce = _hex(hello, "nonce")
            if hello.get("type") != "hello" or not client_nonce:
                return False
            server_nonce = secrets.token_hex(32)
            await ws.send(json.dumps({"type": "challenge", "nonce": server_nonce,
                                      "proof": _proof(key, "agent", client_nonce, server_nonce)}))
            auth = _message(await ws.recv())
            if (auth.get("type") != "authenticate"
                    or not hmac.compare_digest(_hex(auth, "proof"),
                                               _proof(key, "extension", client_nonce, server_nonce))
                    or self.connected or key != _pairing_key()):
                return False
        # No await between checking ownership and claiming the single peer slot.
        self.ws, self.key = ws, key
        return True

    async def _handler(self, ws: ServerConnection) -> None:
        try:
            if not await self._authenticate(ws):
                await ws.close(1008, "Browser bridge authentication refused")
                return
        except TimeoutError:
            await ws.close(1008, "Browser bridge authentication timed out")
            return
        except ConnectionClosed:
            return
        log.info("Chrome extension connected")
        bus.emit("extension", connected=True)
        keepalive = asyncio.create_task(self._keepalive(ws))
        try:
            await ws.send(json.dumps({"type": "ready"}))
            async for raw in ws:
                msg = _message(raw)
                reply_id = msg.get("id")
                if type(reply_id) is not int:
                    continue
                fut = self.pending.pop(reply_id, None)
                if fut and not fut.done():
                    fut.set_result(msg)
        except ConnectionClosed:
            pass
        finally:
            keepalive.cancel()
            if self.ws is ws:
                self.ws = None
                self.key = None
                for fut in self.pending.values():
                    if not fut.done():
                        fut.set_exception(RuntimeError("Chrome extension disconnected."))
                self.pending.clear()
                log.info("Chrome extension disconnected")
                bus.emit("extension", connected=False)

    async def _keepalive(self, ws: ServerConnection) -> None:
        # Chrome stops idle extension workers after 30 s; a message every 20 s keeps it up
        while True:
            await asyncio.sleep(20)
            try:
                if self.key != _pairing_key():
                    await ws.close(1008, "Browser bridge pairing changed")
                    return
                await ws.send(json.dumps({"type": "ping"}))
            except Exception:  # noqa: BLE001
                return

    async def serve(self) -> None:
        ensure_bridge_pairing()
        async with serve(self._handler, "127.0.0.1", settings.bridge_port,
                         process_request=self._check, max_size=262144, open_timeout=5,
                         close_timeout=2):
            log.info("chrome bridge on ws://127.0.0.1:%s", settings.bridge_port)
            await asyncio.Future()

    async def call(self, kind: str, timeout: float = 25, **args) -> dict | list:
        ws = self.ws
        if ws is None or self.key is None or self.key != _pairing_key():
            raise RuntimeError(NO_EXTENSION)
        msg_id = next(self.ids)
        fut = asyncio.get_running_loop().create_future()
        self.pending[msg_id] = fut
        try:
            await ws.send(json.dumps({"id": msg_id, "type": kind, **args}))
            reply = await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(msg_id, None)
        if not reply.get("ok"):
            raise RuntimeError(reply.get("error") or "Chrome extension error")
        result = reply.get("result")
        return result if isinstance(result, (dict, list)) else {}


bridge = Bridge()


# ---------------------------------------------------------------- tools

def _target(url: str, search: str) -> str:
    target = url or f"https://www.google.com/search?q={quote_plus(search)}"
    if re.search(r"[\x00-\x20\x7f-\x9f]", target):
        raise ValueError("Browser URLs cannot contain raw whitespace or control characters.")
    target = target if "://" in target else "https://" + target
    parsed = urlsplit(target)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Browser open supports HTTP and HTTPS URLs only.")
    return target


@tool("browser_open", "Open an HTTP(S) URL or search in Chrome in a new tab by default (set new_tab=false only if asked to replace the current tab).",
      {"url": S("URL to open"), "search": S("Search terms instead of a URL"),
       "new_tab": S("Open in a new tab (default true; set false only to replace the current tab)", "boolean")},
      rung=1, drives_ui=True, group="browser")
async def browser_open(url: str = "", search: str = "", new_tab: bool = True) -> str:
    if type(new_tab) is not bool:
        raise ValueError("new_tab must be a boolean.")
    target = _target(url, search)
    if bridge.connected:
        await bridge.call("open", url=target, newTab=new_tab)
        return "Opened URL in a new Chrome tab." if new_tab else "Opened URL in the current Chrome tab."
    await asyncio.to_thread(os.startfile, target)
    return "Asked the default browser to open the URL. No existing tab was controlled by Deskai."


@tool("browser_read", "Read the current tab of the user's Chrome: title, visible text and "
      "numbered clickable elements.", {"max_chars": S("Text budget, default 4000", "integer")}, rung=1, group="browser")
async def browser_read(max_chars: int = 4000) -> Result:
    r = await bridge.call("read", maxChars=max_chars)
    return Result(f"URL: {r.get('url')}\nTitle: {r.get('title')}\n\nText:\n{r.get('text')}\n\n"
                  f"Elements:\n{r.get('elements')}", untrusted=True)


_CLICK_TERMS = re.compile(
    r"\b(buy|purchase|place\s+order|pay(?:ment)?|check\s*out|send|submit|delete|confirm|remove|transfer)\b", re.I)
_SENSITIVE_TERMS = re.compile(
    r"password|passcode|passwd|credit[\s_-]*card|debit[\s_-]*card|"
    r"card[\s_-]*(number|no\b|holder|name|security|expir|month|year|code)|"
    r"\bcc[\s_-]*(number|name|exp|csc)|\b(?:pan|cvc|cvv|csc|iban)\b|"
    r"security[\s_-]*code|payment|expir(?:y|ation)", re.I)
_DECLINED = "The user said no. Do not retry; acknowledge briefly."


async def _inspect(action: str, element: int | None, match: str) -> dict:
    if element is not None and (type(element) is not int or not 1 <= element <= 150):
        raise ValueError("Invalid browser element number; read the page again.")
    if not isinstance(match, str):
        raise ValueError("The target text must be a string.")
    target = await bridge.call("inspect", action=action, element=element or 0, match=match)
    if (not isinstance(target, dict) or not isinstance(target.get("ticket"), str)
            or not target["ticket"]
            or any(not isinstance(target.get(k), str) for k in ("label", "signals", "type", "autocomplete"))
            or any(type(target.get(k)) is not bool for k in ("submits", "uncertain"))):
        raise RuntimeError("Chrome extension did not return a valid inspected target.")
    return target


def _risky_click(target: dict) -> bool:
    return (target["submits"] or target["uncertain"] or target["type"] in {"submit", "image", "reset"}
            or bool(_CLICK_TERMS.search(f"{target['label']} {target['signals']}")))


def _sensitive(target: dict) -> bool:
    return (target["uncertain"] or target["type"] == "password"
            or any(word.startswith("cc-") or word in {"current-password", "new-password", "one-time-code",
                                                       "transaction-amount", "transaction-currency"}
                   for word in target["autocomplete"].lower().split())
            or bool(_SENSITIVE_TERMS.search(f"{target['label']} {target['signals']}")))


async def _confirm(question: str) -> bool:
    if bridge.confirm is None:
        raise RuntimeError("Browser confirmation is unavailable; no action was taken.")
    return await bridge.confirm(question) is True


@tool("browser_click", "Click an element in the current Chrome tab by its number from browser_read, "
      "or by its visible text.",
      {"element": S("Element number", "integer"), "text": S("Visible text of the element")},
      rung=1, drives_ui=True, group="browser")
async def browser_click(element: int | None = None, text: str = "") -> Result | str:
    target = await _inspect("click", element, text)
    # Even an ordinary control can have side effects through page event handlers.
    warning = " It may submit a form or make an irreversible change." if _risky_click(target) else ""
    if not await _confirm(f"Click the inspected browser control?{warning}"):
        return _DECLINED
    r = await bridge.call("click", ticket=target["ticket"])
    return Result(f"Clicked the inspected control: {r.get('clicked')}.", untrusted=True)


@tool("browser_type", "Type into a field in Chrome by number or label. "
      "submit=true requests submission of a native form.",
      {"element": S("Element number", "integer"), "label": S("Field label/placeholder"),
       "text": S("Text to type"), "submit": S("Submit after typing", "boolean")},
      ["text"], rung=1, drives_ui=True, group="browser")
async def browser_type(text: str, element: int | None = None, label: str = "",
                       submit: bool = False) -> str:
    if type(submit) is not bool or not isinstance(text, str):
        raise ValueError("Browser type requires text and a boolean submit flag.")
    target = await _inspect("type", element, label)
    sensitive = _sensitive(target)
    action = "enter potentially sensitive information" if sensitive else "enter text"
    suffix = " and request form submission" if submit else ""
    if not await _confirm(f"Allow Deskai to {action}{suffix} in the inspected browser field?"):
        return _DECLINED
    await bridge.call("type", ticket=target["ticket"], text=text, submit=submit)
    return "Typed and requested form submission; check the page for the outcome." if submit else "Typed into the field."


@tool("browser_tabs", "List open HTTP(S) Chrome tabs, or switch to or close one from the latest list.",
      {"action": S("list|switch|close", enum=["list", "switch", "close"]),
       "index": S("Tab number from the latest list", "integer")},
      ["action"], rung=1, group="browser")
async def browser_tabs(action: str, index: int | None = None) -> Result | str:
    if action not in {"list", "switch", "close"}:
        raise ValueError("Unknown browser tab action.")
    if not bridge.connected:
        raise RuntimeError(NO_EXTENSION)
    if action == "list":
        tabs = await bridge.call("tabs", action="list")
        if not tabs:
            return "No open HTTP(S) tabs found in the active Chrome window."
        return Result("\n".join(f"[{t['index']}] {'* ' if t['active'] else ''}{t['title']} — {t['url']}"
                                for t in tabs), untrusted=True)
    if type(index) is not int or index < 0:
        raise ValueError("Use a tab number from the latest list.")
    peer = bridge.ws
    if action == "close" and not await _confirm(f"Close tab {index} from the last Chrome tab list?"):
        return _DECLINED
    if bridge.ws is not peer:
        raise RuntimeError("Chrome disconnected; list tabs again.")
    r = await bridge.call("tabs", action=action, index=index)
    verb = "Closed" if action == "close" else "Switched to"
    return Result(f"{verb} Chrome tab {index}: {r.get('title', '')}.", untrusted=True)


@tool("browser_nav", "Go back, forward, reload, or scroll the current Chrome tab.",
      {"action": S("back|forward|reload|scroll_down|scroll_up",
                   enum=["back", "forward", "reload", "scroll_down", "scroll_up"])},
      ["action"], rung=1, drives_ui=True, group="browser")
async def browser_nav(action: str) -> str:
    if action not in {"back", "forward", "reload", "scroll_down", "scroll_up"}:
        raise ValueError("Unknown browser navigation action.")
    await bridge.call("nav", action=action)
    return "Requested navigation in Chrome."
