"""Microphone selection and health checks.

`uv run deskai-mics` lists every input with its live level and Windows mute
state, so you can pick one for DESKAI_MIC.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import sounddevice as sd

from ..config import settings

log = logging.getLogger("deskai.mics")

# MME resamples to 16 kHz for us; WASAPI shared mode would insist on 48 kHz.
API_PREFERENCE = ("MME", "Windows DirectSound", "Windows WASAPI")


def _api(dev: dict) -> str:
    return sd.query_hostapis()[dev["hostapi"]]["name"]


def find_input(hint: str = "") -> int | None:
    """Device index for DESKAI_MIC (substring of the name), or None for the Windows default."""
    hint = (hint or settings.mic).strip().lower()
    if not hint:
        return None
    devices = list(enumerate(sd.query_devices()))
    for api in API_PREFERENCE:
        for i, d in devices:
            if d["max_input_channels"] > 0 and _api(d) == api and hint in d["name"].lower():
                return i
    log.warning("no microphone matches DESKAI_MIC=%r; using the Windows default", hint)
    return None


def device_name(index: int | None) -> str:
    idx = index if index is not None else sd.default.device[0]
    if idx is None or idx < 0:
        return "none"
    try:
        return sd.query_devices(idx)["name"]
    except Exception:  # noqa: BLE001
        return "none"


@dataclass
class Endpoint:
    name: str
    muted: bool
    volume: float


def endpoint_for(name: str) -> Endpoint | None:
    """Windows mute/volume for the capture endpoint whose name starts like `name`.
    MME truncates names to 31 characters, so match on the prefix."""
    if not name or name == "none":
        return None
    try:
        from pycaw.pycaw import AudioUtilities
        from pycaw.constants import AudioDeviceState
    except ImportError:
        return None
    com_init = False
    try:
        import pythoncom
        pythoncom.CoInitialize()
        com_init = True
    except Exception:  # noqa: BLE001
        pass
    prefix = name.strip().lower()[:28]
    try:
        for d in AudioUtilities.GetAllDevices():
            fname = (d.FriendlyName or "")
            if d.state != AudioDeviceState.Active or not fname.lower().startswith(prefix):
                continue
            vol = d.EndpointVolume
            if vol is None:
                continue
            return Endpoint(fname, bool(vol.GetMute()), float(vol.GetMasterVolumeLevelScalar()))
    except Exception as exc:  # noqa: BLE001 - diagnostics must never break startup
        log.debug("endpoint lookup failed: %s", exc)
    finally:
        if com_init:
            try:
                import pythoncom
                pythoncom.CoUninitialize()
            except Exception:  # noqa: BLE001
                pass
    return None


def health(index: int | None) -> str | None:
    """A spoken warning when the chosen mic cannot work, else None."""
    name = device_name(index)
    ep = endpoint_for(name)
    if ep and ep.muted:
        return f"Your microphone, {ep.name}, is muted in Windows. Unmute it in Sound settings."
    if ep and ep.volume < 0.05:
        return f"Your microphone, {ep.name}, has its volume at zero."
    return None


def silent(audio: np.ndarray) -> bool:
    """True when a clip is digital silence (muted or dead device), not just quiet speech."""
    return audio.size == 0 or float(np.abs(audio).max()) < 0.003


def _is_test_tone(a: np.ndarray) -> bool:
    """Virtual drivers (screen-share 'mics') emit a loud steady tone: one FFT bin
    (and its neighbours) holds most of the energy. Speech and room noise never do."""
    if float(np.abs(a).max()) < 0.1:
        return False
    spec = np.abs(np.fft.rfft(a)) ** 2
    k = int(np.argmax(spec))
    return float(spec[max(0, k - 3):k + 4].sum() / (spec.sum() + 1e-12)) > 0.6


def survey(seconds: float = 1.0) -> list[dict]:
    """Every real input with a verdict: live, silent, muted or fake signal."""
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] == 0 or _api(d) != "MME" or "Sound Mapper" in d["name"]:
            continue
        ep = endpoint_for(d["name"])
        try:
            a = sd.rec(int(16000 * seconds), samplerate=16000, channels=1, dtype="float32", device=i)
            sd.wait()
            peak = float(np.abs(a).max())
            # a muted or dead device reads ~0.00003; a quiet room is still well above 0.0005
            state = "fake" if _is_test_tone(a[:, 0]) else ("silent" if peak < 0.0005 else "live")
        except Exception:  # noqa: BLE001 - a busy or broken device is just unavailable
            state = "unavailable"
        if ep and ep.muted:
            state = "muted"
        # MME cuts names at 31 characters, so two endpoints can share a prefix
        name = ep.name if ep and all(o["name"] != ep.name for o in out) else d["name"]
        out.append({"name": name, "match": d["name"], "state": state})
    return out


def main() -> None:
    default = sd.default.device[0]
    chosen = find_input()
    print(f"DESKAI_MIC={settings.mic!r}  ->  using: {device_name(chosen)}\n")
    print("Measuring each microphone for 1 second. Talk while it runs.\n")
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] == 0 or _api(d) != "MME" or "Sound Mapper" in d["name"]:
            continue
        try:
            a = sd.rec(16000, samplerate=16000, channels=1, dtype="float32", device=i)
            sd.wait()
            peak = float(np.abs(a).max())
        except Exception as exc:  # noqa: BLE001
            print(f"  [{i:>2}] {d['name']:<32} error: {exc}")
            continue
        ep = endpoint_for(d["name"])
        state = "MUTED" if ep and ep.muted else (f"vol {ep.volume:.0%}" if ep else "")
        flat = _is_test_tone(a[:, 0])
        verdict = "fake signal" if flat else ("silent" if peak < 0.003 else "live")
        mark = " <- Windows default" if i == default else ""
        bar = "#" * min(30, int(peak * 60))
        print(f"  [{i:>2}] {d['name']:<32} {verdict:<11} {state:<8} {bar}{mark}")
    print("\nSet DESKAI_MIC in .env to part of a live mic's name, "
          "e.g. DESKAI_MIC=Microphone Array (Realtek")
