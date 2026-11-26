"""Rung 3: Windows UI Automation. Read named controls as text and operate them."""

from __future__ import annotations

import time
from typing import Any

import win32gui

from .base import COM_POOL, Result, S, tool
from .desktop import find_window, focus_hwnd, foreground_info

_cache: dict[int, Any] = {}  # element id -> pywinauto wrapper, valid until the next ui_inspect

INTERESTING = {"Button", "Edit", "MenuItem", "TabItem", "ListItem", "TreeItem", "CheckBox",
               "RadioButton", "ComboBox", "Hyperlink", "Document", "Text", "SplitButton",
               "MenuBar", "Menu", "DataItem", "Slider", "ToolBar"}
INTERACTIVE = INTERESTING - {"Text", "MenuBar", "ToolBar"}


def _desktop():
    from pywinauto import Desktop
    return Desktop(backend="uia")


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    area_a = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
    area_b = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _collect_foreground_controls(max_items: int = 60) -> list[dict[str, Any]]:
    """Collect visible interactive controls of the foreground window (must run on COM_POOL)."""
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return []
    win = _desktop().window(handle=hwnd)
    _cache.clear()
    items: list[dict[str, Any]] = []
    for el in win.descendants():
        info = el.element_info
        ctype = info.control_type or ""
        name = (info.name or "").strip()
        if ctype not in INTERACTIVE or (not name and ctype not in {"Edit", "Document", "ComboBox"}):
            continue
        try:
            if not el.is_visible():
                continue
            r = el.rectangle()
        except Exception:  # noqa: BLE001
            continue
        rect = (int(r.left), int(r.top), int(r.right), int(r.bottom))
        if rect[2] - rect[0] < 6 or rect[3] - rect[1] < 6:
            continue
        if any(_iou(rect, prev["rect"]) > 0.65 for prev in items):
            continue
        idx = len(_cache) + 1
        _cache[idx] = el
        items.append({"id": idx, "type": ctype, "name": name[:60], "rect": rect})
        if len(items) >= max_items:
            break
    return items


def foreground_controls(max_items: int = 60, timeout: float = 4.0) -> list[dict[str, Any]]:
    """Return foreground window controls with physical rects via COM_POOL."""
    return COM_POOL.submit(_collect_foreground_controls, max_items).result(timeout=timeout)


@tool("ui_inspect", "List the controls of a window (buttons, fields, menus, tabs) as numbered "
      "items. Use when there is no keyboard shortcut. Then act with ui_act.",
      {"window": S("Title or app"), "filter": S("Only controls whose name contains this")},
      ["window"], rung=3, com_thread=True, group="uia")
def ui_inspect(window: str, filter: str = "") -> Result:
    hwnd = find_window(window)
    win = _desktop().window(handle=hwnd)
    _cache.clear()
    lines: list[str] = []
    f = filter.lower()
    for el in win.descendants():
        try:
            info = el.element_info
            ctype = info.control_type or ""
            name = (info.name or "").strip()
            if ctype not in INTERESTING or (not name and ctype not in {"Edit", "Document", "ComboBox"}):
                continue
            if f and f not in name.lower():
                continue
            if not el.is_visible():
                continue
        except Exception:  # noqa: BLE001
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
    return Result(f"{win.window_text()}\n" + ("\n".join(lines) or "No named controls found; try vision."), untrusted=True)


@tool("ui_act", "Operate a control listed by ui_inspect: click, double_click, set_text, "
      "toggle, select, expand, focus.",
      {"id": S("Item number from ui_inspect", "integer"),
       "action": S("Action", enum=["click", "double_click", "set_text", "toggle", "select", "expand", "focus"]),
       "text": S("Text for set_text")}, ["id", "action"], rung=3, drives_ui=True, com_thread=True, group="uia")
def ui_act(id: int, action: str, text: str = "") -> Result:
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
            from .desktop import kb
            el.click_input()
            el.type_keys("^a{BACKSPACE}")
            kb.type(text)
    elif action == "toggle":
        el.toggle()
    elif action == "select":
        el.select()
    elif action == "expand":
        el.expand()
    elif action == "focus":
        el.set_focus()
    else:
        raise ValueError(f"Unknown action: {action}")

    time.sleep(0.1)
    details: list[str] = []
    if action == "set_text":
        try:
            val = el.get_value()
            if val is not None:
                details.append(f'value="{str(val)[:80]}"')
        except Exception:  # noqa: BLE001
            pass
    elif action == "toggle":
        try:
            tstate = el.get_toggle_state()
            label = {0: "off", 1: "on", 2: "indeterminate"}.get(tstate, str(tstate))
            details.append(f"toggle={label}")
        except Exception:  # noqa: BLE001
            pass
    details.append(f"foreground={foreground_info()}")
    return Result(f'{action} on "{name}" done ({", ".join(details)}).', untrusted=True)
