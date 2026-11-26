"""Rung 4: screenshots and pixel clicks, for custom-drawn apps and games."""

from __future__ import annotations

import base64
import io
import json
import re
import time

import mss
from PIL import Image, ImageDraw, ImageFont
from pynput.mouse import Button, Controller

from .. import brain
from ..bus import bus
from ..config import settings
from . import desktop, uia
from .base import Result, S, tool

mouse = Controller()
MAX_W = 1280

# geometry of the last screenshot, so model coordinates map back to the screen
_last = {"left": 0, "top": 0, "scale": 1.0}


def _is_primary(m: dict) -> bool:
    return bool(m.get("is_primary")) or (m.get("left") == 0 and m.get("top") == 0)


def _ordered_screens(screens: list[dict]) -> list[dict]:
    """Order monitors with primary as 1, then secondaries left-to-right, top-to-bottom."""
    return sorted(screens, key=lambda m: (not _is_primary(m), m.get("left", 0), m.get("top", 0)))


def _primary_monitor(screens: list[dict]) -> dict:
    return _ordered_screens(screens)[0]


def _active_monitor_rect() -> tuple[int, int, int, int] | None:
    try:
        hwnd = desktop.win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        return desktop.monitor_info_for_window(int(hwnd))["monitor"]
    except Exception:  # noqa: BLE001
        return None


def _select_monitor(screens: list[dict], virtual: dict, monitor: str = "active") -> dict:
    ordered = _ordered_screens(screens)
    key = str(monitor or "active").strip().lower()
    if key == "all":
        return virtual
    if key == "primary":
        return ordered[0]
    if key.isdigit():
        idx = int(key)
        if 1 <= idx <= len(ordered):
            return ordered[idx - 1]
        raise ValueError(f"Monitor {idx} not found (available: 1..{len(ordered)}).")
    if key == "active":
        rect = _active_monitor_rect()
        if rect is not None:
            left, top, right, bottom = rect
            w, h = right - left, bottom - top
            for m in ordered:
                if m["left"] == left and m["top"] == top and m["width"] == w and m["height"] == h:
                    return m
            cx, cy = (left + right) // 2, (top + bottom) // 2
            for m in ordered:
                if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
                    return m
        return ordered[0]
    raise ValueError(f"Unknown monitor option '{monitor}'. Use 'active', 'primary', 'all', or a 1-based index.")


def _grab_image(monitor: str = "active") -> tuple[Image.Image, dict]:
    with mss.mss() as sct:
        # monitors[0] is the virtual desktop; monitors[1:] are individual screens
        virtual = sct.monitors[0]
        screens = sct.monitors[1:] or [virtual]
        mon = _select_monitor(screens, virtual, monitor)
        shot = sct.grab(mon)
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    scale = min(1.0, MAX_W / img.width)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    geo = {
        "left": mon["left"],
        "top": mon["top"],
        "scale": scale,
        "w": img.width,
        "h": img.height,
        "monitor": monitor,
        "monitor_count": len(screens),
    }
    _last.update(geo)
    return img, geo


