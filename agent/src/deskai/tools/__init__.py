"""Importing this package registers every built-in tool."""

from . import browser, controls, desktop, marks, memory, skills, system, uia, vision, workflows  # noqa: F401
from .base import REGISTRY, Result, Tool, invoke, select_tools

__all__ = ["REGISTRY", "Result", "Tool", "invoke", "select_tools"]
