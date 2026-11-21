"""uv run deskai-probe: check what the configured endpoint supports.

Tests streaming, native tool calling and vision, then prints the .env values to use.
"""

from __future__ import annotations

import asyncio
import base64
import io
import time

from PIL import Image

from .brain import client
from .config import settings


def _red_square() -> str:
    img = Image.new("RGB", (64, 64), (220, 30, 30))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


async def _stream() -> tuple[bool, float]:
    t0 = time.perf_counter()
    first = None
    stream = await client.chat.completions.create(
        model=settings.model, stream=True,
        messages=[{"role": "user", "content": "Say: ready."}])
    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content and first is None:
            first = time.perf_counter() - t0
    return first is not None, first or 0.0


async def _tools() -> bool:
    resp = await client.chat.completions.create(
        model=settings.model,
        messages=[{"role": "user", "content": "Open Notepad."}],
        tools=[{"type": "function", "function": {
            "name": "open_app", "description": "Launch an app",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}},
                           "required": ["name"]}}}])
    calls = resp.choices[0].message.tool_calls or []
    return any(c.function.name == "open_app" for c in calls)


async def _vision() -> bool:
    resp = await client.chat.completions.create(
        model=settings.vision_model_name,
        messages=[{"role": "user", "content": [
            {"type": "text", "text": "What color is this square? One word."},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_red_square()}"}}]}])
    return "red" in (resp.choices[0].message.content or "").lower()


async def check_all() -> dict[str, dict]:
    """{"streaming": {"ok": bool, "detail": str}, "tool calling": ..., "vision": ...}"""
    results: dict[str, dict] = {}
    for name, fn in (("streaming", _stream), ("tool calling", _tools), ("vision", _vision)):
        try:
            out = await fn()
            ok = out[0] if isinstance(out, tuple) else out
            detail = f"first token {out[1]:.2f}s" if isinstance(out, tuple) and ok else ("" if ok else "not supported")
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {str(exc).splitlines()[0][:120]}"
        results[name] = {"ok": bool(ok), "detail": detail}
    return results


async def run() -> None:
    print(f"endpoint {settings.base_url}  model {settings.model}")
    results = await check_all()
    for name, r in results.items():
        print(f"  {'ok  ' if r['ok'] else 'FAIL'} {name}  {r['detail']}")
    print("\nSuggested .env:")
    print(f"DESKAI_TOOL_MODE={'native' if results['tool calling']['ok'] else 'json'}")
    print(f"DESKAI_VISION={1 if results['vision']['ok'] else 0}")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
