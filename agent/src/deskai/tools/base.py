"""Tool registry. Each tool declares its schema, its rung on the control ladder,
and its risk tier. The executor (agent.py) enforces confirmation, not the model."""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
from dataclasses import dataclass, field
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

    def schema(self) -> dict[str, Any]:
        return {"type": "function", "function": {
            "name": self.name,
            "description": self.description,
            "parameters": {"type": "object", "properties": self.params, "required": self.required},
        }}


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, params: dict[str, Any] | None = None,
         required: list[str] | None = None, *, rung: int = 1, risk: RiskCheck | str | None = None,
         drives_ui: bool = False, com_thread: bool = False):
    """Register a function as a tool. risk may be a fixed question string."""
    def wrap(fn):
        check: RiskCheck | None
        if isinstance(risk, str):
            check = lambda args, q=risk: q.format(**args)  # noqa: E731
        else:
            check = risk
        REGISTRY[name] = Tool(name, description, params or {}, required or [], fn, rung, check,
                              drives_ui, com_thread)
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
