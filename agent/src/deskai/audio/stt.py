"""Local speech to text with faster-whisper. Tries the GPU, falls back to CPU."""

from __future__ import annotations

import logging
import io
import os
import re
import wave
import sys
import threading
from pathlib import Path

import numpy as np

from ..config import settings

log = logging.getLogger("deskai.stt")


def _add_cuda_dll_dirs() -> None:
    """pip-installed nvidia-* wheels put their DLLs under site-packages/nvidia/*/bin."""
    for base in map(Path, sys.path):
        nv = base / "nvidia"
        if nv.is_dir():
            for bin_dir in nv.glob("*/bin"):
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ["PATH"]


BASE_VOCAB = ("Notepad, Chrome, YouTube, Google, File Explorer, Downloads, Documents, Desktop, "
              "Spotify, VS Code, WhatsApp, Discord, Telegram, Settings, Task Manager, zip, tab, "
              "folder, undo, stop")


def vocabulary() -> str:
    """Whisper's initial prompt: words it should expect, so 'Notepad' stops becoming
    'not back'. Installed app names come from the Start menu index."""
    from ..tools.system import _app_index

    words = [w.strip() for w in BASE_VOCAB.split(",")]
    words += [w.strip() for w in settings.stt_vocab.split(",") if w.strip()]
    seen = {w.lower() for w in words}
    junk = ("readme", "manual", "faq", "help", "uninstall", "license", "documentation", "website",
            "release notes", "console", "debug", "windbg", "sdk")
    for name in sorted(_app_index(), key=len):
        usable = (4 <= len(name) <= 24 and not any(c.isdigit() for c in name)
                  and not any(j in name for j in junk))
        if usable and name not in seen:
            words.append(name.title() if name.islower() else name)
            seen.add(name)
        if sum(len(w) + 2 for w in words) > 700:  # Whisper reads at most ~224 prompt tokens
            break
    return "Voice commands for a Windows assistant. Apps and words: " + ", ".join(words) + "."


_LOOP = re.compile(r"\b(\S.{0,38}?)(?:[\s,.]+\1\b){3,}", re.I)


def collapse_loops(text: str) -> str:
    """Whisper sometimes loops on a phrase ("what's, what's, what's, ..."). Four or
    more repeats in a row become one; normal speech like "go go go" is left alone."""
    return _LOOP.sub(r"\1", text).strip(" ,")


class Transcriber:
    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()
        self.device = "?"
        self.vocab = ""
        self._cloud = None
        self._cloud_failures = 0  # three in a row: stay local for this session

    def load(self) -> None:
        from faster_whisper import WhisperModel

        _add_cuda_dll_dirs()
        wanted = settings.stt_device
        attempts = [("cuda", "float16"), ("cpu", "int8")] if wanted == "auto" else \
            [(wanted, "float16" if wanted == "cuda" else "int8")]
        last: Exception | None = None
        for device, compute in attempts:
            try:
                model = WhisperModel(settings.stt_model, device=device, compute_type=compute)
                # a real decode catches missing cuBLAS/cuDNN that loading alone does not
                list(model.transcribe(np.zeros(16_000, dtype=np.float32), language="en")[0])
                self._model, self.device = model, device
                log.info("whisper %s on %s/%s", settings.stt_model, device, compute)
                self.vocab = vocabulary()
                log.debug("stt vocabulary: %s", self.vocab)
                return
            except Exception as exc:  # noqa: BLE001 - any backend failure means try the next one
                last = exc
                log.warning("whisper on %s failed: %s", device, exc)
        raise RuntimeError(f"could not load whisper: {last}")

    def transcribe(self, audio: np.ndarray, prompt: str = "") -> str:
        if audio.size < 16_000 * 0.25:
            return ""
        with self._lock:
            try_cloud = settings.cloud_stt and self._cloud_failures < 3
        if try_cloud:
            try:
                text = self._transcribe_cloud(audio, prompt)
                with self._lock:
                    self._cloud_failures = 0
                return collapse_loops(text)
            except Exception as exc:  # noqa: BLE001 - fall back to local Whisper
                with self._lock:
                    self._cloud_failures += 1
                log.warning("cloud transcription failed (%s); using local Whisper", exc)
        return self._transcribe_local(audio, prompt)

    def _transcribe_local(self, audio: np.ndarray, prompt: str) -> str:
        with self._lock:
            if self._model is None:
                self.load()
            segments, _ = self._model.transcribe(
                audio,
                language=settings.stt_language or None,
                beam_size=5 if self.device == "cuda" else 1,
                vad_filter=True,
                initial_prompt=prompt or self.vocab or None,
                condition_on_previous_text=False,
                no_repeat_ngram_size=3,
            )
            return collapse_loops(" ".join(s.text.strip() for s in segments).strip())

    def _transcribe_cloud(self, audio: np.ndarray, prompt: str) -> str:
        """OpenAI-compatible /audio/transcriptions (Whisper, gpt-4o-transcribe, Groq, ...)."""
        with self._lock:
            if self._cloud is None:
                from openai import OpenAI
                self._cloud = OpenAI(base_url=settings.stt_base_url, api_key=settings.stt_api_key or "none",
                                     timeout=15, max_retries=0)
                if not self.vocab:
                    self.vocab = vocabulary()
            cloud = self._cloud
            vocab = self.vocab
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16_000)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
        kwargs = {"model": settings.stt_cloud_model, "file": ("speech.wav", buf.getvalue(), "audio/wav")}
        if settings.stt_language:
            kwargs["language"] = settings.stt_language
        if prompt or vocab:
            kwargs["prompt"] = (prompt or vocab)[:800]
        result = cloud.audio.transcriptions.create(**kwargs)
        return (getattr(result, "text", None) or str(result)).strip()
