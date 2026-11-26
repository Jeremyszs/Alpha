"""Confirmation-gated secret injection tool (`fill_secret`).

Resolves credentials locally via `deskai.vault` and injects them directly into
the focused desktop field or a Chrome element without ever returning the secret
value to the LLM, logs, or clipboard.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from .. import vault
from ..safety import redact_secrets
from . import browser, desktop
from .base import Result, S, tool

log = logging.getLogger("deskai.tools.vault")


def _clean_text(value: str, limit: int = 80) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(value or ""))
    return re.sub(r"\s+", " ", cleaned).strip()[:limit]


def _target_description(target: str) -> str:
    raw = (target or "").strip()
    if not raw or raw.lower() in {"focused", "current", "active"}:
        return "the currently focused field"
    if raw.lower().startswith(("chrome:", "browser:")):
        label = raw.split(":", 1)[1].strip() or "the Chrome field"
        return f"Chrome field '{_clean_text(label, 60)}'"
    if raw.isdigit():
        return f"Chrome element #{raw}"
    return f"'{_clean_text(raw, 60)}'"


def _fill_secret_risk(args: dict[str, Any]) -> str:
    entry_name = _clean_text(str(args.get("entry_name") or ""), 60) or "credential"
    field = _clean_text(str(args.get("field") or "password"), 20).lower()
    if field not in {"password", "username"}:
        field = "password"
    target_desc = _target_description(str(args.get("target") or "focused"))
    submit_note = " and submit" if args.get("submit") else ""
    return f"Fill {field} for '{entry_name}' into {target_desc}{submit_note}?"


def _parse_chrome_target(target: str) -> tuple[bool, int | None, str]:
    raw = (target or "").strip()
    low = raw.lower()
    if raw.isdigit():
        return True, int(raw), ""
    if low.startswith("chrome:") or low.startswith("browser:"):
        rest = raw.split(":", 1)[1].strip()
        if rest.isdigit():
            return True, int(rest), ""
        return True, None, rest
    if low == "chrome":
        return True, None, "password"
    return False, None, ""


def _scrub_secret(msg: str, secret: str) -> str:
    out = msg
    if secret:
        out = out.replace(secret, "[REDACTED]")
    return redact_secrets(out)


def _inject_desktop(secret: str, window: str, submit: bool) -> None:
    if window and window.lower() not in {"focused", "current", "active"}:
        desktop.focus_hwnd(desktop.find_window(window))
        time.sleep(0.12)
    desktop.kb.type(secret)
    if submit:
        desktop.press_combo("enter")
    time.sleep(0.08)


@tool(
    "fill_secret",
    "Resolve a password or username locally from a connected password manager (1Password, Bitwarden, "
    "Proton Pass) or the local Windows DPAPI vault and inject it directly into the focused desktop "
    "field or a Chrome element. The secret value is NEVER returned to you or logged. Always asks the user first.",
    {
        "entry_name": S("Credential entry name/title (or op:// / pass:// reference)"),
        "target": S(
            "Injection target: 'focused' (currently focused field), a Chrome element number (e.g. '3'), "
            "'chrome:<field label>' (e.g. 'chrome:Password'), or a window title to focus first"
        ),
        "field": S("Field to fill: 'password' (default) or 'username'", enum=["password", "username"]),
        "provider": S("Optional vault provider override: 'local_dpapi', '1password', 'bitwarden', or 'proton_pass'"),
        "submit": S("Press Enter / submit after filling (default false)", "boolean"),
    },
    ["entry_name", "target"],
    rung=1,
    risk=_fill_secret_risk,
    drives_ui=True,
    group="vault",
)
async def fill_secret(
    entry_name: str,
    target: str = "focused",
    field: str = "password",
    provider: str = "",
    submit: bool = False,
) -> Result:
    if type(submit) is not bool:
        raise ValueError("submit must be a boolean.")
    clean_entry = _clean_text(entry_name, 120)
    if not clean_entry:
        raise ValueError("entry_name is required.")
    clean_field = (field or "password").strip().lower()
    if clean_field not in {"password", "username"}:
        raise ValueError("field must be 'password' or 'username'.")

    used_provider, secret = await asyncio.to_thread(
        vault.resolve_secret,
        clean_entry,
        provider=provider,
        field=clean_field,
    )

    is_chrome, elem_id, elem_label = _parse_chrome_target(target)
    try:
        if is_chrome:
            inspected = await browser._inspect("type", elem_id, elem_label)
            challenge = browser.detect_challenge(inspected, context="inspect")
            # Block CAPTCHA and 2FA challenges even during credential fill;
            # password login walls are expected when the user explicitly confirmed fill_secret.
            if challenge and challenge.get("kind") in {"captcha", "2fa"}:
                return Result(await browser._notify_challenge(challenge), untrusted=True)
            await browser.bridge.call("type", ticket=inspected["ticket"], text=secret, submit=submit)
            guard = browser.classify_press_guard(inspected, "type")
            where = f" on {guard['domain']}" if guard["domain"] else ""
            log.info(
                "fill_secret injected %s for entry=%r via %s into Chrome target=%r%s",
                clean_field, clean_entry, used_provider, guard["label"], where,
            )
            return Result(
                f"Filled {clean_field} for '{clean_entry}' from {used_provider} into "
                f"Chrome field '{guard['label']}'{where}."
                + (" Submitted the form." if submit else "")
                + " (Secret value kept local and hidden.)",
                untrusted=True,
            )

        await asyncio.to_thread(_inject_desktop, secret, target.strip(), submit)
        target_desc = _target_description(target)
        log.info(
            "fill_secret injected %s for entry=%r via %s into %s",
            clean_field, clean_entry, used_provider, target_desc,
        )
        return Result(
            f"Filled {clean_field} for '{clean_entry}' from {used_provider} into {target_desc}."
            + (" Pressed Enter." if submit else "")
            + " (Secret value kept local and hidden.)",
            untrusted=False,
        )
    except Exception as exc:  # noqa: BLE001
        safe_err = _scrub_secret(str(exc), secret)
        raise RuntimeError(safe_err) from None
    finally:
        secret = ""
