"""uv run deskai-probe: check what the configured endpoint supports.

Tests streaming, native tool calling and vision, then prints the .env values to use.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from openai import AsyncOpenAI
from PIL import Image

from . import brain
from .config import settings

MODEL_PRESETS: list[dict[str, Any]] = [
    {
        "id": "openai",
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4.1-mini",
        "local": False,
        "requires_key": True,
    },
    {
        "id": "gemini",
        "name": "Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "default_model": "gemini-2.5-flash",
        "local": False,
        "requires_key": True,
    },
    {
        "id": "anthropic",
        "name": "Anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-20250514",
        "local": False,
        "requires_key": True,
    },
    {
        "id": "xai",
        "name": "Grok / xAI",
        "base_url": "https://api.x.ai/v1",
        "default_model": "grok-3-mini",
        "local": False,
        "requires_key": True,
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "local": False,
        "requires_key": True,
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openai/gpt-4.1-mini",
        "local": False,
        "requires_key": True,
    },
    {
        "id": "ollama",
        "name": "Ollama",
        "base_url": "http://localhost:11434/v1",
        "default_model": "",
        "local": True,
        "requires_key": False,
    },
    {
        "id": "lmstudio",
        "name": "LM Studio",
        "base_url": "http://localhost:1234/v1",
        "default_model": "",
        "local": True,
        "requires_key": False,
    },
]

LOCAL_PROVIDERS: tuple[dict[str, Any], ...] = tuple(p for p in MODEL_PRESETS if p["local"])


def _normalize_models_url(base_url: str) -> str:
    raw = (base_url or "").strip()
    if not raw:
        raise ValueError("Endpoint URL is empty.")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Endpoint URL must start with http:// or https://.")
    base = raw.rstrip("/")
    if base.endswith("/models"):
        return base
    return f"{base}/models"


def _extract_model_ids(payload: Any) -> list[str]:
    if not isinstance(payload, dict):
        return []
    seen: set[str] = set()
    out: list[str] = []
    entries = payload.get("data")
    if isinstance(entries, list):
        for item in entries:
            if isinstance(item, dict):
                mid = str(item.get("id") or "").strip()
            elif isinstance(item, str):
                mid = item.strip()
            else:
                mid = ""
            if mid and mid not in seen:
                seen.add(mid)
                out.append(mid)
    elif isinstance(payload.get("models"), list):
        for item in payload["models"]:
            if isinstance(item, dict):
                mid = str(item.get("id") or item.get("name") or "").strip()
                if mid and mid not in seen:
                    seen.add(mid)
                    out.append(mid)
    return sorted(out, key=str.lower)


def _fetch_models_sync(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    req = Request(url, headers=headers, method="GET")
    with urlopen(req, timeout=timeout) as resp:
        return int(getattr(resp, "status", 200)), resp.read()


async def list_models(
    base_url: str,
    api_key: str = "",
    *,
    timeout: float = 4.0,
) -> dict[str, Any]:
    """Fetch available model IDs from an OpenAI-compatible ``/v1/models`` endpoint."""
    try:
        url = _normalize_models_url(base_url)
    except ValueError as exc:
        return {"ok": False, "base_url": base_url, "models": [], "error": str(exc)}

    headers = {"Accept": "application/json", "User-Agent": "Alpha/0.1"}
    key = (api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if "anthropic.com" in url.lower() and key:
        headers.setdefault("x-api-key", key)
        headers.setdefault("anthropic-version", "2023-06-01")

    try:
        status, raw = await asyncio.to_thread(_fetch_models_sync, url, headers, timeout)
        if status >= 400:
            return {"ok": False, "base_url": base_url, "models": [], "error": f"HTTP {status}"}
        payload = json.loads(raw.decode("utf-8", errors="replace"))
        models = _extract_model_ids(payload)
        return {"ok": True, "base_url": base_url, "models": models, "error": ""}
    except HTTPError as exc:
        detail = f"HTTP {exc.code}"
        try:
            body = json.loads(exc.read().decode("utf-8", errors="replace"))
            err_msg = body.get("error", {}).get("message") if isinstance(body, dict) and isinstance(body.get("error"), dict) else None
            if err_msg:
                detail = f"{detail}: {str(err_msg).strip()[:120]}"
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "base_url": base_url, "models": [], "error": detail}
    except URLError as exc:
        reason = str(exc.reason or exc).strip().splitlines()[0][:120]
        return {"ok": False, "base_url": base_url, "models": [], "error": reason}
    except Exception as exc:  # noqa: BLE001
        first_line = (str(exc).strip().splitlines() or [type(exc).__name__])[0][:120]
        return {"ok": False, "base_url": base_url, "models": [], "error": first_line}


async def detect_local_providers(*, timeout: float = 1.5) -> list[dict[str, Any]]:
    """Probe local Ollama and LM Studio servers concurrently."""
    results = await asyncio.gather(
        *(list_models(p["base_url"], timeout=timeout) for p in LOCAL_PROVIDERS),
        return_exceptions=True,
    )
    detected: list[dict[str, Any]] = []
    for preset, res in zip(LOCAL_PROVIDERS, results):
        if isinstance(res, dict) and res.get("ok"):
            detected.append({
                "id": preset["id"],
                "name": preset["name"],
                "base_url": preset["base_url"],
                "available": True,
                "models": list(res.get("models") or []),
                "error": "",
            })
        else:
            err = res.get("error", "") if isinstance(res, dict) else str(res)
            detected.append({
                "id": preset["id"],
                "name": preset["name"],
                "base_url": preset["base_url"],
                "available": False,
                "models": [],
                "error": err,
            })
    return detected


def _red_square() -> str:
    img = Image.new("RGB", (64, 64), (220, 30, 30))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _format_probe_error(exc: Exception, model_id: str) -> tuple[str, bool]:
    """Return (human_detail, fatal_for_subsequent_checks)."""
    status = getattr(exc, "status_code", None)
    raw = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
    lower = raw.lower()
    if status in (401, 403):
        return f"Auth failed (HTTP {status}): {raw[:100]}", True
    if status == 404 or "model_not_found" in lower or ("model" in lower and "not found" in lower):
        return f"Model '{model_id}' not found: {raw[:100]}", True
    if status == 400 and ("model" in lower and ("invalid" in lower or "exist" in lower or "unsupported" in lower)):
        return f"Invalid model '{model_id}': {raw[:100]}", True
    if status == 429:
        return f"Rate limited (HTTP 429): {raw[:100]}", True
    name = type(exc).__name__
    fatal = name in ("APIConnectionError", "APITimeoutError", "AuthenticationError", "PermissionDeniedError", "NotFoundError")
    return f"{name}: {raw[:120]}", fatal


async def _model_check(active_client: AsyncOpenAI, model_id: str) -> tuple[bool, str]:
    t0 = time.perf_counter()
    resp = await active_client.chat.completions.create(
        model=model_id,
        max_tokens=16,
        messages=[{"role": "user", "content": "Reply with OK."}],
    )
    elapsed = time.perf_counter() - t0
    choices = getattr(resp, "choices", None) or []
    content = ""
    if choices and getattr(choices[0], "message", None) is not None:
        content = str(getattr(choices[0].message, "content", "") or "").strip()
    returned_model = str(getattr(resp, "model", "") or model_id).strip()
    if not choices:
        return False, f"empty response from '{model_id}'"
    label = returned_model if returned_model else model_id
    return True, f"{label} ({elapsed:.2f}s)"


async def _stream(active_client: AsyncOpenAI, model_id: str) -> tuple[bool, float]:
    t0 = time.perf_counter()
    first = None
    stream = await active_client.chat.completions.create(
        model=model_id,
        stream=True,
        messages=[{"role": "user", "content": "Say: ready."}],
    )
    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content and first is None:
            first = time.perf_counter() - t0
    return first is not None, first or 0.0


async def _tools(active_client: AsyncOpenAI, model_id: str) -> bool:
    resp = await active_client.chat.completions.create(
        model=model_id,
        messages=[{"role": "user", "content": "Open Notepad."}],
        tools=[{"type": "function", "function": {
            "name": "open_app", "description": "Launch an app",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}},
                           "required": ["name"]}}}],
    )
    calls = resp.choices[0].message.tool_calls or []
    return any(c.function.name == "open_app" for c in calls)


async def _vision(active_client: AsyncOpenAI, vision_model_id: str) -> bool:
    resp = await active_client.chat.completions.create(
        model=vision_model_id,
        messages=[{"role": "user", "content": [
            {"type": "text", "text": "What color is this square? One word."},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_red_square()}"}}]}],
    )
    return "red" in (resp.choices[0].message.content or "").lower()


async def check_all(
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    vision_model: str | None = None,
    timeout: float = 20.0,
) -> dict[str, dict]:
    """Test model ID, streaming, tool calling, and vision against an endpoint.

    When base_url/api_key/model are omitted, tests the currently configured
    runtime settings (`brain.client` and `settings.model`).
    """
    use_custom_client = base_url is not None or api_key is not None
    target_url = (base_url if base_url is not None else settings.base_url).strip()
    target_key = (api_key if api_key is not None else settings.api_key).strip()
    target_model = (model if model is not None else settings.model).strip()
    target_vision = (
        vision_model.strip()
        if vision_model is not None and vision_model.strip()
        else (target_model if model is not None else settings.vision_model_name)
    )

    # Validate URL and Model ID before sending requests
    if not target_url:
        return {
            "model": {"ok": False, "detail": "Endpoint URL is required"},
            "streaming": {"ok": False, "detail": "skipped (missing endpoint)"},
            "tool calling": {"ok": False, "detail": "skipped (missing endpoint)"},
            "vision": {"ok": False, "detail": "skipped (missing endpoint)"},
        }
    parsed = urlparse(target_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {
            "model": {"ok": False, "detail": "Endpoint URL must start with http:// or https://"},
            "streaming": {"ok": False, "detail": "skipped (invalid endpoint)"},
            "tool calling": {"ok": False, "detail": "skipped (invalid endpoint)"},
            "vision": {"ok": False, "detail": "skipped (invalid endpoint)"},
        }
    if not target_model:
        return {
            "model": {"ok": False, "detail": "Model ID is required"},
            "streaming": {"ok": False, "detail": "skipped (missing model ID)"},
            "tool calling": {"ok": False, "detail": "skipped (missing model ID)"},
            "vision": {"ok": False, "detail": "skipped (missing model ID)"},
        }

    active_client = (
        AsyncOpenAI(base_url=target_url, api_key=target_key or "none", timeout=timeout, max_retries=0)
        if use_custom_client
        else brain.client
    )

    results: dict[str, dict] = {}
    try:
        # 1. Explicit model ID check (verifies endpoint + API key + model ID execution)
        model_fatal = False
        try:
            m_ok, m_detail = await _model_check(active_client, target_model)
            results["model"] = {"ok": bool(m_ok), "detail": m_detail}
        except Exception as exc:  # noqa: BLE001
            detail, model_fatal = _format_probe_error(exc, target_model)
            results["model"] = {"ok": False, "detail": detail}

        if model_fatal:
            for skipped in ("streaming", "tool calling", "vision"):
                results[skipped] = {"ok": False, "detail": "skipped (model check failed)"}
            return results

        # 2. Streaming, tool calling, and vision against the target model ID
        for name, fn, mid in (
            ("streaming", _stream, target_model),
            ("tool calling", _tools, target_model),
            ("vision", _vision, target_vision or target_model),
        ):
            try:
                out = await fn(active_client, mid)
                ok = out[0] if isinstance(out, tuple) else out
                detail = f"first token {out[1]:.2f}s" if isinstance(out, tuple) and ok else ("" if ok else "not supported")
            except Exception as exc:  # noqa: BLE001
                detail, _ = _format_probe_error(exc, mid)
                ok = False
            results[name] = {"ok": bool(ok), "detail": detail}
        return results
    finally:
        if use_custom_client:
            try:
                await active_client.close()
            except Exception:  # noqa: BLE001
                pass


async def probe_tts(
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    voice: str | None = None,
    response_format: str | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Verify Cloud TTS /audio/speech reachability, auth, model ID, and voice ID."""
    target_url = (base_url if base_url is not None else settings.tts_base_url).strip()
    target_key = (api_key if api_key is not None else settings.tts_api_key).strip()
    target_model = (model if model is not None else settings.tts_model).strip()
    target_voice = (voice if voice is not None else settings.tts_voice).strip()
    target_format = (response_format if response_format is not None else settings.tts_format).strip().lower() or "pcm"

    if not target_url:
        return {"ok": False, "detail": "Cloud TTS endpoint URL is required.", "base_url": target_url, "model": target_model, "voice": target_voice}
    parsed = urlparse(target_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "detail": "Cloud TTS URL must start with http:// or https://.", "base_url": target_url, "model": target_model, "voice": target_voice}
    if not target_model:
        return {"ok": False, "detail": "Cloud TTS model ID is required.", "base_url": target_url, "model": target_model, "voice": target_voice}
    if not target_voice:
        return {"ok": False, "detail": "Cloud TTS voice ID is required.", "base_url": target_url, "model": target_model, "voice": target_voice}

    client = AsyncOpenAI(base_url=target_url, api_key=target_key or "none", timeout=timeout, max_retries=0)
    started = time.perf_counter()
    try:
        resp = await client.audio.speech.create(
            model=target_model,
            voice=target_voice,
            input="OK",
            response_format=target_format,
        )
        raw = getattr(resp, "content", b"") or b""
        if not raw:
            return {"ok": False, "detail": "Endpoint returned empty audio.", "base_url": target_url, "model": target_model, "voice": target_voice}
        if target_format in ("pcm", "wav") and (raw[:3] == b"ID3" or raw[:2] in (b"\xff\xfb", b"\xff\xf3")):
            return {"ok": False, "detail": "Endpoint returned MP3; set format to PCM or WAV.", "base_url": target_url, "model": target_model, "voice": target_voice}
        elapsed = time.perf_counter() - started
        return {
            "ok": True,
            "detail": f"{target_model} · {target_voice} ({elapsed:.2f}s, {len(raw)} bytes)",
            "base_url": target_url,
            "model": target_model,
            "voice": target_voice,
        }
    except Exception as exc:  # noqa: BLE001
        detail, _ = _format_probe_error(exc, target_model)
        return {"ok": False, "detail": detail, "base_url": target_url, "model": target_model, "voice": target_voice}
    finally:
        try:
            await client.close()
        except Exception:  # noqa: BLE001
            pass


