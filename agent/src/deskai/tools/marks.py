"""Show me: draw rings, step numbers and short notes on the user's screen.

A mark is placed, most accurate first, by a ui_inspect id (real control bounds),
by a box or point in the last screenshot, or by a description found with vision.
The overlay draws them in physical screen pixels on the primary monitor.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import re
import threading
from typing import Any, Callable

from .. import brain
from ..bus import bus
from ..config import settings
from . import uia, vision
from .base import COM_POOL, S, tool

POINT_SIZE = 44  # a point mark becomes a ring this many px wide
LIFE = 60.0  # seconds before marks fade on their own
HIT_PAD = 8  # a click this close to a ring counts as clicking it
AUTO_NEXT_SETTLE = 0.6  # seconds after clicking a marked control before auto-advancing

# Registered by Agent.run() to trigger a continuation turn when auto_next=True.
on_auto_next: Callable[[list[dict[str, Any]]], None] | None = None
_advance_timer: threading.Timer | None = None
_advance_lock = threading.Lock()


def _cancel_advance() -> None:
    global _advance_timer
    with _advance_lock:
        if _advance_timer is not None:
            _advance_timer.cancel()
            _advance_timer = None


def _schedule_advance(
    clicked: list[dict[str, Any]],
    callback: Callable[[list[dict[str, Any]]], None],
    delay: float = AUTO_NEXT_SETTLE,
) -> None:
    global _advance_timer

    def _fire() -> None:
        global _advance_timer
        with _advance_lock:
            _advance_timer = None
        callback(clicked)

    with _advance_lock:
        if _advance_timer is not None:
            _advance_timer.cancel()
        timer = threading.Timer(delay, _fire)
        timer.daemon = True
        _advance_timer = timer
        timer.start()


class _Watcher:
    """Takes marks down once they stop being true or useful.

    - The user clicks inside a mark: that mark is done and goes.
    - The user scrolls, or a marked window moves, resizes or minimizes: the
      rings would point at the wrong place, so all go.
    - The user switches to some other window: they moved on, so all go.
    - Nothing happens for LIFE seconds: all go.
    """

    def __init__(
        self,
        items: list[dict[str, Any]],
        *,
        auto_next: bool = False,
        on_advance: Callable[[list[dict[str, Any]]], None] | None = None,
        start_thread: bool = True,
    ) -> None:
        self.items = {m["id"]: m for m in items}
        self.boxes = {m["id"]: (m["x"], m["y"], m["w"], m["h"]) for m in items}
        self.auto_next = auto_next
        self.on_advance = on_advance
        self._advanced = False
        user32 = ctypes.windll.user32
        user32.WindowFromPoint.restype = ctypes.c_void_p
        user32.GetAncestor.restype = ctypes.c_void_p
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        self.windows: dict[int, tuple] = {}
        for x, y, w, h in self.boxes.values():
            hwnd = _root_at(x + w // 2, y + h // 2)
            if hwnd:
                self.windows[hwnd] = _rect(hwnd)
        fg = user32.GetForegroundWindow()
        self.allowed = set(self.windows) | ({fg} if fg else set())
        self._lock = threading.Lock()
        self.stop = threading.Event()
        self.listener = None
        if start_thread:
            threading.Thread(target=self._run, name="marks-watch", daemon=True).start()

    def _remove(self, ids: list[int]) -> None:
        with self._lock:
            for i in ids:
                self.boxes.pop(i, None)
            remaining = bool(self.boxes)
        if remaining:
            bus.emit("marks_remove", ids=ids)
        else:
            self.close(clear=True)

    def _on_click(self, x: int, y: int, _button, pressed: bool) -> None:
        if not pressed or self.stop.is_set():
            return
        with self._lock:
            hit = [i for i, (bx, by, bw, bh) in self.boxes.items()
                   if bx - HIT_PAD <= x <= bx + bw + HIT_PAD and by - HIT_PAD <= y <= by + bh + HIT_PAD]
            clicked = [self.items[i] for i in hit if i in self.items] if hit else []
        if hit:
            self._remove(hit)
            with self._lock:
                should_advance = self.auto_next and self.on_advance and not self._advanced and not self.boxes
                if should_advance:
                    self._advanced = True
            if should_advance:
                _schedule_advance(clicked, self.on_advance)
        else:
            # a click on some other window counts as moving on; the poll below
            # sees the focus change, so nothing else to do here
            pass

    def _on_scroll(self, *_args) -> None:
        if not self.stop.is_set():
            self.close(clear=True)

    def _run(self) -> None:
        import time

        from pynput.mouse import Listener

        with self._lock:
            if self.stop.is_set():
                return
            listener = Listener(on_click=self._on_click, on_scroll=self._on_scroll)
            self.listener = listener
            listener.start()
        try:
            user32 = ctypes.windll.user32
            deadline = time.monotonic() + LIFE
            away_since = 0.0
            while not self.stop.wait(0.25):
                if time.monotonic() > deadline:
                    return self.close(clear=True)
                for hwnd, rect in self.windows.items():
                    if _rect(hwnd) != rect or user32.IsIconic(ctypes.c_void_p(hwnd)):
                        return self.close(clear=True)
                fg = user32.GetForegroundWindow()
                # a short grace period, so a flicker through the taskbar or a tooltip is not "moved on"
                if fg and fg not in self.allowed and not _is_shell(fg):
                    away_since = away_since or time.monotonic()
                    if time.monotonic() - away_since > 0.6:
                        return self.close(clear=True)
                else:
                    away_since = 0.0
        finally:
            try:
                listener.stop()
            except Exception:  # noqa: BLE001
                pass

    def close(self, clear: bool = False) -> None:
        with self._lock:
            if self.stop.is_set():
                return
            self.stop.set()
            listener = self.listener
        if listener:
            try:
                listener.stop()
            except Exception:  # noqa: BLE001
                pass
        if clear:
            bus.emit("marks", items=[])


_watch: _Watcher | None = None


def _root_at(x: int, y: int) -> int:
    """The top-level window under a screen point (the click-through overlay is skipped)."""
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    child = user32.WindowFromPoint(wintypes.POINT(x, y))
    if not child:
        return 0
    return user32.GetAncestor(ctypes.c_void_p(child), 2) or 0  # GA_ROOT


def _rect(hwnd: int) -> tuple:
    r = (ctypes.c_long * 4)()
    ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(hwnd), r)
    return tuple(r)


def _is_shell(hwnd: int) -> bool:
    buf = ctypes.create_unicode_buffer(64)
    ctypes.windll.user32.GetClassNameW(ctypes.c_void_p(hwnd), buf, 64)
    return buf.value in {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "tooltips_class32", "#32768"}


def _stop_watch() -> None:
    global _watch
    _cancel_advance()
    if _watch:
        _watch.close()
        _watch = None


def _virtual_desktop() -> tuple[int, int, int, int]:
    """Virtual desktop bounds (left, top, width, height) in physical px across all monitors."""
    user32 = ctypes.windll.user32
    vx = int(user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
    vy = int(user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
    vw = int(user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    vh = int(user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
    if vw <= 0 or vh <= 0:
        return 0, 0, int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    return vx, vy, vw, vh


def _uia_box(idx: int) -> tuple[int, int, int, int]:
    el = uia._cache.get(int(idx))
    if el is None:
        raise LookupError(f"no control {idx}; run ui_inspect again")
    r = el.rectangle()
    return r.left, r.top, r.right - r.left, r.bottom - r.top


async def _vision_box(target: str) -> tuple[int, int, int, int]:
    if not settings.vision:
        raise RuntimeError("vision is off, so describe-to-find is unavailable; use ui_inspect ids")
    b64, geo = await asyncio.to_thread(vision.capture)
    answer = await brain.look(b64, (
        f"The image is {geo['w']}x{geo['h']} pixels. Find: {target}. "
        'Reply with JSON only: {"left": int, "top": int, "right": int, "bottom": int} '
        'for a tight box around it, or {"left": null} if it is not visible.'))
    m = re.search(r"\{.*?\}", answer, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict) or any(data.get(k) is None for k in ("left", "top", "right", "bottom")):
        raise LookupError("not visible on screen")
    x1, y1 = vision.to_screen(float(data["left"]), float(data["top"]), geo=geo)
    x2, y2 = vision.to_screen(float(data["right"]), float(data["bottom"]), geo=geo)
    return x1, y1, max(1, x2 - x1), max(1, y2 - y1)


def _shot_box(m: dict[str, Any]) -> tuple[int, int, int, int]:
    x, y = vision.to_screen(float(m["x"]), float(m["y"]))
    w, h = m.get("w"), m.get("h")
    if w and h:
        scale = vision._last["scale"] or 1.0
        return x, y, round(float(w) / scale), round(float(h) / scale)
    half = POINT_SIZE // 2
    return x - half, y - half, POINT_SIZE, POINT_SIZE


async def _place(m: dict[str, Any]) -> tuple[int, int, int, int]:
    if m.get("id") is not None:
        return await asyncio.get_running_loop().run_in_executor(COM_POOL, _uia_box, m["id"])
    if m.get("x") is not None and m.get("y") is not None:
        return _shot_box(m)
    if m.get("target"):
        return await _vision_box(str(m["target"]))
    raise ValueError("give id, x and y, or target")


MARK = {"type": "object", "properties": {
    "id": S("Control number from ui_inspect or an annotated screenshot (most accurate)", "integer"),
    "x": S("Left of a box, or a point, in last screenshot px", "number"),
    "y": S("Top of a box, or a point, in last screenshot px", "number"),
    "w": S("Box width in screenshot px; omit for a point", "number"),
    "h": S("Box height in screenshot px", "number"),
    "target": S("Description to find with vision when there is no id or screenshot"),
    "label": S("Badge text, usually the step number like '1'"),
    "note": S("Short note shown beside it, max 80 chars"),
    "tone": S("point: show where; problem: something missing or wrong", enum=["point", "problem"]),
}}


@tool("mark_screen", "Draw rings, step numbers and notes on the user's screen to show them "
      "something. Replaces earlier marks. Use for 'show me', step-by-step help, and pointing out "
      "what is missing or wrong.",
      {"marks": S("Things to mark", "array", items=MARK),
       "auto_next": S("In a multi-step teaching walkthrough, automatically inspect and mark the next step after the user clicks the marked control (default false)", "boolean")},
      ["marks"], group="marks")
async def mark_screen(marks: list[dict[str, Any]], auto_next: bool = False) -> str:
    vx, vy, vw, vh = _virtual_desktop()
    items: list[dict[str, Any]] = []
    done: list[str] = []
    failed: list[str] = []
    for i, m in enumerate(marks[:8], 1):
        name = str(m.get("label") or m.get("note") or m.get("target") or f"mark {i}")[:40]
        try:
            x, y, w, h = await _place(m)
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{name} ({exc})")
            continue
        if x + w <= vx or y + h <= vy or x >= vx + vw or y >= vy + vh:
            failed.append(f"{name} (its window is minimized or off screen; bring it up first)")
            continue
        items.append({"id": i, "x": x, "y": y, "w": w, "h": h,
                      "label": str(m.get("label") or "")[:4],
                      "note": str(m.get("note") or "")[:80],
                      "tone": "problem" if m.get("tone") == "problem" else "point"})
        done.append(name)
    global _watch
    _stop_watch()
    bus.emit("marks", items=items)
    if items:
        has_point = any(m["tone"] == "point" for m in items)
        _watch = _Watcher(
            items,
            auto_next=bool(auto_next and has_point),
            on_advance=on_auto_next,
        )
    out = f"Marked: {', '.join(done)}." if done else "Nothing marked."
    if failed:
        out += f" Could not mark: {'; '.join(failed)}."
    return out


@tool("clear_marks", "Remove the marks from the user's screen.", group="marks")
def clear_marks() -> str:
    _stop_watch()
    bus.emit("marks", items=[])
    return "Marks cleared."
