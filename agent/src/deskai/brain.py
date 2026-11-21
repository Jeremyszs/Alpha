"""The only file that knows about the model provider.

think(messages, tools) streams one assistant turn and returns its text and tool
calls. Swap providers by editing this file (or just the .env values).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from openai import AsyncOpenAI

from .config import settings

log = logging.getLogger("deskai.brain")

# Retries are handled here (first-token deadline), not by the SDK, so a stalled
# endpoint fails in seconds instead of minutes.
client = AsyncOpenAI(base_url=settings.base_url, api_key=settings.api_key or "none",
                     timeout=60, max_retries=0)


class ModelTimeout(Exception):
    """The endpoint accepted the request but sent nothing back in time."""


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class Thought:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)

    def as_message(self) -> dict[str, Any]:
        """The assistant message to append to history."""
        if settings.tool_mode == "json":
            return {"role": "assistant", "content": self.text}
        msg: dict[str, Any] = {"role": "assistant", "content": self.text or None}
        if self.calls:
            msg["tool_calls"] = [{
                "id": c.id, "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(c.args)},
            } for c in self.calls]
        return msg


def tool_result_message(call: ToolCall, text: str) -> dict[str, Any]:
    if settings.tool_mode == "json":
        return {"role": "user", "content": f"[result of {call.name}]\n{text}"}
    return {"role": "tool", "tool_call_id": call.id, "content": text}


# -- JSON fallback ----------------------------------------------------------

JSON_TOOL_PROMPT = """
You cannot call functions natively. To act, first write one short spoken sentence,
then a fenced block with the actions to run, in order:
```json
[{"tool": "<name>", "args": {...}}]
```
When the task is finished, reply with plain text only and no block.
Available tools (JSON schema):
"""


def json_tool_prompt(tools: list[dict[str, Any]]) -> str:
    specs = [{"name": t["function"]["name"], "description": t["function"]["description"],
              "parameters": t["function"]["parameters"]} for t in tools]
    return JSON_TOOL_PROMPT + json.dumps(specs, separators=(",", ":"))


_BLOCK = re.compile(r"```(?:json)?\s*(.+?)```", re.S)


def _parse_json_calls(text: str) -> tuple[str, list[ToolCall]]:
    calls: list[ToolCall] = []
    m = _BLOCK.search(text)
    if not m:
        return text.strip(), calls
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return text.strip(), calls
    for item in data if isinstance(data, list) else [data]:
        if isinstance(item, dict) and "tool" in item:
            calls.append(ToolCall(uuid.uuid4().hex[:8], item["tool"], item.get("args") or {}))
    return text[:m.start()].strip(), calls


# -- main entry -------------------------------------------------------------

async def think(messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                on_text: Callable[[str], None] | None = None) -> Thought:
    native = settings.tool_mode != "json"
    kwargs: dict[str, Any] = {"model": settings.model, "messages": messages, "stream": True,
                              "temperature": settings.temperature}
    if native and tools:
        kwargs["tools"] = tools
    elif tools:
        kwargs["messages"] = [{**messages[0], "content": messages[0]["content"] + json_tool_prompt(tools)},
                              *messages[1:]]

    text_parts: list[str] = []
    pending: dict[int, dict[str, str]] = {}
    in_block = False  # json mode: stop forwarding text once the action block starts

    async def _open():
        stream = await client.chat.completions.create(**kwargs)
        chunks = stream.__aiter__()
        return chunks, await chunks.__anext__()

    started = time.perf_counter()
    for attempt in (1, 2):
        try:
            chunks, first = await asyncio.wait_for(_open(), settings.model_timeout)
            break
        except asyncio.TimeoutError:
            log.warning("model sent nothing for %.0fs (attempt %d)", settings.model_timeout, attempt)
            if attempt == 2:
                raise ModelTimeout() from None
    log.info("model first token %.2fs", time.perf_counter() - started)

    async def _all():
        yield first
        async for c in chunks:
            yield c

    async for chunk in _all():
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            text_parts.append(delta.content)
            if on_text and not in_block:
                piece = delta.content
                if not native and "`" in piece:
                    in_block = True
                    piece = piece.split("`", 1)[0]
                if piece:
                    on_text(piece)
        for tc in delta.tool_calls or []:
            slot = pending.setdefault(tc.index, {"id": "", "name": "", "args": ""})
            if tc.id:
                slot["id"] = tc.id
            if tc.function and tc.function.name:
                slot["name"] += tc.function.name
            if tc.function and tc.function.arguments:
                slot["args"] += tc.function.arguments

    text = "".join(text_parts)
    if not native:
        text, calls = _parse_json_calls(text)
        return Thought(text, calls)

    calls = []
    for slot in (pending[i] for i in sorted(pending)):
        try:
            args = json.loads(slot["args"] or "{}")
        except json.JSONDecodeError:
            args = {"_raw": slot["args"]}
        calls.append(ToolCall(slot["id"] or uuid.uuid4().hex[:8], slot["name"], args))
    return Thought(text.strip(), calls)


async def look(image_b64: str, question: str) -> str:
    """One-shot vision question about a PNG screenshot."""
    resp = await client.chat.completions.create(
        model=settings.vision_model_name,
        temperature=0,
        messages=[{"role": "user", "content": [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
        ]}],
    )
    return resp.choices[0].message.content or ""
