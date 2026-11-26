"""Control the user's Chrome through the paired, per-tab Deskai Bridge."""

from __future__ import annotations

import asyncio
import hmac
import inspect as _pyinspect
import itertools
import json
import logging
import os
import re
import secrets
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

from ..bus import bus
from ..config import BROWSER_PAIRING_FILE, DATA_DIR, settings
from ..safety import ApprovalScope, domain_approval
from .base import Result, S, tool

log = logging.getLogger("deskai.browser")

NATIVE_HOST_NAME = "com.deskai.bridge"
_NATIVE_HOST_REG_PATHS = (
    rf"Software\Google\Chrome\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    rf"Software\Microsoft\Edge\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    rf"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\{NATIVE_HOST_NAME}",
)

NO_EXTENSION = ("Browser tab control needs the Alpha Bridge Chrome extension loaded in "
                "chrome://extensions (Developer mode -> Load unpacked -> extension). "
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
        "description": "Alpha Bridge local pairing host",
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
        self.confirm: Callable[..., Awaitable[bool]] | None = None
        self.on_challenge: Callable[[dict[str, Any]], Any] | None = None
        self.on_event: Callable[[dict[str, Any]], Any] | None = None
        self._recording_state: dict[str, Any] = {"active": False, "events": 0}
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
            if self._recording_state.get("active"):
                await ws.send(json.dumps({"type": "recording", **self._recording_state}))
            async for raw in ws:
                msg = _message(raw)
                if msg.get("type") == "event":
                    await self._dispatch_event(msg)
                    continue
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

    async def _dispatch_event(self, msg: dict[str, Any]) -> None:
        handler = self.on_event
        if handler is None:
            return
        try:
            res = handler(msg)
            if _pyinspect.isawaitable(res):
                await res
        except Exception:  # noqa: BLE001
            log.exception("Chrome extension event handler failed for event=%s", msg.get("event"))

    def set_recording(self, active: bool, events: int = 0) -> None:
        """Broadcast workflow recording state to Chrome for the Web Workflow Teach Bar."""
        payload = {"active": bool(active), "events": max(0, int(events))}
        self._recording_state = payload
        ws = self.ws
        if ws is None:
            return
        msg = json.dumps({"type": "recording", **payload})

        async def _send() -> None:
            try:
                if self.ws is ws:
                    await ws.send(msg)
            except Exception:  # noqa: BLE001
                pass

        loop = bus.loop
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not None and (loop is None or running is loop):
            running.create_task(_send())
        elif loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(lambda: loop.create_task(_send()))
            except RuntimeError:
                pass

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
            if fut.done() and not fut.cancelled():
                fut.exception()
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
    return "Asked the default browser to open the URL. No existing tab was controlled by Alpha."


CHALLENGE_NOTICE = "This page needs you to sign in or complete a check — tell me when you're ready."

_CHALLENGE_KINDS = frozenset({"captcha", "2fa", "login"})
_CAPTCHA_RE = re.compile(
    r"recaptcha|hcaptcha|turnstile|challenges\.cloudflare\.com|arkoselabs|funcaptcha|"
    r"captcha-delivery|px-captcha|verify\s+you\s+are\s+human|i'?m\s+not\s+a\s+robot|"
    r"are\s+you\s+a\s+robot|just\s+a\s+moment|attention\s+required.*cloudflare|"
    r"complete\s+the\s+security\s+check|checking\s+your\s+browser|\bcaptcha\b",
    re.I,
)
_OTP_RE = re.compile(
    r"\b(otp|2fa|mfa|totp|two[-_\s]?factor|one[-_\s]*time|verification[\s_-]*code|"
    r"authenticator[\s_-]*code|security[\s_-]*code|sms[\s_-]*code|6[-_\s]?digit\s+code)\b",
    re.I,
)
_LOGIN_WALL_RE = re.compile(
    r"\b(sign[\s_-]*in|log[\s_-]*in|login|signin|authenticate|sso|oauth|enter\s+your\s+password)\b",
    re.I,
)

_PAYMENT_TERMS = re.compile(
    r"\b(buy|purchase|place\s+order|confirm\s+order|complete\s+purchase|pay(?:ment)?|check\s*out|"
    r"subscribe|upgrade\s+plan|billing|donate|transfer|wire|send\s+money)\b|"
    r"credit[\s_-]*card|debit[\s_-]*card|"
    r"card[\s_-]*(number|no\b|holder|name|security|expir|month|year|code)|"
    r"\bcc[\s_-]*(number|name|exp|csc)|\b(?:pan|cvc|cvv|csc|iban)\b|expir(?:y|ation)",
    re.I,
)
_PUBLISH_TERMS = re.compile(
    r"\b(send(?:\s+now)?|publish(?:\s+now)?|post(?:\s+now)?|submit|reply|comment|"
    r"tweet|share\s+publicly|broadcast|dispatch|confirm)\b",
    re.I,
)
_DESTRUCTIVE_TERMS = re.compile(
    r"\b(delete|remove|erase|destroy|deactivate|close\s+account|terminate|revoke|"
    r"purge|permanently|unsubscribe|cancel\s+subscription|wipe|reset)\b",
    re.I,
)
_CREDENTIAL_TERMS = re.compile(
    r"password|passcode|passwd|secret|api[\s_-]*key|access[\s_-]*token|security[\s_-]*code|"
    r"\b(?:ssn|pin|passport)\b",
    re.I,
)
_DECLINED = "The user said no. Do not retry; acknowledge briefly."


def _clean_display(text: Any, limit: int = 80) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:limit]


