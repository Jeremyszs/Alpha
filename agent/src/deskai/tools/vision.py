"""Rung 4: screenshots and pixel clicks, for custom-drawn apps and games."""

from __future__ import annotations

import base64
import io
import json
import re
import time

import mss
from PIL import Image
from pynput.mouse import Button, Controller

from .. import brain
from ..bus import bus
from ..config import settings
from .base import Result, S, tool

mouse = Controller()
MAX_W = 1280

# geometry of the last screenshot, so model coordinates map back to the screen
_last = {"left": 0, "top": 0, "scale": 1.0}


def capture() -> tuple[str, dict]:
    with mss.mss() as sct:
        # monitors[0] is the virtual desktop; the primary is not always monitors[1]
        screens = sct.monitors[1:]
        mon = next((m for m in screens if m.get("is_primary")), None) or \
            next((m for m in screens if m["left"] == 0 and m["top"] == 0), screens[0])
        shot = sct.grab(mon)
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    scale = min(1.0, MAX_W / img.width)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    geo = {"left": mon["left"], "top": mon["top"], "scale": scale, "w": img.width, "h": img.height}
    _last.update(geo)
    return base64.b64encode(buf.getvalue()).decode(), geo


def to_screen(x: float, y: float) -> tuple[int, int]:
    return (round(_last["left"] + x / _last["scale"]), round(_last["top"] + y / _last["scale"]))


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


@tool("screenshot", "Look at the screen. Use for questions about what is visible ('what does this "
      "error mean?') or before click_at. The image arrives in the next message.",
      rung=4)
def screenshot() -> Result:
    _needs_vision()
    b64, geo = capture()
    return Result(f"Screenshot {geo['w']}x{geo['h']} attached. Coordinates for click_at use this image.",
                  image_b64=b64, untrusted=True)


@tool("vision_click", "Find something on screen by description and click it. Last resort, after "
      "shortcuts and ui_inspect.",
      {"target": S("What to click, e.g. 'the blue Play button'"),
       "button": S("left|right", enum=["left", "right"]), "double": S("Double-click", "boolean")},
      ["target"], rung=4, drives_ui=True)
async def vision_click(target: str, button: str = "left", double: bool = False) -> str:
    _needs_vision()
    import asyncio
    b64, geo = await asyncio.to_thread(capture)
    answer = await brain.look(b64, (
        f"The image is {geo['w']}x{geo['h']} pixels. Find: {target}. "
        'Reply with JSON only: {"x": <int>, "y": <int>} for the center of it, '
        'or {"x": null, "y": null} if it is not visible.'))
    m = re.search(r"\{.*?\}", answer, re.S)
    data = json.loads(m.group(0)) if m else {}
    if data.get("x") is None:
        return f"Could not see '{target}' on screen."
    sx, sy = to_screen(float(data["x"]), float(data["y"]))
    await asyncio.to_thread(_click, sx, sy, button, double)
    return f"Clicked '{target}' at screen ({sx}, {sy})."


@tool("click_at", "Click at a point in the last screenshot's coordinates.",
      {"x": S("x in screenshot px", "number"), "y": S("y in screenshot px", "number"),
       "button": S("left|right", enum=["left", "right"]), "double": S("Double-click", "boolean")},
      ["x", "y"], rung=4, drives_ui=True)
def click_at(x: float, y: float, button: str = "left", double: bool = False) -> str:
    sx, sy = to_screen(x, y)
    _click(sx, sy, button, double)
    return f"Clicked at screen ({sx}, {sy})."


@tool("scroll", "Scroll the mouse wheel over the current pointer position or a screenshot point.",
      {"direction": S("up|down", enum=["up", "down"]), "amount": S("Notches, default 5", "integer"),
       "x": S("Optional x in screenshot px", "number"), "y": S("Optional y", "number")},
      ["direction"], rung=4, drives_ui=True)
def scroll(direction: str, amount: int = 5, x: float | None = None, y: float | None = None) -> str:
    if x is not None and y is not None:
        mouse.position = to_screen(x, y)
    mouse.scroll(0, amount if direction == "up" else -amount)
    return f"Scrolled {direction}."
