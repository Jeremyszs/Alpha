"""Settings, read once from .env and the environment.

Every knob lives here so the rest of the code never touches os.environ.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

AGENT_DIR = Path(__file__).resolve().parents[2]  # .../Deskai/agent
ROOT_DIR = AGENT_DIR.parent  # .../Deskai
# Deterministic Chrome extension ID derived from the public "key" in extension/manifest.json.
DEFAULT_BRIDGE_EXTENSION_ID = "kmnondacoaocpjcbppnbahjhkamdmida"
DEFAULT_COMMAND_HOTKEY = "Ctrl+Alt+Space"
DEFAULT_PANIC_HOTKEY = ""
# ~/.deskai rather than %LOCALAPPDATA%: Windows redirects AppData for apps
# launched from packaged (MSIX) programs, which would split logs, the Chrome
# profile and the trash into two places depending on how Deskai was started.
DATA_DIR = Path.home() / ".deskai"
_OLD_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Deskai"


def _migrate_data_dir() -> None:
    if DATA_DIR.exists() or not _OLD_DATA_DIR.is_dir():
        return
    import shutil
    try:
        shutil.copytree(_OLD_DATA_DIR, DATA_DIR, ignore=shutil.ignore_patterns(
            "Singleton*", "*.lock", "lockfile", "deskai.log"))
    except (OSError, shutil.Error):
        pass  # whatever copied is fine; the rest is recreated on demand


_migrate_data_dir()

load_dotenv(ROOT_DIR / ".env")
load_dotenv(AGENT_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(f"DESKAI_{name}", default).strip()


def _int(name: str, default: int) -> int:
    raw = _env(name, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = _env(name, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _flag(name: str, default: bool) -> bool:
    raw = _env(name, "").lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _choice(name: str, choices: tuple[str, ...], default: str) -> str:
    raw = _env(name, "").lower()
    return raw if raw in choices else default


def _default_allowlist() -> list[Path]:
    home = Path.home()
    names = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"]
    return [home / n for n in names]


@dataclass
class Settings:
    # Brain
    base_url: str = field(default_factory=lambda: _env("BASE_URL", "https://api.openai.com/v1"))
    api_key: str = field(default_factory=lambda: _env("API_KEY"))
    model: str = field(default_factory=lambda: _env("MODEL", "deepseek-flash"))
    vision_model: str = field(default_factory=lambda: _env("VISION_MODEL"))
    vision_endpoint_id: str = field(default_factory=lambda: _env("VISION_ENDPOINT_ID"))
    fallback_endpoint_id: str = field(default_factory=lambda: _env("FALLBACK_ENDPOINT_ID"))
    # "native" = OpenAI tool calling, "json" = parse JSON actions from text
    tool_mode: str = field(default_factory=lambda: _env("TOOL_MODE", "native"))
    vision: bool = field(default_factory=lambda: _flag("VISION", True))
    temperature: float = field(default_factory=lambda: _float("TEMPERATURE", 0.2))
    max_steps: int = field(default_factory=lambda: _int("MAX_STEPS", 25))
    # seconds to wait for the first token before retrying once, then giving up
    model_timeout: float = field(default_factory=lambda: _float("MODEL_TIMEOUT", 20.0))
    # What to do when a new command arrives while Alpha is busy: queue | steer | interrupt
    busy_mode: str = field(default_factory=lambda: _choice("BUSY_MODE", ("queue", "steer", "interrupt"), "queue"))
    # Rolling conversation history compaction budget & thresholds
    context_limit: int = field(default_factory=lambda: max(4000, _int("CONTEXT_LIMIT", 32000)))
    compact_threshold: float = field(default_factory=lambda: max(0.2, min(0.95, _float("COMPACT_THRESHOLD", 0.6))))
    compact_max_turns: int = field(default_factory=lambda: max(4, _int("COMPACT_MAX_TURNS", 20)))
    compact_keep_turns: int = field(default_factory=lambda: max(2, _int("COMPACT_KEEP_TURNS", 6)))

    # The assistant's spoken name and persona (the app itself is Alpha)
    agent_name: str = field(default_factory=lambda: _env("AGENT_NAME", "Alpha"))
    persona: str = field(default_factory=lambda: _env("PERSONA"))

    # Input
    ptt_key: str = field(default_factory=lambda: _env("PTT_KEY", "ctrl_r"))
    command_hotkey: str = field(default_factory=lambda: _env("COMMAND_HOTKEY", DEFAULT_COMMAND_HOTKEY))
    panic_hotkey: str = field(default_factory=lambda: _env("PANIC_HOTKEY", DEFAULT_PANIC_HOTKEY))
    wake_word: str = field(default_factory=lambda: _env("WAKE_WORD"))  # e.g. "jarvis"; empty = off
    panic_window: float = 0.5  # seconds between the two Esc presses
    # stop talking as soon as the user speaks over an answer
    barge_in: bool = field(default_factory=lambda: _flag("BARGE_IN", True))
    # how much louder than Deskai's own echo the mic must get: lower = easier to interrupt
    barge_in_sensitivity: float = field(default_factory=lambda: _float("BARGE_IN_SENSITIVITY", 1.6))

    # Part of the microphone's name, e.g. "Microphone Array" or "USB". Empty = Windows default.
    mic: str = field(default_factory=lambda: _env("MIC"))

    # Speech to text
    stt_model: str = field(default_factory=lambda: _env("STT_MODEL", "large-v3-turbo"))
    stt_device: str = field(default_factory=lambda: _env("STT_DEVICE", "auto"))
    stt_language: str = field(default_factory=lambda: _env("STT_LANGUAGE", "en"))  # empty = auto-detect
    stt_vocab: str = field(default_factory=lambda: _env("STT_VOCAB"))  # extra words, comma-separated

    # Cloud speech to text (OpenAI-compatible /audio/transcriptions). Empty = local Whisper.
    stt_base_url: str = field(default_factory=lambda: _env("STT_BASE_URL"))
    stt_api_key: str = field(default_factory=lambda: _env("STT_API_KEY"))
    stt_cloud_model: str = field(default_factory=lambda: _env("STT_CLOUD_MODEL"))

    # Cloud text to speech (OpenAI-compatible /audio/speech). Empty = local Piper.
    tts_base_url: str = field(default_factory=lambda: _env("TTS_BASE_URL"))
    tts_api_key: str = field(default_factory=lambda: _env("TTS_API_KEY"))
    tts_model: str = field(default_factory=lambda: _env("TTS_MODEL"))
    tts_voice: str = field(default_factory=lambda: _env("TTS_VOICE", "alloy"))
    tts_speed: float = field(default_factory=lambda: _float("TTS_SPEED", 1.0))
    # raw 16-bit mono PCM streams best; set the rate your provider sends (OpenAI: 24000)
    tts_format: str = field(default_factory=lambda: _env("TTS_FORMAT", "pcm"))
    tts_sample_rate: int = field(default_factory=lambda: _int("TTS_SAMPLE_RATE", 24000))

    @property
    def cloud_tts(self) -> bool:
        return _flag("TTS_CLOUD", True) and bool(self.tts_base_url and self.tts_model)

    @property
    def cloud_stt(self) -> bool:
        return _flag("STT_CLOUD", True) and bool(self.stt_base_url and self.stt_cloud_model)

    # Local text to speech
    tts_engine: str = field(default_factory=lambda: _env("TTS_ENGINE", "piper"))  # piper | sapi | none
    piper_voice: str = field(default_factory=lambda: _env("PIPER_VOICE", "en_US-lessac-medium"))
    ack_phrase: str = field(default_factory=lambda: _env("ACK", "On it."))
    # Sound cues (earcons): subtle | minimal | off, plus volume 0.0..1.0
    sound_cues: str = field(default_factory=lambda: _env("SOUND_CUES", "subtle").lower() or "subtle")
    sound_volume: float = field(default_factory=lambda: max(0.0, min(1.0, _float("SOUND_VOLUME", 0.35))))

    # UI bridge
    ws_host: str = "127.0.0.1"
    ws_port: int = field(default_factory=lambda: _int("WS_PORT", 48765))
    ws_token: str = field(default_factory=lambda: _env("WS_TOKEN"))

    # Safety
    allowlist: list[Path] = field(default_factory=lambda: (
        [Path(p).expanduser() for p in _env("ALLOWLIST").split(";") if p.strip()]
        or _default_allowlist()
    ))
    confirm_timeout: float = 8.0

    # Browser
    # the Deskai Bridge Chrome extension connects here
    bridge_port: int = field(default_factory=lambda: _int("BRIDGE_PORT", 8766))
    bridge_extension_id: str = field(
        default_factory=lambda: _env("BRIDGE_EXTENSION_ID", DEFAULT_BRIDGE_EXTENSION_ID)
    )

    @property
    def vision_model_name(self) -> str:
        return self.vision_model or self.model


settings = Settings()

DATA_DIR.mkdir(parents=True, exist_ok=True)
BROWSER_PAIRING_FILE = DATA_DIR / "browser-pairing.json"
MEMORY_FILE = DATA_DIR / "memory.json"
SCHEDULES_FILE = DATA_DIR / "schedules.json"
TELEMETRY_FILE = DATA_DIR / "telemetry.jsonl"
VAULT_BIN_FILE = DATA_DIR / "vault.bin"
VAULT_CONFIG_FILE = DATA_DIR / "vault-config.json"
PROFILES_FILE = DATA_DIR / "profiles.json"
ENDPOINTS_FILE = DATA_DIR / "endpoints.json"
EXPORTS_DIR = DATA_DIR / "exports"
ADAPTERS_DIR = AGENT_DIR / "adapters"
SKILLS_DIR = AGENT_DIR / "skills"
WORKFLOWS_DIR = DATA_DIR / "workflows"
TRASH_DIR = DATA_DIR / "trash"
VOICES_DIR = DATA_DIR / "voices"
MCP_CONFIG = ROOT_DIR / "mcp.json"
for _d in (ADAPTERS_DIR, SKILLS_DIR, WORKFLOWS_DIR, TRASH_DIR, VOICES_DIR, EXPORTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
