"""Chrome Native Messaging host for zero-touch Deskai Bridge pairing.

Chrome enforces ``allowed_origins`` in the host manifest so only the pinned
Deskai Bridge extension can invoke this script. It reads the local pairing
record from ``~/.deskai/browser-pairing.json``, returns it over Chrome's
4-byte length-prefixed stdio protocol, and exits immediately.

Kept strictly stdlib-only so startup takes ~30ms with no external imports.
"""

from __future__ import annotations

import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import BinaryIO

_EXTENSION_ID = re.compile(r"[a-p]{32}")
_HEX = re.compile(r"[a-f0-9]{64}")
_MAX_INCOMING = 4096


def _set_binary_stdio() -> None:
    if os.name == "nt":
        import msvcrt

        for stream in (sys.stdin, sys.stdout):
            try:
                msvcrt.setmode(stream.fileno(), os.O_BINARY)
            except (OSError, AttributeError, ValueError):
                pass


def read_message(stream: BinaryIO) -> dict | None:
    header = stream.read(4)
    if len(header) < 4:
        return None
    (length,) = struct.unpack("<I", header)
    if length == 0 or length > _MAX_INCOMING:
        return None
    payload = stream.read(length)
    if len(payload) < length:
        return None
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def write_message(stream: BinaryIO, payload: dict) -> None:
    encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    stream.write(struct.pack("<I", len(encoded)))
    stream.write(encoded)
    stream.flush()


def load_pairing(path: Path | None = None) -> dict | None:
    target = path or (Path.home() / ".deskai" / "browser-pairing.json")
    try:
        record = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(record, dict):
        return None
    ext_id = record.get("extensionId")
    secret = record.get("secret")
    port = record.get("port")
    if (isinstance(ext_id, str) and _EXTENSION_ID.fullmatch(ext_id)
            and isinstance(secret, str) and _HEX.fullmatch(secret)
            and type(port) is int and 1 <= port <= 65535):
        return {"extensionId": ext_id, "secret": secret, "port": port}
    return None


def handle_once(stdin: BinaryIO, stdout: BinaryIO, pairing_path: Path | None = None) -> int:
    msg = read_message(stdin)
    if not msg or msg.get("type") != "get_pairing":
        write_message(stdout, {"ok": False, "error": "Unsupported request."})
        return 1
    pairing = load_pairing(pairing_path)
    if pairing is None:
        write_message(stdout, {"ok": False, "error": "Deskai pairing file not ready."})
        return 1
    write_message(stdout, {"ok": True, "pairing": pairing})
    return 0


def main() -> int:
    _set_binary_stdio()
    return handle_once(sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    raise SystemExit(main())
