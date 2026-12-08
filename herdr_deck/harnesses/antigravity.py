"""Antigravity harness adapter."""
from __future__ import annotations

import json
import os
from typing import Any, Dict

from .base import HarnessAdapter, NormalizedEvent, normalize_plan_steps


def _strip_tool_prefix(name: str) -> str:
    if name.startswith("default_api:"):
        return name[len("default_api:") :]
    return name


class AntigravityAdapter(HarnessAdapter):
    name = "antigravity"
    display_name = "Antigravity"
    binary = "agy"
    aliases = ("agy",)
    supports_hooks = True
    prompt_delivery = "positional"
    blocked_tools = {"invoke_subagent", "define_subagent", "run_workflow", "swarm"}
    model_map = {
        "fast": "flash",
        "default": "inherit",
        "deep": "pro",
    }

    def parse_hook_event(self, event_name: str, payload: Dict[str, Any]) -> NormalizedEvent:
        raw = event_name or payload.get("hookEventName") or payload.get("event") or ""
        session_id = payload.get("conversationId") or payload.get("session_id")
        cwd = payload.get("cwd")
        transcript_path = payload.get("transcriptPath")

        if raw == "SessionStart":
            return NormalizedEvent(
                kind="SessionStart",
                raw_event=raw,
                session_id=session_id,
                cwd=cwd,
                transcript_path=transcript_path,
            )

        if raw == "PreInvocation":
            return NormalizedEvent(
                kind="PromptSubmit",
                raw_event=raw,
                session_id=session_id,
                cwd=cwd,
                prompt=payload.get("lastUserInput") or "",
                transcript_path=transcript_path,
            )

        if raw == "Stop":
            term_reason = payload.get("terminationReason")
            err = payload.get("error") or None
            if not err and term_reason == "ERROR":
                err = "Execution terminated with ERROR"
            return NormalizedEvent(
                kind="Stop",
                raw_event=raw,
                session_id=session_id,
                cwd=cwd,
                transcript_path=transcript_path,
                error=err,
                termination_reason=term_reason,
            )

        if raw in ("PreToolUse", "PostToolUse"):
            tc = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
            raw_tool = str(tc.get("name") or payload.get("tool_name") or payload.get("tool") or "")
            tool_name = _strip_tool_prefix(raw_tool)
            args = tc.get("args") if isinstance(tc.get("args"), dict) else (payload.get("tool_input") or {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            if not isinstance(args, dict):
                args = {}

            plan = None
            if tool_name == "update_steps" and isinstance(args.get("steps"), list):
                plan = normalize_plan_steps(args["steps"])

            err = payload.get("error") or None
            tool_ok = not bool(err)

            artifact = None
            if raw == "PostToolUse" and tool_ok and tool_name in ("write_file", "edit_file"):
                fpath = args.get("Path") or args.get("path") or args.get("file_path") or args.get("TargetFile")
                if fpath:
                    op = "write" if tool_name == "write_file" else "edit"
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
                tool_args=args,
                tool_ok=tool_ok,
                error=str(err) if err else None,
                transcript_path=transcript_path,
                plan=plan,
                artifact=artifact,
            )

        return NormalizedEvent(kind="Unknown", raw_event=raw, session_id=session_id, cwd=cwd)

    def format_deny_response(self, reason: str) -> str:
        return json.dumps({"decision": "deny", "reason": reason}) + "\n"

    def format_passthrough_response(self, event_name: str) -> str:
        # CRITICAL: PreToolUse pass-through MUST print nothing so Antigravity keeps its own permission policy.
        if event_name == "PreToolUse":
            return ""
        if event_name == "Stop":
            return '{"decision":""}\n'
        return "{}\n"
