import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

from herdr_deck.state import load_state, set_contract

_HOOK_PATH = Path(__file__).resolve().parent.parent / "hooks" / "herdr-deck-hook.py"
_SPEC = importlib.util.spec_from_file_location("herdr_deck_hook", _HOOK_PATH)
_HOOK_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_HOOK_MOD)
process_hook = _HOOK_MOD.process_hook


class TestHooks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old_state_dir = os.environ.get("HERDR_DECK_STATE_DIR")
        self._old_tid = os.environ.get("HC_TERMINAL_ID")
        self._old_allow = os.environ.get("HERDR_DECK_ALLOW_NATIVE_SUBAGENTS")
        os.environ["HERDR_DECK_STATE_DIR"] = self.tmp.name
        os.environ["HC_TERMINAL_ID"] = "t42"
        os.environ["HC_BIN"] = "/nonexistent/hc"
        os.environ.pop("HERDR_DECK_ALLOW_NATIVE_SUBAGENTS", None)

    def tearDown(self):
        if self._old_state_dir is None:
            os.environ.pop("HERDR_DECK_STATE_DIR", None)
        else:
            os.environ["HERDR_DECK_STATE_DIR"] = self._old_state_dir
        if self._old_tid is None:
            os.environ.pop("HC_TERMINAL_ID", None)
        else:
            os.environ["HC_TERMINAL_ID"] = self._old_tid
        if self._old_allow is None:
            os.environ.pop("HERDR_DECK_ALLOW_NATIVE_SUBAGENTS", None)
        else:
            os.environ["HERDR_DECK_ALLOW_NATIVE_SUBAGENTS"] = self._old_allow
        self.tmp.cleanup()

    def test_outside_herdr_passthrough(self):
        os.environ.pop("HC_TERMINAL_ID", None)
        self.assertEqual(process_hook("antigravity", "PreToolUse", {"toolCall": {"name": "invoke_subagent"}}), "")
        self.assertEqual(process_hook("antigravity", "Stop", {}), '{"decision":""}\n')
        self.assertEqual(process_hook("claude", "PreToolUse", {"tool_name": "Agent"}), "")

    def test_antigravity_stdout_contracts_and_blocking(self):
        # Pass-through PreToolUse MUST emit empty string
        out = process_hook(
            "antigravity",
            "PreToolUse",
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "pytest"}}},
        )
        self.assertEqual(out, "")
        st = load_state("t42")
        self.assertEqual(st["phase"], "working")
        self.assertIn("pytest", st["action"])

        # Blocked subagent tool emits deny JSON
        deny = process_hook(
            "antigravity",
            "PreToolUse",
            {"toolCall": {"name": "default_api:invoke_subagent", "args": {"TypeName": "research"}}},
        )
        parsed = json.loads(deny)
        self.assertEqual(parsed["decision"], "deny")
        self.assertIn("hc run --bg", parsed["reason"])

        # Escape hatch allows native subagent
        os.environ["HERDR_DECK_ALLOW_NATIVE_SUBAGENTS"] = "1"
        self.assertEqual(
            process_hook("antigravity", "PreToolUse", {"toolCall": {"name": "invoke_subagent", "args": {}}}),
            "",
        )

    def test_antigravity_plan_artifact_and_transcript_stop(self):
        process_hook("antigravity", "PreInvocation", {"lastUserInput": "Fix auth bug", "cwd": "/repo"})
        st = load_state("t42")
        self.assertEqual(st["title"], "Fix auth bug")
        self.assertEqual(st["phase"], "thinking")

        # Short confirmation follow-up must NOT overwrite a substantive title
        process_hook("antigravity", "PreInvocation", {"lastUserInput": "да", "cwd": "/repo"})
        st = load_state("t42")
        self.assertEqual(st["title"], "Fix auth bug")

        out_pre = process_hook(
            "antigravity",
            "PreToolUse",
            {
                "toolCall": {
                    "name": "default_api:update_steps",
                    "args": {"steps": [{"title": "Inspect auth", "status": "in_progress"}]},
                }
            },
        )
        self.assertEqual(out_pre, "")
        st = load_state("t42")
        self.assertEqual(st["phase"], "planning")
        self.assertEqual(st["plan"], [{"title": "Inspect auth", "status": "in_progress"}])

        out_post = process_hook(
            "antigravity",
            "PostToolUse",
            {"toolCall": {"name": "edit_file", "args": {"Path": "/repo/src/auth.py"}}},
        )
        self.assertEqual(out_post, "{}\n")
        st = load_state("t42")
        self.assertEqual(st["touched_files"][0]["path"], "/repo/src/auth.py")
        self.assertEqual(st["artifacts"], [])

        # Set a typed contract and verify Stop auto-extracts from transcriptPath
        set_contract("t42", "turn-1", {"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}})
        transcript = Path(self.tmp.name) / "transcript.jsonl"
        transcript.write_text(
            json.dumps({"role": "assistant", "content": "All fixed.\n```json\n{\"ok\": true}\n```"}) + "\n",
            encoding="utf-8",
        )
        out_stop = process_hook(
            "antigravity",
            "Stop",
            {"transcriptPath": str(transcript), "terminationReason": "NO_TOOL_CALL"},
        )
        self.assertEqual(out_stop, '{"decision":""}\n')
        st = load_state("t42")
        self.assertEqual(st["phase"], "done")
        self.assertEqual(st["result"]["data"], {"ok": True})
        self.assertTrue(st["result"]["valid"])

    def test_claude_blocking_plan_artifacts_and_stop(self):
        deny = process_hook("claude", "PreToolUse", {"tool_name": "Agent", "tool_input": {}})
        parsed = json.loads(deny)
        self.assertEqual(parsed["hookSpecificOutput"]["permissionDecision"], "deny")

        self.assertEqual(
            process_hook(
                "claude",
                "PreToolUse",
                {"tool_name": "TodoWrite", "tool_input": {"todos": [{"content": "Run tests", "status": "completed"}]}},
            ),
            "",
        )
        st = load_state("t42")
        self.assertEqual(st["plan"], [{"title": "Run tests", "status": "done"}])

        process_hook("claude", "PostToolUse", {"tool_name": "Write", "tool_input": {"file_path": "/repo/a.py"}})
        process_hook("claude", "Stop", {"last_assistant_message": "Implemented a.py"})
        st = load_state("t42")
        self.assertEqual(st["phase"], "done")
        self.assertEqual(st["summary"], "Implemented a.py")
        self.assertEqual(st["touched_files"][0]["path"], "/repo/a.py")


if __name__ == "__main__":
    unittest.main()
