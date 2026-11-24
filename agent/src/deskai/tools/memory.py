"""Agent tools for personal memory & aliases (all in 'learning' group)."""

from __future__ import annotations

from .. import memory as mem
from ..bus import bus
from .base import Result, S, tool


def _broadcast_memory() -> None:
    try:
        bus.emit("memory", items=mem.list_memories())
    except Exception:  # noqa: BLE001
        pass


@tool(
    "remember_fact",
    "Save or update a personal memory, preference, or alias (e.g. 'work folder' -> 'C:\\Projects\\acme', "
    "'favorite browser' -> 'Chrome'). Call when the user says 'remember that...' or asks you to remember a fact or alias.",
    {
        "key": S("Short label or alias name, e.g. 'work folder', 'boss email', 'preferred music app'"),
        "value": S("The fact, path, contact, or preference value to remember"),
        "category": S(
            "Category for organization: general, alias, preference, path, contact, or app",
            enum=list(mem.VALID_CATEGORIES),
        ),
    },
    ["key", "value"],
    group="learning",
)
def remember_fact_tool(key: str, value: str, category: str = "general") -> str:
    saved = mem.save_memory(key=key, value=value, category=category)
    _broadcast_memory()
    return f"Remembered [{saved['category']}] {saved['key']}."


@tool(
    "forget_fact",
    "Remove a saved personal memory or alias by its key or id. Call when the user says 'forget...' or asks to delete a remembered fact.",
    {
        "key": S("The memory key or id to forget"),
    },
    ["key"],
    group="learning",
)
def forget_fact_tool(key: str) -> str:
    try:
        removed = mem.delete_memory(key)
    except KeyError:
        return f"No memory found matching '{key}'."
    _broadcast_memory()
    return f"Forgot '{removed['key']}'."


@tool(
    "list_memories",
    "List saved personal memories and aliases, optionally filtered by category or search query.",
    {
        "category": S("Optional category filter (general, alias, preference, path, contact, app)"),
        "query": S("Optional search term matching key, value, or category"),
    },
    group="learning",
)
def list_memories_tool(category: str = "", query: str = "") -> Result:
    items = mem.list_memories(category=category, query=query)
    if not items:
        return Result("No saved memories yet.", untrusted=True)
    lines = [
        f"- [{item['category']}] {item['key']}: {item['value']} (id: {item['id']})"
        for item in items
    ]
    return Result("\n".join(lines), untrusted=True)
