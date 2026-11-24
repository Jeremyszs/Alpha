"""Importing this package registers every built-in tool."""

from . import browser, controls, desktop, marks, skills, system, uia, vision  # noqa: F401
from .base import REGISTRY, Result, Tool, invoke, select_tools

__all__ = ["REGISTRY", "Result", "Tool", "invoke", "select_tools"]
