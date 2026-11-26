"""Tool registry. Each tool declares its schema, its rung on the control ladder,
and its risk tier. The executor (agent.py) enforces confirmation, not the model."""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

# A risk check returns a spoken confirmation question when the call needs a
# "yes" first, or None when it can run straight away.
RiskCheck = Callable[[dict[str, Any]], str | None]


@dataclass
class Result:
    text: str
    image_b64: str | None = None  # screenshot to show the model next turn
    untrusted: bool = False  # content came from a page, file or screen


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, Any]
    required: list[str]
    fn: Callable[..., Any]
    rung: int = 1
    risk: RiskCheck | None = None
    drives_ui: bool = False  # shows the edge glow while running
    com_thread: bool = False  # must run on the UI Automation thread
    group: str = "core"

    def schema(self) -> dict[str, Any]:
        return {"type": "function", "function": {
            "name": self.name,
            "description": self.description,
            "parameters": {"type": "object", "properties": self.params, "required": self.required},
        }}


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, params: dict[str, Any] | None = None,
         required: list[str] | None = None, *, rung: int = 1, risk: RiskCheck | str | None = None,
         drives_ui: bool = False, com_thread: bool = False, group: str = "core"):
    """Register a function as a tool. risk may be a fixed question string."""
    def wrap(fn):
        check: RiskCheck | None
        if isinstance(risk, str):
            check = lambda args, q=risk: q.format(**args)  # noqa: E731
        else:
            check = risk
        REGISTRY[name] = Tool(name, description, params or {}, required or [], fn, rung, check,
                              drives_ui, com_thread, group)
        return fn
    return wrap


def register(t: Tool) -> None:
    REGISTRY[t.name] = t


def unregister_prefix(prefix: str) -> None:
    for k in [k for k in REGISTRY if k.startswith(prefix)]:
        del REGISTRY[k]


def S(desc: str, type_: str = "string", **extra: Any) -> dict[str, Any]:
    """Shorthand for a parameter schema."""
    return {"type": type_, "description": desc, **extra}


# UI Automation (COM) must stay on one apartment thread.
def _com_init() -> None:
    import pythoncom
    pythoncom.CoInitializeEx(0)


COM_POOL = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="uia", initializer=_com_init)


async def invoke(t: Tool, args: dict[str, Any]) -> Result:
    if inspect.iscoroutinefunction(t.fn):
        out = await t.fn(**args)
    elif t.com_thread:
        out = await asyncio.get_running_loop().run_in_executor(COM_POOL, lambda: t.fn(**args))
    else:
        out = await asyncio.to_thread(t.fn, **args)
    if isinstance(out, Awaitable):
        out = await out
    return out if isinstance(out, Result) else Result(str(out))


