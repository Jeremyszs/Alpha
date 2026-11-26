import unittest
from unittest.mock import AsyncMock, patch

from deskai import brain, prompt
from deskai.agent import Agent
from deskai.config import settings
from deskai.tools import REGISTRY, select_tools


VALID_GROUPS = {
    "core",
    "system_controls",
    "files",
    "browser",
    "uia",
    "vision",
    "marks",
    "learning",
    "mcp",
    "vault",
}


class ToolRoutingTests(unittest.IsolatedAsyncioTestCase):
    def test_all_registered_tools_have_valid_groups(self):
        self.assertGreaterEqual(len(REGISTRY), 40)
        for name, tool in REGISTRY.items():
            self.assertIn(tool.group, VALID_GROUPS, f"Unexpected group for {name}: {tool.group}")

    def test_common_commands_reduce_schemas_by_at_least_40_percent(self):
        total = len(select_tools("", "", [], has_vision=True, step=2))
        cases = [
            ("turn the volume up", "Notepad (notepad.exe)", "set_volume", "browser_read"),
            ("open youtube", "Notepad (notepad.exe)", "browser_open", "set_volume"),
            ("list my downloads folder", "Notepad (notepad.exe)", "list_dir", "browser_open"),
            ("show me how to save", "Notepad (notepad.exe)", "mark_screen", "delete_paths"),
            ("open notepad", "Desktop", "open_app", "browser_click"),
        ]
        for cmd, fg, expected_present, expected_absent in cases:
            selected = select_tools(cmd, fg, [], has_vision=True, step=0)
            names = [t.name for t in selected]
            self.assertIn(expected_present, names, f"{expected_present} missing for {cmd!r}")
            self.assertNotIn(expected_absent, names, f"{expected_absent} unexpectedly included for {cmd!r}")
            reduction = 1.0 - (len(selected) / total)
            self.assertGreaterEqual(
                reduction,
                0.40,
                f"Expected >=40% reduction for {cmd!r}, got {reduction:.1%} ({len(selected)}/{total})",
            )

    def test_foreground_and_recent_history_activate_groups(self):
        chrome_tools = {t.name for t in select_tools("click the first result", "Google Chrome (chrome.exe)", [], True, 0)}
        self.assertIn("browser_read", chrome_tools)
        self.assertIn("ui_inspect", chrome_tools)

        explorer_tools = {t.name for t in select_tools("sort by newest", "Downloads (explorer.exe)", [], True, 0)}
        self.assertIn("list_dir", explorer_tools)

        history = [
            {"role": "user", "content": "show me settings"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "1", "type": "function", "function": {"name": "mark_screen", "arguments": "{}"}}],
            },
            {"role": "tool", "tool_call_id": "1", "content": "Marked."},
            {"role": "user", "content": "continue"},
        ]
        follow_up = {t.name for t in select_tools("continue", "Notepad (notepad.exe)", history, True, 0)}
        self.assertIn("mark_screen", follow_up)

    def test_deterministic_ordering_core_first_then_group_and_name(self):
        tools = select_tools("open youtube and check downloads", "Chrome (chrome.exe)", [], True, 0)
        keys = [(0 if t.group == "core" else 1, t.group, t.name) for t in tools]
        self.assertEqual(keys, sorted(keys))
        first_non_core = next(i for i, t in enumerate(tools) if t.group != "core")
        self.assertTrue(all(t.group == "core" for t in tools[:first_non_core]))

    def test_widening_on_step_2_and_vision_gating(self):
        all_with_vision = select_tools("open notepad", "Desktop", [], has_vision=True, step=2)
        all_no_vision = select_tools("open notepad", "Desktop", [], has_vision=False, step=2)
        self.assertEqual(len(all_with_vision), len(REGISTRY))
        self.assertTrue(all(t.rung < 4 and t.group != "vision" for t in all_no_vision))
        self.assertLess(len(all_no_vision), len(all_with_vision))

        forced = select_tools("open notepad", "Desktop", [], has_vision=True, step=0, force_all=True)
        self.assertEqual([t.name for t in forced], [t.name for t in all_with_vision])

    async def test_agent_widens_after_unloaded_tool_call(self):
        agent = Agent.__new__(Agent)
        agent.history = []
        agent.tts = unittest.mock.Mock()

        seen_schema_counts: list[int] = []

        async def fake_think(_msgs, schemas, on_text=None):
            seen_schema_counts.append(len(schemas))
            if len(seen_schema_counts) == 1:
                # Call a tool outside the initial subset for "open notepad"
                return brain.Thought(text="", calls=[brain.ToolCall("c1", "set_volume", {"level": 50})])
            return brain.Thought(text="Done.", calls=[])

        with (
            patch.object(prompt, "build", return_value={"role": "system", "content": "sys"}),
            patch.object(brain, "think", side_effect=fake_think),
            patch.object(agent, "_execute", new=AsyncMock(return_value=("Volume is now 50%.", None))),
            patch.object(settings, "vision", True),
        ):
            await agent._think_and_act("open notepad", "Desktop")

        self.assertEqual(len(seen_schema_counts), 2)
        self.assertLess(seen_schema_counts[0], len(REGISTRY))
        self.assertEqual(seen_schema_counts[1], len(REGISTRY))


if __name__ == "__main__":
    unittest.main()