def _encode_png(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def capture(monitor: str = "active") -> tuple[str, dict]:
    img, geo = _grab_image(monitor=monitor)
    return _encode_png(img), geo


def to_screen(x: float, y: float, geo: dict | None = None) -> tuple[int, int]:
    g = geo or _last
    return (round(g["left"] + x / g["scale"]), round(g["top"] + y / g["scale"]))


def screen_to_image(sx: float, sy: float, geo: dict | None = None) -> tuple[float, float]:
    g = geo or _last
    return ((sx - g["left"]) * g["scale"], (sy - g["top"]) * g["scale"])


def annotate_image(img: Image.Image, controls: list[dict], geo: dict) -> tuple[Image.Image, str]:
    """Draw numbered Set-of-Mark boxes [1], [2], ... onto img and return (annotated_img, legend)."""
    out = img.copy()
    draw = ImageDraw.Draw(out)
    font = ImageFont.load_default()
    legend: list[str] = []
    accent = (37, 99, 235)
    for ctrl in controls:
        left, top, right, bottom = ctrl["rect"]
        x1, y1 = screen_to_image(left, top, geo)
        x2, y2 = screen_to_image(right, bottom, geo)
        if x2 <= 0 or y2 <= 0 or x1 >= out.width or y1 >= out.height:
            continue
        if (x2 - x1) < 2 or (y2 - y1) < 2:
            continue
        cx1 = max(0, min(out.width - 1, round(x1)))
        cy1 = max(0, min(out.height - 1, round(y1)))
        cx2 = max(0, min(out.width - 1, round(x2)))
        cy2 = max(0, min(out.height - 1, round(y2)))
        draw.rectangle([cx1, cy1, cx2, cy2], outline=accent, width=2)

        label = str(ctrl["id"])
        tb = draw.textbbox((0, 0), label, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        bw, bh = tw + 6, th + 4
        bx = max(0, min(cx1, out.width - bw))
        by = cy1 - bh if cy1 >= bh else cy1
        by = max(0, min(by, out.height - bh))
        draw.rectangle([bx, by, bx + bw, by + bh], fill=accent)
        draw.text((bx + 3, by + 1), label, fill=(255, 255, 255), font=font)

        name = ctrl.get("name") or ""
        ctype = ctrl.get("type") or "Control"
        legend.append(f'[{ctrl["id"]}] {ctype} "{name}"')
    return out, "\n".join(legend)


def _click(sx: int, sy: int, button: str = "left", double: bool = False) -> None:
    bus.emit("ghost", x=sx, y=sy)
    time.sleep(0.35)  # let the user see where it is about to click
    mouse.position = (sx, sy)
    time.sleep(0.05)
    mouse.click(Button.right if button == "right" else Button.left, 2 if double else 1)
    bus.emit("ghost", x=-1, y=-1)


def _needs_vision() -> None:
    if not settings.vision:
        raise RuntimeError("Vision is turned off for this model (DESKAI_VISION=0).")


@tool("screenshot", "Look at any connected screen/monitor. Draws numbered boxes [1], [2], ... on interactive controls "
      "by default so you can call ui_act(id=...) or mark_screen(marks=[{\"id\": ...}]) directly. "
      "Set annotate=false for a clean image. Pass monitor='2' for the second monitor, '1' for primary, 'all' for all monitors, "
      "or 'active' (default) for the foreground window's monitor. The image arrives in the next message.",
      {"annotate": S("Overlay numbered control boxes (default true)", "boolean"),
       "monitor": S("Which monitor: 'active' (default), '1' (primary), '2' (second monitor), ..., 'primary', or 'all'")},
      rung=4, group="vision")
def screenshot(annotate: bool = True, monitor: str = "active") -> Result:
    _needs_vision()
    img, geo = _grab_image(monitor=monitor)
    legend = ""
    if annotate:
        try:
            controls = uia.foreground_controls()
        except Exception:  # noqa: BLE001
            controls = []
        if controls:
            img, legend = annotate_image(img, controls, geo)
    b64 = _encode_png(img)
    mon_label = geo.get("monitor", monitor)
    mon_count = geo.get("monitor_count")
    count_note = f"; {mon_count} monitors connected" if mon_count and mon_count > 1 else ""
    header = f"Screenshot {geo['w']}x{geo['h']} (monitor={mon_label}{count_note}) attached."
    if legend:
        text = (
            f"{header} Numbered boxes match foreground controls; use ui_act(id=...) or "
            f'mark_screen(marks=[{{"id": ...}}]) directly, or click_at(x, y) for unlabeled UI.\n'
            f"Controls:\n{legend}"
        )
    else:
        text = f"{header} Coordinates for click_at use this image."
    return Result(text, image_b64=b64, untrusted=True)


@tool("vision_click", "Find something on screen by description and click it. Last resort, after "
      "shortcuts and ui_inspect.",
      {"target": S("What to click, e.g. 'the blue Play button'"),
       "button": S("left|right", enum=["left", "right"]), "double": S("Double-click", "boolean"),
       "monitor": S("Which monitor: 'active' (default), '1' (primary), '2' (second monitor), ..., or 'all'")},
      ["target"], rung=4, drives_ui=True, group="vision")
async def vision_click(target: str, button: str = "left", double: bool = False, monitor: str = "active") -> str:
    _needs_vision()
    import asyncio
    b64, geo = await asyncio.to_thread(capture, monitor)
    answer = await brain.look(b64, (
        f"The image is {geo['w']}x{geo['h']} pixels. Find: {target}. "
        'Reply with JSON only: {"x": <int>, "y": <int>} for the center of it, '
        'or {"x": null, "y": null} if it is not visible.'))
    m = re.search(r"\{.*?\}", answer, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict) or data.get("x") is None or data.get("y") is None:
        return f"Could not see '{target}' on screen."
    sx, sy = to_screen(float(data["x"]), float(data["y"]), geo=geo)
    await asyncio.to_thread(_click, sx, sy, button, double)
    return f"Clicked '{target}' at screen ({sx}, {sy})."


@tool("click_at", "Click at a point in the last screenshot's coordinates.",
      {"x": S("x in screenshot px", "number"), "y": S("y in screenshot px", "number"),
       "button": S("left|right", enum=["left", "right"]), "double": S("Double-click", "boolean")},
      ["x", "y"], rung=4, drives_ui=True, group="vision")
def click_at(x: float, y: float, button: str = "left", double: bool = False) -> str:
    sx, sy = to_screen(x, y)
    _click(sx, sy, button, double)
    return f"Clicked at screen ({sx}, {sy})."


@tool("scroll", "Scroll the mouse wheel over the current pointer position or a screenshot point.",
      {"direction": S("up|down", enum=["up", "down"]), "amount": S("Notches, default 5", "integer"),
       "x": S("Optional x in screenshot px", "number"), "y": S("Optional y", "number")},
      ["direction"], rung=4, drives_ui=True, group="vision")
def scroll(direction: str, amount: int = 5, x: float | None = None, y: float | None = None) -> str:
    if x is not None and y is not None:
        mouse.position = to_screen(x, y)
    mouse.scroll(0, amount if direction == "up" else -amount)
    return f"Scrolled {direction}."