_BROWSER_FG = ("chrome", "msedge", "edge", "firefox", "brave", "opera", "vivaldi", "arc")
_BROWSER_RE = re.compile(
    r"\b(web|website|tab|tabs|site|url|http|https|www|search|google|youtube|chrome|browser|link|page|bookmark|gmail|email)\b",
    re.I,
)
_FILES_RE = re.compile(
    r"\b(file|files|folder|folders|dir|directory|zip|unzip|tar|archive|extract|download|downloads|document|documents|"
    r"desktop|rename|delete|move|copy|read|write|create|trash|path|pdf|txt|csv|json)\b",
    re.I,
)
_CONTROLS_RE = re.compile(
    r"\b(volume|louder|quieter|softer|mute|unmute|sound|audio|speaker|brightness|brighter|dim|dimmer|dark|light|theme|"
    r"media|play|pause|resume|next track|previous track|skip|music|song|track|lock|battery|status|sleep|restart|reboot|"
    r"shutdown|shut down|sign out|log out|settings|wifi|wi-fi|bluetooth|night light)\b",
    re.I,
)
_MARKS_RE = re.compile(
    r"\b(show me|where is|where's|how do i|walk me through|what's missing|what is missing|what's wrong|what is wrong|"
    r"check this|point|mark|marks|next|done)\b",
    re.I,
)
_UI_RE = re.compile(
    r"\b(click|button|menu|tab|field|input|box|screen|screens|screenshot|monitor|monitors|display|displays|see|look|what's on|what is on|error|dialog|popup|"
    r"scroll|checkbox|toggle|select|dropdown|expand|icon|slider)\b",
    re.I,
)
_LEARNING_RE = re.compile(
    r"\b(skill|skills|guide|guides|adapter|macro|shortcut|remember|forget|memory|memories|"
    r"alias|aliases|fact|facts|save this|save how|"
    r"workflow|workflows|record|recording|watch me|routine|routines|automate|automation|run)\b",
    re.I,
)
_SCHEDULE_RE = re.compile(
    r"\b(timer|timers|remind|reminder|reminders|alarm|alarms|schedule|schedules|scheduled|"
    r"cron|weekday|weekdays|weekend|weekends|daily|weekly|hourly|countdown)\b",
    re.I,
)
_WATCH_RE = re.compile(
    r"\b(watch|watching|watcher|stop watching|notify me|tell me when|let me know when|"
    r"wait until|wait for|finishes|finish|stabilize|stabilizes)\b",
    re.I,
)
_VAULT_RE = re.compile(
    r"\b(password|passwords|passcode|secret|secrets|credential|credentials|vault|"
    r"1password|bitwarden|proton\s*pass|login|log\s*in|sign\s*in|autofill|fill\s+my)\b",
    re.I,
)


def _recent_tool_names(history: list[dict[str, Any]], turns: int = 3) -> set[str]:
    names: set[str] = set()
    user_turns = 0
    for msg in reversed(history):
        role = msg.get("role")
        if role == "assistant":
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                if isinstance(fn.get("name"), str):
                    names.add(fn["name"])
        elif role == "user" and isinstance(msg.get("content"), str):
            user_turns += 1
            if user_turns >= turns:
                break
    return names


def select_tools(
    command: str,
    foreground: str,
    history: list[dict[str, Any]],
    has_vision: bool,
    step: int,
    *,
    force_all: bool = False,
) -> list[Tool]:
    """Deterministically pick the active tool subset for this step."""
    allowed = [t for t in REGISTRY.values() if has_vision or (t.rung < 4 and t.group != "vision")]
    if step >= 2 or force_all:
        chosen = allowed
    else:
        groups: set[str] = {"core"}
        cmd = command or ""
        fg = (foreground or "").lower()
        recent = _recent_tool_names(history, turns=3)

        for name in recent:
            t = REGISTRY.get(name)
            if t is not None:
                groups.add(t.group)
            elif name.startswith("browser_"):
                groups.add("browser")

        if any(b in fg for b in _BROWSER_FG) or _BROWSER_RE.search(cmd):
            groups.add("browser")
        if "explorer.exe" in fg or "file explorer" in fg or _FILES_RE.search(cmd):
            groups.add("files")
        if _CONTROLS_RE.search(cmd):
            groups.add("system_controls")
        if _MARKS_RE.search(cmd):
            groups.add("marks")
            groups.add("uia")
            if has_vision:
                groups.add("vision")
        if _UI_RE.search(cmd):
            groups.add("uia")
            if has_vision:
                groups.add("vision")
        if _LEARNING_RE.search(cmd) or _SCHEDULE_RE.search(cmd) or _WATCH_RE.search(cmd):
            groups.add("learning")
        if _VAULT_RE.search(cmd):
            groups.add("vault")
        if re.search(r"\bmcp\b", cmd, re.I):
            groups.add("mcp")

        chosen = [t for t in allowed if t.group in groups]

    return sorted(chosen, key=lambda t: (0 if t.group == "core" else 1, t.group, t.name))