def _extract_domain(target: dict[str, Any]) -> str:
    for key in ("origin", "url"):
        raw = target.get(key)
        if isinstance(raw, str) and raw.strip():
            parsed = urlsplit(raw.strip())
            if parsed.netloc:
                return parsed.netloc.lower()
    return ""


def detect_challenge(payload: dict[str, Any], *, context: str = "read") -> dict[str, Any] | None:
    """Detect CAPTCHA, 2FA/OTP, or password login walls from extension signals or page fields."""
    if not isinstance(payload, dict):
        return None
    raw_challenge = payload.get("challenge")
    if isinstance(raw_challenge, dict) and raw_challenge.get("detected") is True:
        kind = str(raw_challenge.get("kind") or "").strip().lower()
        if kind in _CHALLENGE_KINDS:
            provider = _clean_display(raw_challenge.get("provider") or kind, 40) or kind
            reason = _clean_display(raw_challenge.get("reason") or f"{kind} check", 120)
            domain = _extract_domain(raw_challenge) or _extract_domain(payload)
            return {
                "detected": True,
                "kind": kind,
                "provider": provider,
                "reason": reason,
                "domain": domain,
                "url": str(raw_challenge.get("url") or payload.get("url") or ""),
            }

    domain = _extract_domain(payload)
    url = str(payload.get("url") or "")
    if context == "read":
        title = str(payload.get("title") or "")
        text = str(payload.get("text") or "")[:1200]
        elements = str(payload.get("elements") or "")
        combined = f"{url}\n{title}\n{text}\n{elements}"
        if _CAPTCHA_RE.search(f"{url}\n{title}\n{text[:500]}"):
            return {
                "detected": True,
                "kind": "captcha",
                "provider": "captcha",
                "reason": "CAPTCHA or human verification check",
                "domain": domain,
                "url": url,
            }
        if _OTP_RE.search(f"{title}\n{elements}") or (
            _OTP_RE.search(text[:500]) and "input:" in elements.lower()
        ):
            return {
                "detected": True,
                "kind": "2fa",
                "provider": "2fa",
                "reason": "two-factor or verification code prompt",
                "domain": domain,
                "url": url,
            }
        if "input:password" in elements.lower() and _LOGIN_WALL_RE.search(combined):
            return {
                "detected": True,
                "kind": "login",
                "provider": "login",
                "reason": "password sign-in wall",
                "domain": domain,
                "url": url,
            }
        return None

    # context == "inspect"
    autocomplete_tokens = {w for w in str(payload.get("autocomplete") or "").lower().split() if w}
    label_signals = " ".join(
        str(payload.get(k) or "") for k in ("label", "signals", "aria_label", "form_context")
    )
    if _CAPTCHA_RE.search(label_signals):
        return {
            "detected": True,
            "kind": "captcha",
            "provider": "captcha",
            "reason": "CAPTCHA challenge",
            "domain": domain,
            "url": url,
        }
    if "one-time-code" in autocomplete_tokens or _OTP_RE.search(label_signals):
        return {
            "detected": True,
            "kind": "2fa",
            "provider": "2fa",
            "reason": "two-factor or verification code input",
            "domain": domain,
            "url": url,
        }
    if payload.get("type") == "password" and _LOGIN_WALL_RE.search(
        f"{url} {payload.get('form_context', '')} {label_signals}"
    ):
        return {
            "detected": True,
            "kind": "login",
            "provider": "login",
            "reason": "password sign-in wall",
            "domain": domain,
            "url": url,
        }
    return None


async def _notify_challenge(challenge: dict[str, Any]) -> str:
    handler = bridge.on_challenge
    if handler is not None:
        try:
            res = handler(challenge)
            if _pyinspect.isawaitable(res):
                await res
        except Exception:  # noqa: BLE001
            log.exception("Browser challenge handler failed")
    reason = challenge.get("reason") or "verification check"
    domain = challenge.get("domain") or ""
    where = f" on {domain}" if domain else ""
    return (
        f"[CHALLENGE DETECTED — PAUSED] Detected a {reason}{where}. "
        f"Never attempt to solve or bypass CAPTCHAs, 2FA, or login walls. "
        f"The user has been notified: \"{CHALLENGE_NOTICE}\" "
        f"Pause browser automation now and wait for the user."
    )


@tool("browser_read", "Read the current tab of the user's Chrome: title, visible text and "
      "numbered clickable elements.", {"max_chars": S("Text budget, default 4000", "integer")}, rung=1, group="browser")