async def probe_stt(
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Verify Cloud STT /audio/transcriptions reachability, auth, and model ID."""
    import io
    import wave

    target_url = (base_url if base_url is not None else settings.stt_base_url).strip()
    target_key = (api_key if api_key is not None else settings.stt_api_key).strip()
    target_model = (model if model is not None else settings.stt_cloud_model).strip()

    if not target_url:
        return {"ok": False, "detail": "Cloud STT endpoint URL is required.", "base_url": target_url, "model": target_model}
    parsed = urlparse(target_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "detail": "Cloud STT URL must start with http:// or https://.", "base_url": target_url, "model": target_model}
    if not target_model:
        return {"ok": False, "detail": "Cloud STT model ID is required.", "base_url": target_url, "model": target_model}

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16_000)
        w.writeframes(b"\x00\x00" * 4000)

    client = AsyncOpenAI(base_url=target_url, api_key=target_key or "none", timeout=timeout, max_retries=0)
    started = time.perf_counter()
    try:
        await client.audio.transcriptions.create(
            model=target_model,
            file=("probe.wav", buf.getvalue(), "audio/wav"),
        )
        elapsed = time.perf_counter() - started
        return {
            "ok": True,
            "detail": f"{target_model} ({elapsed:.2f}s)",
            "base_url": target_url,
            "model": target_model,
        }
    except Exception as exc:  # noqa: BLE001
        detail, _ = _format_probe_error(exc, target_model)
        return {"ok": False, "detail": detail, "base_url": target_url, "model": target_model}
    finally:
        try:
            await client.close()
        except Exception:  # noqa: BLE001
            pass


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
