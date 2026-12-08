#!/usr/bin/env python3
"""Unified hook engine for Claude Code, Antigravity, and extensible harnesses."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

# Resolve herdr_deck package whether run from repo or ~/.config/herdr-core/hooks/
_HERE = Path(__file__).resolve()
for _cand in (
    _HERE.parent.parent,
    Path.home() / ".local" / "lib" / "herdr-deck",
):
    if (_cand / "herdr_deck").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))
        break

from herdr_deck.harnesses import get_harness  # noqa: E402
from herdr_deck.harnesses.base import clean_prompt_title  # noqa: E402
from herdr_deck.schema import extract_json_from_text, validate_schema  # noqa: E402
from herdr_deck.state import (  # noqa: E402
    append_touched_file,
    now_ms,
    publish_labels,
    short_text,
    update_state,
)


def _read_stdin_json() -> Dict[str, Any]:
    try:
        raw = sys.stdin.read().strip()
        if not raw:
            return {}
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except Exception:
        return {}


_SHORT_CONFIRMATIONS = {
    "да", "ок", "окей", "ага", "угу", "го", "давай", "нет", "не",
    "ok", "okay", "yes", "no", "y", "n", "sure", "yep", "nope", "go", "continue",
}


def _is_substantive_title(candidate: str) -> bool:
    s = candidate.strip().lower().rstrip(".!?,")
    if not s or s in _SHORT_CONFIRMATIONS:
        return False
    return len(s) >= 10


def process_hook(harness_name: str, event_name: str, payload: Dict[str, Any]) -> str:
    adapter = get_harness(harness_name)
    tid = os.environ.get("HC_TERMINAL_ID", "").strip()
    if not tid:
        return adapter.format_passthrough_response(event_name)

    ev = adapter.parse_hook_event(event_name, payload)

    # 1. Block native/hidden subagent tools in favor of hc orchestration
    if ev.kind == "PreToolUse" and adapter.is_blocked_tool(ev.tool_name):
        if os.environ.get("HERDR_DECK_ALLOW_NATIVE_SUBAGENTS") != "1":
            def _mark_blocked_tool(d: Dict[str, Any]) -> None:
                d["harness"] = adapter.name
                d["action"] = short_text(f"Blocked {ev.tool_name} -> use hc", 56)

            st = update_state(tid, _mark_blocked_tool)
            publish_labels(tid, rev=st["rev"], action=st.get("action"))
            reason = (
                f"Native subagent tool '{ev.tool_name}' is disabled inside Herdr. "
                "Use `hc run --bg --name <role> <harness> \"<task>\"` + `hc wait --children all` "
                "(or `hc-deck workflow run <script.py>`) so subagents remain visible and controllable in Herdr."
            )
            return adapter.format_deny_response(reason)

    # 2. Update structured state bus
    def _mutate(d: Dict[str, Any]) -> None:
        d["harness"] = adapter.name
        if ev.session_id:
            d["session_id"] = ev.session_id
        if ev.cwd:
            d["cwd"] = ev.cwd

        if ev.kind == "SessionStart":
            d["phase"] = "idle"
            d["action"] = "Session started"
            d["error"] = None

        elif ev.kind == "PromptSubmit":
            d["phase"] = "thinking"
            d["action"] = "Thinking..."
            d["error"] = None
            if ev.prompt:
                d["task"] = short_text(ev.prompt, 160)
                if not d.get("title_pinned"):
                    derived = clean_prompt_title(ev.prompt)
                    existing = d.get("title") or ""
                    if derived and (not existing or not _is_substantive_title(existing) or _is_substantive_title(derived)):
                        if not existing or _is_substantive_title(derived):
                            d["title"] = derived
                # Clear stale result when a new user prompt starts without an explicit new contract
                if d.get("result") and not d.get("contract"):
                    d["result"] = None

        elif ev.kind == "PreToolUse":
            if ev.plan:
                d["plan"] = ev.plan
                d["phase"] = "planning"
                cur = next((s["title"] for s in ev.plan if s.get("status") == "in_progress"), None)
                d["action"] = short_text(cur, 56) if cur else "Updated plan"
            else:
                d["phase"] = "working"
                if ev.tool_name:
                    d["action"] = adapter.describe_tool_action(ev.tool_name, ev.tool_args)

        elif ev.kind == "PostToolUse":
            target = (
                ev.tool_args.get("file_path")
                or ev.tool_args.get("path")
                or ev.tool_args.get("Path")
                or ev.tool_args.get("TargetFile")
                or ""
            )
            d["last_tool"] = {
                "name": ev.tool_name,
                "target": os.path.basename(str(target).rstrip("/")) if target else None,
                "ok": ev.tool_ok,
                "at": now_ms(),
            }
            if ev.artifact:
                append_touched_file(
                    d,
                    path=ev.artifact["path"],
                    op=ev.artifact.get("op", "edit"),
                )
            if not ev.tool_ok and ev.error:
                d["error"] = short_text(ev.error, 200)
            elif ev.tool_ok:
                d["error"] = None

        elif ev.kind == "Notification":
            d["phase"] = "blocked"
            d["action"] = short_text(ev.message or "Needs attention", 56)

        elif ev.kind == "Stop":
            summary = adapter.extract_summary(ev)
            if summary:
                d["summary"] = short_text(summary, 1000)

            # Auto-resolve typed contract if present and not yet fulfilled
            contract = d.get("contract") if isinstance(d.get("contract"), dict) else None
            if contract and isinstance(contract.get("schema"), dict) and summary:
                existing = d.get("result") if isinstance(d.get("result"), dict) else None
                if not existing or existing.get("turn_id") != contract.get("turn_id") or not existing.get("valid"):
                    parsed, found = extract_json_from_text(summary)
                    if found and not validate_schema(parsed, contract["schema"]):
                        d["result"] = {
                            "turn_id": contract.get("turn_id"),
                            "data": parsed,
                            "valid": True,
                            "submitted_at": now_ms(),
                        }

            if ev.error or ev.termination_reason == "ERROR":
                d["phase"] = "error"
                d["error"] = short_text(ev.error or "Execution error", 200)
                d["action"] = "Error"
            else:
                d["phase"] = "done"
                d["action"] = "Ready"
                d["error"] = None

    st = update_state(tid, _mutate)
    publish_labels(
        tid,
        rev=st["rev"],
        phase=st.get("phase"),
        action=st.get("action"),
        wait=(ev.kind == "Stop"),
    )
    return adapter.format_passthrough_response(event_name)


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--harness", default="claude")
    parser.add_argument("--event", default="")
    args, _ = parser.parse_known_args()

    payload = _read_stdin_json()
    try:
        out = process_hook(args.harness, args.event, payload)
        if out:
            sys.stdout.write(out)
            sys.stdout.flush()
    except Exception:
        # Never block the user's agent on hook failure; emit valid pass-through
        try:
            fallback = get_harness(args.harness).format_passthrough_response(args.event)
            if fallback:
                sys.stdout.write(fallback)
                sys.stdout.flush()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
