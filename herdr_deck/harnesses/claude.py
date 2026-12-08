"""Claude Code harness adapter."""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

from .base import HarnessAdapter, NormalizedEvent, normalize_plan_steps


class ClaudeAdapter(HarnessAdapter):
    name = "claude"
    display_name = "Claude Code"
    binary = "claude"
    aliases = ("claude-code",)
    supports_hooks = True
    prompt_delivery = "positional"
    blocked_tools = {"Agent", "Task", "TeamCreate"}
    model_map = {
        "fast": "haiku",
        "default": "sonnet",
        "deep": "opus",
    }

    def parse_hook_event(self, event_name: str, payload: Dict[str, Any]) -> NormalizedEvent:
        raw = event_name or payload.get("hook_event_name") or payload.get("event") or ""
        session_id = payload.get("session_id")
        cwd = payload.get("cwd")
        transcript_path = payload.get("transcript_path")

        if raw == "SessionStart":
            return NormalizedEvent(
                kind="SessionStart",
                raw_event=raw,
                session_id=session_id,
                cwd=cwd,
                transcript_path=transcript_path,
            )

        if raw == "UserPromptSubmit":
            return NormalizedEvent(
                kind="PromptSubmit",
                raw_event=raw,
                session_id=session_id,
                cwd=cwd,
                prompt=payload.get("prompt") or "",
                transcript_path=transcript_path,
            )

        if raw == "Notification":
            msg = payload.get("message") or payload.get("title") or "Needs attention"
            return NormalizedEvent(
                kind="Notification",
                raw_event=raw,
                session_id=session_id,
                cwd=cwd,
                message=str(msg),
                transcript_path=transcript_path,
            )

        if raw == "Stop":
            return NormalizedEvent(
                kind="Stop",
                raw_event=raw,
                session_id=session_id,
                cwd=cwd,
                transcript_path=transcript_path,
                last_assistant_message=payload.get("last_assistant_message"),
                error=payload.get("error") or None,
            )

        if raw in ("PreToolUse", "PostToolUse"):
            tool_name = str(payload.get("tool_name") or payload.get("tool") or "")
            inp = payload.get("tool_input") or payload.get("input") or {}
            if isinstance(inp, str):
                try:
                    inp = json.loads(inp)
                except ValueError:
                    inp = {}
            if not isinstance(inp, dict):
                inp = {}

            plan = None
            if tool_name == "TodoWrite" and isinstance(inp.get("todos"), list):
                plan = normalize_plan_steps(inp["todos"])

            err = payload.get("error") or payload.get("tool_error")
            tool_ok = not bool(err) and payload.get("is_error") is not True

            artifact = None
            if raw == "PostToolUse" and tool_ok and tool_name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
                fpath = inp.get("file_path") or inp.get("notebook_path")
                if fpath:
                    op = "write" if tool_name == "Write" else "edit"
                    artifact = {
                        "kind": "file",
                        "path": str(fpath),
                        "label": os.path.basename(str(fpath).rstrip("/")) or str(fpath),
                        "op": op,
                    }

            return NormalizedEvent(
                kind=raw,
                raw_event=raw,
                session_id=session_id,
                cwd=cwd,
                tool_name=tool_name,
                tool_args=inp,
                tool_ok=tool_ok,
                error=str(err) if err else None,
                transcript_path=transcript_path,
                plan=plan,
                artifact=artifact,
            )

        return NormalizedEvent(kind="Unknown", raw_event=raw, session_id=session_id, cwd=cwd)

    def format_deny_response(self, reason: str) -> str:
        return (
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason,
                    }
                }
            )
            + "\n"
        )

    def format_passthrough_response(self, event_name: str) -> str:
        return ""
