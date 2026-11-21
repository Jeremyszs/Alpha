"""App adapters (one markdown file per app) and self-written skills (saved macros).

Adapters hold shortcuts, quirks and the preferred rung for an app. Skills are
step lists of tool calls the agent saves after solving a task the slow way, so
the next run takes the fast path.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..config import ADAPTERS_DIR, SKILLS_DIR
from .base import REGISTRY, S, invoke, tool


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def adapter_index() -> str:
    items = []
    for f in sorted(ADAPTERS_DIR.glob("*.md")):
        first = next((ln.strip("# ").strip() for ln in f.read_text("utf-8").splitlines() if ln.strip()), "")
        items.append(f"{f.stem}: {first}")
    return "\n".join(items) or "(none yet)"


def skill_index() -> str:
    items = []
    for f in sorted(SKILLS_DIR.glob("*.json")):
        try:
            d = json.loads(f.read_text("utf-8"))
            params = ", ".join(d.get("params", []))
            items.append(f"{f.stem}({params}): {d.get('description', '')}")
        except json.JSONDecodeError:
            continue
    return "\n".join(items) or "(none yet)"


def adapters_for(text: str) -> str:
    """Adapters whose app name appears in the command or foreground window."""
    low = text.lower()
    out = []
    for f in ADAPTERS_DIR.glob("*.md"):
        names = {f.stem.replace("-", " "), f.stem}
        if any(n in low for n in names):
            out.append(f"## {f.stem}\n{f.read_text('utf-8')}")
    return "\n\n".join(out)


@tool("get_app_guide", "Read the adapter notes for an app (shortcuts, quirks, best rung).",
      {"app": S("App name")}, ["app"])
def get_app_guide(app: str) -> str:
    f = ADAPTERS_DIR / f"{_slug(app)}.md"
    return f.read_text("utf-8") if f.exists() else f"No guide for {app}. Available: {adapter_index()}"


@tool("save_app_guide", "Create or replace the adapter notes for an app, after learning its "
      "shortcuts or quirks. Markdown; first line is a one-line summary.",
      {"app": S("App name"), "content": S("Markdown")}, ["app", "content"])
def save_app_guide(app: str, content: str) -> str:
    f = ADAPTERS_DIR / f"{_slug(app)}.md"
    f.write_text(content.strip() + "\n", "utf-8")
    return f"Saved guide {f.name}."


@tool("save_skill", "Save a working sequence of tool calls as a reusable skill. Use {param} "
      "placeholders in string args for the parts that change.",
      {"name": S("Short name, e.g. 'spotify-play'"),
       "description": S("When to use it"),
       "params": S("Placeholder names", "array", items={"type": "string"}),
       "steps": S("Ordered tool calls: [{tool, args}]", "array",
                  items={"type": "object", "properties": {"tool": {"type": "string"},
                                                          "args": {"type": "object"}}})},
      ["name", "description", "steps"])
def save_skill(name: str, description: str, steps: list[dict[str, Any]],
               params: list[str] | None = None) -> str:
    unknown = [s.get("tool") for s in steps if s.get("tool") not in REGISTRY]
    if unknown:
        raise ValueError(f"Unknown tools in steps: {unknown}")
    if any(s["tool"] in {"run_skill", "save_skill"} for s in steps):
        raise ValueError("Skills cannot call other skills.")
    f = SKILLS_DIR / f"{_slug(name)}.json"
    f.write_text(json.dumps({"description": description, "params": params or [], "steps": steps},
                            indent=2), "utf-8")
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
        raise LookupError(f"No skill {name}. Available:\n{skill_index()}")
    return json.loads(f.read_text("utf-8"))


@tool("run_skill", "Run a saved skill with its parameters. If a step fails, fall back to doing "
      "the task step by step.",
      {"name": S("Skill name"), "params": S("Values for placeholders", "object")}, ["name"])
async def run_skill(name: str, params: dict[str, str] | None = None) -> str:
    # The agent loop expands run_skill itself so each step still passes the
    # confirmation checks; this body only runs if called outside that path.
    skill = load_skill(name)
    log = []
    for step in skill["steps"]:
        t = REGISTRY[step["tool"]]
        if t.risk and t.risk(_fill(step.get("args", {}), params or {})):
            raise PermissionError("This skill has a step that needs confirmation.")
        res = await invoke(t, _fill(step.get("args", {}), params or {}))
        log.append(f"{t.name}: {res.text[:200]}")
    return "\n".join(log)


def expand_skill(name: str, params: dict[str, str] | None) -> list[tuple[str, dict[str, Any]]]:
    skill = load_skill(name)
    return [(s["tool"], _fill(s.get("args", {}), params or {})) for s in skill["steps"]]
