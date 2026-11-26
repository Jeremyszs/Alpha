"""App adapters (one markdown file per app) and self-written skills (saved macros).

Adapters hold shortcuts, quirks and the preferred rung for an app. Skills are
step lists of tool calls the agent saves after solving a task the slow way, so
the next run takes the fast path.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..config import ADAPTERS_DIR, SKILLS_DIR
from .base import REGISTRY, Result, S, invoke, tool


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug:
        raise ValueError(f"Name {name!r} must contain at least one ASCII letter or digit.")
    return slug


def escape_untrusted(text: str) -> str:
    """Keep file text from supplying its own prompt delimiters."""
    return text.replace("<", "&lt;").replace(">", "&gt;")


def adapter_index() -> str:
    items = []
    for f in sorted(ADAPTERS_DIR.glob("*.md")):
        try:
            first = next((ln.strip("# ").strip() for ln in f.read_text("utf-8").splitlines() if ln.strip()), "")
        except (OSError, UnicodeError):
            continue
        items.append(f"{f.stem}: {first}")
    return "\n".join(items) or "(none yet)"


def _valid_params(params: Any) -> bool:
    return isinstance(params, list) and all(isinstance(param, str) for param in params)


def skill_index() -> str:
    items = []
    for f in sorted(SKILLS_DIR.glob("*.json")):
        try:
            d = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if not isinstance(d, dict):
            continue
        params = d.get("params", [])
        description = d.get("description", "")
        if _valid_params(params) and isinstance(description, str):
            items.append(f"{f.stem}({', '.join(params)}): {description}")
    return "\n".join(items) or "(none yet)"


def adapters_for(text: str) -> str:
    """Adapters whose app name appears in the command or foreground window."""
    low = text.lower()
    out = []
    for f in sorted(ADAPTERS_DIR.glob("*.md")):
        names = {f.stem.replace("-", " "), f.stem}
        if any(n in low for n in names):
            try:
                guide = f.read_text("utf-8")
            except (OSError, UnicodeError):
                continue
            out.append(f"## {f.stem}\n{guide}")
    return "\n\n".join(out)


@tool("get_app_guide", "Read the adapter notes for an app (shortcuts, quirks, best rung).",
      {"app": S("App name")}, ["app"], group="learning")
def get_app_guide(app: str) -> Result:
    f = ADAPTERS_DIR / f"{_slug(app)}.md"
    text = f.read_text("utf-8") if f.exists() else f"No guide for {app}. Available: {adapter_index()}"
    return Result(text, untrusted=True)


def _save_question(args: dict[str, Any], kind: str, key: str, root: Path, suffix: str) -> str:
    args["_replace"] = False
    path = root / f"{_slug(args[key])}{suffix}"
    args["_replace"] = path.exists()
    action = "Replace" if args["_replace"] else "Create"
    return f"{action} {kind} {path.stem}?"


def _write_saved(path: Path, text: str, replace: bool) -> None:
    # An approved create must not overwrite a file that appeared during confirmation.
    with path.open("w" if replace is True else "x", encoding="utf-8") as f:
        f.write(text)


@tool("save_app_guide", "Create or replace the adapter notes for an app, after learning its "
      "shortcuts or quirks. Markdown; first line is a one-line summary.",
      {"app": S("App name"), "content": S("Markdown")}, ["app", "content"],
      risk=lambda a: _save_question(a, "app guide", "app", ADAPTERS_DIR, ".md"), group="learning")
def save_app_guide(app: str, content: str, *, _replace: bool = False) -> str:
    f = ADAPTERS_DIR / f"{_slug(app)}.md"
    _write_saved(f, content.strip() + "\n", _replace)
    return f"Saved guide {f.name}."


@tool("save_skill", "Save a working sequence of tool calls as a reusable skill. Use {param} "
      "placeholders in string args for the parts that change.",
      {"name": S("Short name, e.g. 'spotify-play'"),
       "description": S("When to use it"),
       "params": S("Placeholder names", "array", items={"type": "string"}),
       "steps": S("Ordered tool calls: [{tool, args}]", "array",
                  items={"type": "object", "properties": {"tool": {"type": "string"},
                                                          "args": {"type": "object"}}})},
      ["name", "description", "steps"],
      risk=lambda a: _save_question(a, "skill", "name", SKILLS_DIR, ".json"), group="learning")
def save_skill(name: str, description: str, steps: list[dict[str, Any]],
               params: list[str] | None = None, *, _replace: bool = False) -> str:
    if params is not None and not _valid_params(params):
        raise ValueError("Skill parameters must be a list of strings.")
    if not isinstance(description, str):
        raise ValueError("Skill description must be a string.")
    if not isinstance(steps, list) or not all(
        isinstance(s, dict) and isinstance(s.get("tool"), str) and isinstance(s.get("args", {}), dict)
        for s in steps
    ):
        raise ValueError("Skill steps must be a list of {tool: str, args: dict} objects.")
    unknown = [s.get("tool") for s in steps if s.get("tool") not in REGISTRY]
    if unknown:
        raise ValueError(f"Unknown tools in steps: {unknown}")
    if any(s["tool"] in {"run_skill", "save_skill"} for s in steps):
        raise ValueError("Skills cannot call other skills.")
    f = SKILLS_DIR / f"{_slug(name)}.json"
    content = json.dumps({"description": description, "params": params or [], "steps": steps}, indent=2)
    _write_saved(f, content, _replace)
    return f"Saved skill {f.stem}."


def _fill(value: Any, params: dict[str, str]) -> Any:
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda m: str(params.get(m.group(1), m.group(0))), value)
    if isinstance(value, list):
        return [_fill(v, params) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, params) for k, v in value.items()}
    return value


def load_skill(name: str) -> dict[str, Any]:
    f = SKILLS_DIR / f"{_slug(name)}.json"
    if not f.exists():
        raise LookupError(f"No saved skill named {_slug(name)}.")
    return json.loads(f.read_text("utf-8"))


@tool("run_skill", "Run a saved skill with its parameters. If a step fails, fall back to doing "
      "the task step by step.",
      {"name": S("Skill name"), "params": S("Values for placeholders", "object")}, ["name"],
      group="learning")
async def run_skill(name: str, params: dict[str, str] | None = None) -> Result:
    # The agent loop expands run_skill itself so each step still passes the
    # confirmation checks; this body only runs if called outside that path.
    skill = load_skill(name)
    log = []
    for step in skill["steps"]:
        t = REGISTRY[step["tool"]]
        args = _fill(step.get("args", {}), params or {})
        if t.risk and t.risk(args):
            raise PermissionError("This skill has a step that needs confirmation.")
        res = await invoke(t, args)
        log.append(f"{t.name}: {res.text[:200]}")
    return Result("\n".join(log), untrusted=True)


def expand_skill(name: str, params: dict[str, str] | None) -> list[tuple[str, dict[str, Any]]]:
    skill = load_skill(name)
    return [(s["tool"], _fill(s.get("args", {}), params or {})) for s in skill["steps"]]
