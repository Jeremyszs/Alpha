"""Interruptible text to speech with look-ahead.

Sentences are queued as the model streams them. Two render threads synthesize
upcoming sentences while the player speaks the current one, so a slow cloud
voice costs its delay once per answer, not once per sentence. stop() cuts
playback within one audio block.

Engines, in order of preference:
  cloud  any OpenAI-compatible /audio/speech endpoint (DESKAI_TTS_BASE_URL + MODEL)
  piper  local neural voice (default, and the fallback when the cloud fails)
  sapi   the built-in Windows voice, last resort
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable

import numpy as np
import sounddevice as sd

from ..config import VOICES_DIR, settings

log = logging.getLogger("deskai.tts")

BLOCK_SECONDS = 0.05  # playback granularity, so stop() is near-instant
WARM = -1  # queue marker for prewarm requests


class _Piper:
    def __init__(self) -> None:
        from piper import PiperVoice
        from piper.download_voices import download_voice

        model = VOICES_DIR / f"{settings.piper_voice}.onnx"
        if not model.exists():
            log.info("downloading piper voice %s", settings.piper_voice)
            download_voice(settings.piper_voice, VOICES_DIR)
        self.voice = PiperVoice.load(str(model))
        self.rate = self.voice.config.sample_rate

    def synth(self, text: str) -> np.ndarray:
        chunks = [c.audio_float_array for c in self.voice.synthesize(text)]
        return np.concatenate(chunks).astype(np.float32) if chunks else np.zeros(0, np.float32)


class _Cloud:
    """OpenAI-compatible speech endpoint returning raw 16-bit mono PCM (or WAV)."""

    def __init__(self) -> None:
        from openai import OpenAI

        self.client = OpenAI(base_url=settings.tts_base_url, api_key=settings.tts_api_key or "none",
                             timeout=20, max_retries=0)
        self.rate = settings.tts_sample_rate

    def synth(self, text: str) -> np.ndarray:
        request = self.client.audio.speech.with_streaming_response.create
        with request(model=settings.tts_model, voice=settings.tts_voice, input=text,
                     response_format=settings.tts_format, speed=settings.tts_speed) as resp:
            data = b"".join(resp.iter_bytes(8192))
        if data[:4] == b"RIFF":  # WAV: read its rate, skip the header
            self.rate = int.from_bytes(data[24:28], "little")
            idx = data.find(b"data")
            data = data[idx + 8:] if idx >= 0 else data[44:]
        elif data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3"):
            raise RuntimeError("endpoint sent MP3; set DESKAI_TTS_FORMAT=pcm or wav")
        usable = len(data) - len(data) % 2
        return np.frombuffer(data[:usable], "<i2").astype(np.float32) / 32768.0


class _Sapi:
    """Windows built-in voice, used when nothing else loads."""

    def __init__(self) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        self.voice = win32com.client.Dispatch("SAPI.SpVoice")

    def speak(self, text: str, cancelled: threading.Event) -> None:
        self.voice.Speak(text, 1)  # async
        while not self.voice.WaitUntilDone(50):
            if cancelled.is_set():
                self.voice.Speak("", 3)  # purge
                return


class Speaker:
    def __init__(self, on_start: Callable[[str], None] | None = None,
                 on_idle: Callable[[], None] | None = None) -> None:
        self.on_start = on_start
        self.on_idle = on_idle
        self._texts: queue.Queue[tuple[int, str | list[str]]] = queue.Queue()
        self._ready: queue.Queue[tuple[int, str, Future]] = queue.Queue()
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="tts-render")
        self._lock = threading.Lock()
        self._gen = 0  # bumped by stop(); sentences from older generations are dropped
        self._pending = 0
        self._cancel = threading.Event()
        self._idle = threading.Event()
        self._idle.set()
        self._loaded = threading.Event()
        self._cache: dict[str, tuple[np.ndarray, int]] = {}
        self._cloud: _Cloud | None = None
        self._local: _Piper | _Sapi | None = None
        self._cloud_failures = 0
        self._levels: deque[tuple[float, float]] = deque(maxlen=64)
        threading.Thread(target=self._dispatch, name="tts-dispatch", daemon=True).start()
        threading.Thread(target=self._player, name="tts-player", daemon=True).start()

    # -- public -------------------------------------------------------------
    def say(self, text: str) -> None:
        text = text.strip()
        if not text or (settings.tts_engine == "none" and not settings.cloud_tts):
            return
        with self._lock:
            self._pending += 1
            self._idle.clear()
            self._texts.put((self._gen, text))

    def prewarm(self, phrases: list[str]) -> None:
        self._texts.put((WARM, phrases))

    def stop(self) -> None:
        with self._lock:
            self._gen += 1
            self._pending = 0
            self._cancel.set()
            for q in (self._texts, self._ready):
                while True:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
            self._idle.set()

    @property
    def speaking(self) -> bool:
        return not self._idle.is_set()

    def wait_idle(self, timeout: float | None = None) -> bool:
        return self._idle.wait(timeout)

    @property
    def engine_name(self) -> str:
        if self._use_cloud():
            return f"cloud ({settings.tts_model}, voice {settings.tts_voice})"
        return type(self._local).__name__.strip("_").lower()

    # -- engines ------------------------------------------------------------
    def _load(self) -> None:
        if settings.cloud_tts:
            try:
                self._cloud = _Cloud()
            except Exception as exc:  # noqa: BLE001
                log.warning("cloud voice unavailable (%s); using the local voice", exc)
        if settings.tts_engine in ("piper", "none"):
            try:
                self._local = _Piper()
            except Exception as exc:  # noqa: BLE001
                log.warning("piper unavailable (%s); using the Windows voice", exc)
        if self._local is None:
            self._local = _Sapi()
        log.info("voice: %s", self.engine_name)
        self._loaded.set()

    def _use_cloud(self) -> bool:
        # three failures in a row: stop trying the cloud for this session
        return self._cloud is not None and self._cloud_failures < 3

    def _render(self, text: str) -> tuple[np.ndarray, int] | None:
        """Audio for one sentence; None means 'speak it with the Windows voice'."""
        cached = self._cache.get(text)
        if cached is not None:
            return cached
        if self._use_cloud():
            try:
                audio = self._cloud.synth(text)
                self._cloud_failures = 0
                return audio, self._cloud.rate
            except Exception as exc:  # noqa: BLE001 - fall back to the local voice for this sentence
                self._cloud_failures += 1
                log.warning("cloud voice failed (%s); speaking locally", _short(exc))
        if isinstance(self._local, _Sapi):
            return None
        return self._local.synth(text), self._local.rate

    # -- threads ------------------------------------------------------------
    def _dispatch(self) -> None:
        self._load()
        while True:
            gen, item = self._texts.get()
            if gen == WARM:
                self._warm(item)
                continue
            self._ready.put((gen, item, self._pool.submit(self._render, item)))

    def _player(self) -> None:
        self._loaded.wait()
        while True:
            gen, text, fut = self._ready.get()
            try:
                if gen == self._gen:
                    self._cancel.clear()
                    rendered = fut.result()
                    if gen == self._gen:
                        if self.on_start:
                            self.on_start(text)
                        if rendered is None:
                            self._local.speak(text, self._cancel)
                        elif rendered[0].size:
                            self._play(*rendered)
            except Exception:  # noqa: BLE001
                log.exception("tts failed")
            finally:
                self._finish(gen)

    def _finish(self, gen: int) -> None:
        with self._lock:
            if gen != self._gen:
                return
            self._pending = max(0, self._pending - 1)
            done = self._pending == 0
            if done:
                self._idle.set()
        if done and self.on_idle:
            self.on_idle()

    def _warm(self, phrases: list[str]) -> None:
        for p in phrases:
            try:
                rendered = self._render(p)
                if rendered is not None:
                    self._cache[p] = rendered
            except Exception as exc:  # noqa: BLE001
                log.warning("could not prepare '%s': %s", p, exc)

    def _play(self, audio: np.ndarray, rate: int) -> None:
        block = int(rate * BLOCK_SECONDS)
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
            for i in range(0, len(audio), block):
                if self._cancel.is_set():
                    return
                chunk = audio[i:i + block]
                # what is going out of the speakers right now, so barge-in can
                # tell Deskai's own echo apart from the user talking over it
                self._levels.append((time.monotonic(), float(np.sqrt(np.mean(chunk * chunk)))))
                out.write(chunk)

    def recent_level(self, window: float = 0.45) -> float | None:
        """Loudest output block in the last `window` seconds (covers output latency),
        or None when nothing has played in that time."""
        cutoff = time.monotonic() - window
        recent = [lv for t, lv in list(self._levels) if t >= cutoff]
        return max(recent) if recent else None


def _short(exc: Exception) -> str:
    """First line of a provider error, with a hint for the usual mistakes."""
    msg = str(exc).strip().splitlines()[0][:220]
    low = msg.lower()
    if "speaker voice" in low or ("voice" in low and "not" in low):
        msg += " (set DESKAI_TTS_VOICE to a voice this model has, e.g. Kore or Puck for Gemini)"
    elif "response_format" in low:
        msg += " (try DESKAI_TTS_FORMAT=pcm)"
    return msg
