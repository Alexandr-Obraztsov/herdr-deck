import json
import os
import tempfile
import unittest
from pathlib import Path

from herdr_deck.cli import main as cli_main
from herdr_deck.harnesses import get_harness
from herdr_deck.roles import catalog, list_roles, load_role
from herdr_deck.state import load_state


class TestRolesAndCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old_state = os.environ.get("HERDR_DECK_STATE_DIR")
        self._old_cfg = os.environ.get("HERDR_DECK_CONFIG_DIR")
        os.environ["HERDR_DECK_STATE_DIR"] = str(Path(self.tmp.name) / "state")
        os.environ["HERDR_DECK_CONFIG_DIR"] = str(Path(self.tmp.name) / "cfg")

    def tearDown(self):
        if self._old_state is None:
            os.environ.pop("HERDR_DECK_STATE_DIR", None)
        else:
            os.environ["HERDR_DECK_STATE_DIR"] = self._old_state
        if self._old_cfg is None:
            os.environ.pop("HERDR_DECK_CONFIG_DIR", None)
        else:
            os.environ["HERDR_DECK_CONFIG_DIR"] = self._old_cfg
        self.tmp.cleanup()

    def test_role_override_project_over_global(self):
        g_roles = Path(os.environ["HERDR_DECK_CONFIG_DIR"]) / "roles"
        g_roles.mkdir(parents=True)
        (g_roles / "reviewer.md").write_text(
            "---\nname: reviewer\nharness: claude\nmodel: default\n---\nGlobal instructions\n",
            encoding="utf-8",
        )
        proj = Path(self.tmp.name) / "repo"
        p_roles = proj / ".herdr-deck" / "roles"
        p_roles.mkdir(parents=True)
        (p_roles / "reviewer.md").write_text(
            "---\nname: reviewer\nharness: antigravity\nmodel: deep\n---\nProject instructions\n",
            encoding="utf-8",
        )
        spec = load_role("reviewer", str(proj))
        self.assertIsNotNone(spec)
        self.assertEqual(spec.harness, "antigravity")
        self.assertEqual(spec.model, "deep")
        self.assertEqual(spec.instructions, "Project instructions")
        self.assertEqual(len(list_roles(str(proj))), 1)

    def test_codex_always_no_daemon(self):
        codex = get_harness("codex")
        cmd = codex.build_launch_cmd(task="Check tests")
        self.assertEqual(cmd[:2], ["codex", "--no-daemon"])
        self.assertEqual(cmd[-1], "Check tests")

    def test_cli_state_set_and_get(self):
        os.environ["HC_TERMINAL_ID"] = "t99"
        os.environ["HC_BIN"] = "/nonexistent/hc"
        try:
            rc = cli_main(["state", "set", "--title", "Auth Audit", "--phase", "working", "--action", "Editing auth.py"])
            self.assertEqual(rc, 0)
            rc = cli_main(["attach", "https://github.com/org/repo/pull/7", "--title", "PR #7"])
            self.assertEqual(rc, 0)
            rc = cli_main(["attach", "/tmp/shot.png", "--title", "Preview Shot"])
            self.assertEqual(rc, 0)
            st = load_state("t99")
            self.assertEqual([a["kind"] for a in st["artifacts"]], ["pr", "image"])
            rc = cli_main(["finish", "--json-data", "{\"done\":true}", "--summary", "All good"])
            self.assertEqual(rc, 0)
            cat = catalog()
            self.assertGreaterEqual(len(cat["harnesses"]), 4)
        finally:
            os.environ.pop("HC_TERMINAL_ID", None)


if __name__ == "__main__":
    unittest.main()
