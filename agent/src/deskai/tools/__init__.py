"""Importing this package registers every built-in tool."""

from . import browser, controls, desktop, marks, memory, scheduler, skills, system, uia, vault, vision, watcher, workflows  # noqa: F401
from .base import REGISTRY, Result, Tool, invoke, select_tools

__all__ = ["REGISTRY", "Result", "Tool", "invoke", "select_tools"]
