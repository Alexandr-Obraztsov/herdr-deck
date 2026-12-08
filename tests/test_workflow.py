import asyncio
import os
import tempfile
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from herdr_deck.control import DeckClient, NoResultError, SubprocessHcBackend
from herdr_deck.state import update_state
from herdr_deck.workflow import Workflow, agent, run_workflow_coro, get_workflow, list_workflows


class FakeHcBackend:
    """In-memory fake hc backend for deterministic workflow & retry tests."""

    def __init__(self, script_fn):
        self.script_fn = script_fn
        self.counter = 0
        self.terminals: Dict[str, Dict[str, Any]] = {}
        self.sent: List[tuple[str, str]] = []
        self.killed: List[str] = []

    def run_bg(self, cmd, *, name=None, cwd=None, labels=None, env=None, no_notify=False) -> str:
        self.counter += 1
        tid = f"t{self.counter}"
        prompt = cmd[-1] if cmd else ""
        self.terminals[tid] = {
            "address": tid,
            "name": name,
            "cwd": cwd,
            "status": "working",
            "state": "live",
            "labels": dict(labels or {}),
            "turns": 1,
            "last_prompt": prompt,
            "screen": "",
        }
        return tid

    def send(self, tid: str, message: str, *, wait: bool = False) -> Dict[str, Any]:
        self.sent.append((tid, message))
        t = self.terminals[tid]
        t["turns"] += 1
        t["last_prompt"] = message
        t["status"] = "working"
        return {"ok": True}

    def wait(self, tids: List[str], *, mode: str = "all", timeout: int = 180) -> Dict[str, Any]:
        for tid in tids:
            t = self.terminals[tid]
            reply = self.script_fn(tid, t["turns"], t["last_prompt"])
            t["screen"] = reply
            t["status"] = "idle"
            update_state(tid, lambda d, r=reply: d.update({"summary": r, "phase": "done"}))
        return {"reason": "done"}

    def ls(self) -> List[Dict[str, Any]]:
        return list(self.terminals.values())

    def get(self, tid: str) -> Dict[str, Any]:
        return self.terminals.get(tid, {})

    def read(self, tid: str, *, lines: int = 80) -> str:
        return self.terminals.get(tid, {}).get("screen", "")

    def interrupt(self, tid: str) -> None:
        pass

    def kill(self, tid: str, *, rm: bool = True) -> None:
        self.killed.append(tid)
        if rm:
            self.terminals.pop(tid, None)

    def label(self, tid: str, labels: Dict[str, str]) -> None:
        if tid in self.terminals:
            self.terminals[tid]["labels"].update(labels)


class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old_state_dir = os.environ.get("HERDR_DECK_STATE_DIR")
        self._old_cfg_dir = os.environ.get("HERDR_DECK_CONFIG_DIR")
        os.environ["HERDR_DECK_STATE_DIR"] = self.tmp.name
        os.environ["HERDR_DECK_CONFIG_DIR"] = self.tmp.name

    def tearDown(self):
        if self._old_state_dir is None:
            os.environ.pop("HERDR_DECK_STATE_DIR", None)
        else:
            os.environ["HERDR_DECK_STATE_DIR"] = self._old_state_dir
        if self._old_cfg_dir is None:
            os.environ.pop("HERDR_DECK_CONFIG_DIR", None)
        else:
            os.environ["HERDR_DECK_CONFIG_DIR"] = self._old_cfg_dir
        self.tmp.cleanup()

    def test_zero_ceremony_and_parallel_and_retry(self):
        def responder(tid: str, turn: int, prompt: str) -> str:
            if "Discover" in prompt:
                return 'Found files:\n```json\n["a.py", "b.py"]\n```'
            if "Review" in prompt or "Validation errors" in prompt or "No valid JSON" in prompt:
                # First turn returns invalid JSON for a.py to test automatic retry!
                if tid == "t2" and turn == 1:
                    return "Forgot JSON block"
                return '```json\n{"ok": true}\n```'
            return "Plain summary without schema"

        backend = FakeHcBackend(responder)
        wf = Workflow(name="test-wf", cwd=self.tmp.name, backend=backend)

        async def main(w: Workflow):
            w.phase("Discover")
            files = await w.run(
                agent(
                    prompt="Discover files",
                    schema={"type": "array", "items": {"type": "string"}},
                )
            )
            w.phase("Review")
            reviews = await w.parallel(
                files,
                lambda f: agent(
                    name=f"rev-{f}",
                    prompt=f"Review {f}",
                    schema={"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}},
                ),
                max_concurrency=2,
            )
            w.phase("Session")
            s = await w.session(name="helper")
            plain = await s.ask("Summarize")
            await s.close()
            return {"files": files, "reviews": reviews, "plain": plain}

        out = asyncio.run(run_workflow_coro(wf, main))
        self.assertEqual(out["files"], ["a.py", "b.py"])
        self.assertEqual(out["reviews"], [{"ok": True}, {"ok": True}])
        self.assertEqual(out["plain"], "Plain summary without schema")
        # Verify retry happened once for t2
        self.assertTrue(any(tid == "t2" for tid, _ in backend.sent))

        saved = get_workflow(wf.id)
        self.assertIsNotNone(saved)
        self.assertEqual(saved["status"], "done")
        self.assertEqual(len(saved["phases"]), 3)
        self.assertTrue(any(e["id"] == wf.id for e in list_workflows()))

    def test_exhausted_retries_raises(self):
        backend = FakeHcBackend(lambda tid, turn, prompt: "No json ever")
        client = DeckClient(backend=backend)
        sp = client.spawn(task="Do work", schema={"type": "object", "required": ["x"]})
        with self.assertRaises(NoResultError):
            client.wait_and_resolve(sp.tid, turn_id=sp.turn_id, schema=sp.schema, max_retries=1)

    def test_subprocess_backend_alnum_tid_no_notify_and_single_wait(self):
        backend = SubprocessHcBackend(hc_bin="hc")
        calls: List[List[str]] = []

        class _Proc:
            def __init__(self, stdout: str, returncode: int = 0) -> None:
                self.stdout = stdout
                self.stderr = ""
                self.returncode = returncode

        def fake_run(cmd, capture_output=True, text=True):
            calls.append(list(cmd))
            if cmd[1] == "run":
                return _Proc("t2s started\n")
            return _Proc('{"reason":"done"}')

        with patch("herdr_deck.control.subprocess.run", side_effect=fake_run):
            tid = backend.run_bg(["sh", "-c", "echo hi"], name="worker", no_notify=True)
            res = backend.wait([tid], timeout=45)

        self.assertEqual(tid, "t2s")
        self.assertIn("--no-notify", calls[0])
        self.assertEqual(calls[1], ["hc", "wait", "--json", "--timeout", "45", "t2s"])
        self.assertEqual(res, {"reason": "done"})


if __name__ == "__main__":
    unittest.main()