async def browser_read(max_chars: int = 4000) -> Result:
    r = await bridge.call("read", maxChars=max_chars)
    challenge = detect_challenge(r, context="read")
    if challenge:
        notice = await _notify_challenge(challenge)
        return Result(
            f"{notice}\n\nURL: {r.get('url')}\nTitle: {r.get('title')}",
            untrusted=True,
        )
    return Result(f"URL: {r.get('url')}\nTitle: {r.get('title')}\n\nText:\n{r.get('text')}\n\n"
                  f"Elements:\n{r.get('elements')}", untrusted=True)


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


def classify_press_guard(target: dict[str, Any], action: str = "click") -> dict[str, Any]:
    """Classify interactive browser elements for Press Guard high-risk confirmation."""
    label = _clean_display(target.get("label")) or (
        "unlabeled field" if action == "type" else "unlabeled control"
    )
    domain = _extract_domain(target)
    autocomplete_tokens = {w for w in str(target.get("autocomplete") or "").lower().split() if w}
    combined = " ".join(
        str(target.get(k) or "")
        for k in ("label", "signals", "aria_label", "role", "form_context", "href")
    )
    categories: list[str] = []

    if (
        any(tok.startswith("cc-") or tok in {"transaction-amount", "transaction-currency"}
            for tok in autocomplete_tokens)
        or bool(_PAYMENT_TERMS.search(combined))
    ):
        categories.append("payment/checkout")

    if (
        target.get("type") == "password"
        or any(tok in {"current-password", "new-password", "one-time-code"} for tok in autocomplete_tokens)
        or bool(_CREDENTIAL_TERMS.search(combined))
    ):
        categories.append("password/sensitive field")

    if target.get("type") == "reset" or bool(_DESTRUCTIVE_TERMS.search(combined)):
        categories.append("destructive/delete action")

    if action == "click" and (
        target.get("submits")
        or target.get("type") in {"submit", "image"}
        or bool(_PUBLISH_TERMS.search(combined))
    ):
        categories.append("send/publish/submit")

    if target.get("uncertain"):
        categories.append("unlabeled or uncertain target")

    high_risk = bool(categories)
    reason = ", ".join(categories)
    return {
        "high_risk": high_risk,
        "categories": categories,
        "reason": reason,
        "label": label,
        "domain": domain,
    }


def _risky_click(target: dict) -> bool:
    return classify_press_guard(target, "click")["high_risk"]


def _sensitive(target: dict) -> bool:
    guard = classify_press_guard(target, "type")
    return guard["high_risk"]


async def _confirm(question: str, approval: ApprovalScope | None = None) -> bool:
    if bridge.confirm is None:
        raise RuntimeError("Browser confirmation is unavailable; no action was taken.")
    return (await bridge.confirm(question, approval=approval) if approval else await bridge.confirm(question)) is True


@tool("browser_click", "Click an element in the current Chrome tab by its number from browser_read, "
      "or by its visible text.",
      {"element": S("Element number", "integer"), "text": S("Visible text of the element")},
      rung=1, drives_ui=True, group="browser")
async def browser_click(element: int | None = None, text: str = "") -> Result | str:
    target = await _inspect("click", element, text)
    challenge = detect_challenge(target, context="inspect")
    if challenge:
        return Result(await _notify_challenge(challenge), untrusted=True)
    guard = classify_press_guard(target, "click")
    where = f" on {guard['domain']}" if guard["domain"] else ""
    if guard["high_risk"]:
        question = (
            f"Click '{guard['label']}'{where}? "
            f"({guard['reason']} — it may submit a form or make an irreversible change.)"
        )
    else:
        question = f"Click '{guard['label']}'{where}?"
    # High-risk clicks (and clicks generally) never bypass confirmation via standing approval.
    if not await _confirm(question):
        return _DECLINED
    r = await bridge.call("click", ticket=target["ticket"])
    return Result(f"Clicked the inspected control: {r.get('clicked')}.", untrusted=True)


@tool("browser_type", "Type into a field in Chrome by number or label. "
      "submit=true requests submission of a native form.",
      {"element": S("Element number", "integer"), "label": S("Field label/placeholder"),
       "text": S("Text to type"), "submit": S("Submit after typing", "boolean")},
      ["text"], rung=1, drives_ui=True, group="browser")
async def browser_type(text: str, element: int | None = None, label: str = "",
                       submit: bool = False) -> Result | str:
    if type(submit) is not bool or not isinstance(text, str):
        raise ValueError("Browser type requires text and a boolean submit flag.")
    target = await _inspect("type", element, label)
    challenge = detect_challenge(target, context="inspect")
    if challenge:
        return Result(await _notify_challenge(challenge), untrusted=True)
    guard = classify_press_guard(target, "type")
    sensitive = guard["high_risk"]
    where = f" on {guard['domain']}" if guard["domain"] else ""
    action = "enter potentially sensitive information" if sensitive else "enter text"
    suffix = " and request form submission" if submit else ""
    detail = f" ({guard['reason']})" if sensitive else ""
    origin = target.get("origin")
    approval = domain_approval(origin) if isinstance(origin, str) and not sensitive and not submit else None
    question = f"Allow Alpha to {action}{suffix} into '{guard['label']}'{where}{detail}?"
    if not await _confirm(question, approval):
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
