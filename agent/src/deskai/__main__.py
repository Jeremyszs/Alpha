"""python -m deskai [--text]"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import logging
import sys

from .config import DATA_DIR


def main() -> None:
    # Physical-pixel coordinates everywhere (screenshots, clicks, UI Automation).
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(prog="deskai")
    parser.add_argument("--text", action="store_true", help="type commands instead of speaking")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    handlers: list[logging.Handler] = [logging.FileHandler(DATA_DIR / "deskai.log", encoding="utf-8")]
    if sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        handlers.insert(0, logging.StreamHandler(sys.stdout))
    from .safety import SecretRedactingFilter

    redactor = SecretRedactingFilter()
    for handler in handlers:
        handler.addFilter(redactor)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname).1s %(name)s: %(message)s", datefmt="%H:%M:%S",
        handlers=handlers,
    )
    for noisy in ("httpx", "websockets", "faster_whisper", "comtypes"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    from .agent import Agent  # after DPI awareness, so imports see physical pixels

    try:
        asyncio.run(Agent(text_mode=args.text).run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
