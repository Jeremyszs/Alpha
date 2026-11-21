"""Rung 3: Windows UI Automation. Read named controls as text and operate them."""

from __future__ import annotations

from typing import Any

from .base import S, tool
from .desktop import find_window, focus_hwnd

_cache: dict[int, Any] = {}  # element id -> pywinauto wrapper, valid until the next ui_inspect

INTERESTING = {"Button", "Edit", "MenuItem", "TabItem", "ListItem", "TreeItem", "CheckBox",
               "RadioButton", "ComboBox", "Hyperlink", "Document", "Text", "SplitButton",
               "MenuBar", "Menu", "DataItem", "Slider", "ToolBar"}


def _desktop():
    from pywinauto import Desktop
    return Desktop(backend="uia")


@tool("ui_inspect", "List the controls of a window (buttons, fields, menus, tabs) as numbered "
      "items. Use when there is no keyboard shortcut. Then act with ui_act.",
      {"window": S("Title or app"), "filter": S("Only controls whose name contains this")},
      ["window"], rung=3, com_thread=True)
def ui_inspect(window: str, filter: str = "") -> str:
    hwnd = find_window(window)
    win = _desktop().window(handle=hwnd)
    _cache.clear()
    lines: list[str] = []
    f = filter.lower()
    for el in win.descendants():
        info = el.element_info
        ctype = info.control_type or ""
        name = (info.name or "").strip()
        if ctype not in INTERESTING or (not name and ctype not in {"Edit", "Document", "ComboBox"}):
            continue
        if f and f not in name.lower():
            continue
        if not el.is_visible():
            continue
        idx = len(_cache) + 1
        _cache[idx] = el
        extra = ""
        if ctype in {"Edit", "ComboBox"}:
            try:
                extra = f' value="{str(el.get_value() or "")[:40]}"'
            except Exception:  # noqa: BLE001
                pass
        lines.append(f"[{idx}] {ctype} \"{name[:60]}\"{extra}")
        if idx >= 120:
            lines.append("... (truncated; use filter)")
            break
    return f"{win.window_text()}\n" + ("\n".join(lines) or "No named controls found; try vision.")


@tool("ui_act", "Operate a control listed by ui_inspect: click, double_click, set_text, "
      "toggle, select, expand, focus.",
      {"id": S("Item number from ui_inspect", "integer"),
       "action": S("Action", enum=["click", "double_click", "set_text", "toggle", "select", "expand", "focus"]),
       "text": S("Text for set_text")}, ["id", "action"], rung=3, drives_ui=True, com_thread=True)
def ui_act(id: int, action: str, text: str = "") -> str:
    el = _cache.get(int(id))
    if el is None:
        raise LookupError("Unknown id. Run ui_inspect again; ids reset each time.")
    top = el.top_level_parent()
    focus_hwnd(top.handle)
    name = el.element_info.name
    if action == "click":
        try:
            el.invoke()
        except Exception:  # noqa: BLE001 - not every control supports Invoke
            el.click_input()
    elif action == "double_click":
        el.double_click_input()
    elif action == "set_text":
        try:
            el.set_edit_text(text)
        except Exception:  # noqa: BLE001
            el.click_input()
            el.type_keys("^a{BACKSPACE}" + text, with_spaces=True, with_newlines=True)
    elif action == "toggle":
        el.toggle()
    elif action == "select":
        el.select()
    elif action == "expand":
        el.expand()
    elif action == "focus":
        el.set_focus()
    return f"{action} on \"{name}\" done."
