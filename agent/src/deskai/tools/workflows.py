"""Agent tools for adaptive recorded & AI-authored workflows (all in 'learning' group)."""

from __future__ import annotations

import json
from typing import Any

from .. import workflows as wf
from ..bus import bus
from .base import Result, S, tool

_STEP_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "goal": {"type": "string", "description": "What this step achieves"},
        "preferred_rung": {
            "type": "string",
            "enum": list(wf.VALID_RUNGS),
            "description": "Preferred execution rung: tool, shortcut, browser, uia, or click",
        },
        "fallback_hint": {"type": "string", "description": "Optional fallback hint if preferred rung fails"},
    },
    "required": ["goal"],
}


def _broadcast_workflows() -> None:
    try:
        bus.emit("workflows", items=wf.list_workflows())
    except Exception:  # noqa: BLE001
        pass


@tool(
    "list_workflows",
    "List all saved adaptive workflows with their names, slugs, descriptions, preconditions, and step counts.",
    group="learning",
)
def list_workflows_tool() -> Result:
    items = wf.list_workflows()
    if not items:
        return Result("No saved workflows yet.", untrusted=True)
    lines = []
    for item in items:
        pre = f" | requires: {', '.join(item['preconditions'])}" if item["preconditions"] else ""
        params = f" | params: {', '.join(item['params'])}" if item["params"] else ""
        lines.append(
            f"- {item['name']} (slug: {item['slug']}, {len(item['steps'])} steps{pre}{params}): {item['description']}"
        )
    return Result("\n".join(lines), untrusted=True)


@tool(
    "get_workflow",
    "Read the full definition (preconditions, parameters, and steps) of a saved workflow by name or slug.",
    {"name": S("Workflow name or slug")},
    ["name"],
    group="learning",
)
def get_workflow_tool(name: str) -> Result:
    item = wf.get_workflow(name)
    return Result(json.dumps(item, indent=2, ensure_ascii=False), untrusted=True)


@tool(
    "start_workflow_recording",
    "Start recording the user's demonstration on screen (clicks, UIA controls, hotkeys, typed text with password redaction, window switches, and Chrome URLs). Call when the user says 'record a workflow' or 'watch me do this'.",
    group="learning",
)
def start_workflow_recording() -> str:
    started = wf.recorder.start()
    if not started:
        return "Already recording a workflow. Say 'stop recording' or 'done' when finished."
    return "Started recording your workflow. Show me the steps, then say 'stop recording' or 'done'."


@tool(
    "stop_workflow_recording",
    "Stop recording the user's demonstration and distill the captured trace into a flexible workflow draft. Ask the user what name they want before calling save_workflow.",
    {"hint": S("Optional short description or hint about what the user demonstrated")},
    group="learning",
)
async def stop_workflow_recording(hint: str = "") -> Result:
    if not wf.recorder.active:
        return Result("No workflow recording is currently active.", untrusted=False)
    trace = wf.recorder.stop()
    draft = await wf.distill_trace(trace, hint=hint)
    wf.recorder.pending_draft = draft
    bus.emit("workflow_draft", draft=draft)
    summary = json.dumps(draft, indent=2, ensure_ascii=False)
    return Result(
        "Recording stopped and distilled into a workflow draft (NOT saved yet). "
        "Briefly summarize the steps for the user and ask what name they want to save it under, "
        "then call save_workflow once they confirm the name.\n\n"
        f"Draft:\n{summary}",
        untrusted=True,
    )


def _save_workflow_q(args: dict[str, Any]) -> str | None:
    name = str(args.get("name") or "").strip() or "this workflow"
    old_name = str(args.get("old_name") or "").strip()
    if old_name:
        return f"Rename and update workflow '{old_name}' to '{name}'?"
    try:
        wf.get_workflow(name)
        return f"Overwrite existing workflow '{name}'?"
    except FileNotFoundError:
        return f"Save new workflow '{name}'?"


@tool(
    "save_workflow",
    "Create or update an adaptive workflow JSON at ~/.deskai/workflows/<slug>.json. "
    "Use this to save a recorded draft after the user names it, or to author/edit a workflow from natural language.",
    {
        "name": S("Human-friendly workflow name, e.g. 'Morning Setup'"),
        "description": S("Short description of what the workflow does"),
        "steps": S("Ordered adaptive steps", "array", items=_STEP_ITEM_SCHEMA),
        "preconditions": S("Optional required apps or URLs", "array", items={"type": "string"}),
        "params": S("Optional placeholder names used as {param} in goals", "array", items={"type": "string"}),
        "old_name": S("Optional previous workflow name or slug when renaming an existing workflow"),
    },
    ["name", "description", "steps"],
    risk=_save_workflow_q,
    group="learning",
)
def save_workflow_tool(
    name: str,
    description: str,
    steps: list[dict[str, Any]],
    preconditions: list[str] | None = None,
    params: list[str] | None = None,
    old_name: str = "",
) -> str:
    saved = wf.save_workflow(
        name=name,
        description=description,
        steps=steps,
        preconditions=preconditions,
        params=params,
        old_slug=old_name or None,
    )
    wf.recorder.pending_draft = None
    _broadcast_workflows()
    return f"Saved workflow '{saved['name']}' ({saved['slug']}, {len(saved['steps'])} steps)."


@tool(
    "delete_workflow",
    "Delete a saved workflow by name or slug. Always asks the user for confirmation first.",
    {"name": S("Workflow name or slug to delete")},
    ["name"],
    risk="Delete workflow {name}?",
    group="learning",
)
def delete_workflow_tool(name: str) -> str:
    msg = wf.delete_workflow(name)
    _broadcast_workflows()
    return msg


@tool(
    "run_workflow",
    "Load a saved adaptive workflow as a playbook to execute step by step. "
    "Checks current state first (opening missing apps/URLs), prefers direct tools/shortcuts/browser, "
    "and falls back to UIA/vision/click while enforcing all safety confirmations.",
    {
        "name": S("Workflow name or slug"),
        "params": S("Optional parameter values for {param} placeholders", "object"),
    },
    ["name"],
    group="learning",
)
def run_workflow_tool(name: str, params: dict[str, str] | None = None) -> Result:
    item = wf.get_workflow(name)
    playbook = wf.format_workflow_playbook(item, params=params)
    return Result(playbook, untrusted=True)
