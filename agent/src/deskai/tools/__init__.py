"""Importing this package registers every built-in tool."""

from . import browser, controls, desktop, skills, system, uia, vision  # noqa: F401
from .base import REGISTRY, Result, Tool, invoke

__all__ = ["REGISTRY", "Result", "Tool", "invoke"]
