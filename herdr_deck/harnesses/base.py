"""Base interface and shared helpers for pluggable harness adapters."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set

from ..state import short_text

_HC_TAG_RE = re.compile(r"^<hc\b[^>]*>(.*?)</hc>\s*", re.DOTALL)


@dataclass
class NormalizedEvent:
    kind: str  # SessionStart | PromptSubmit | PreToolUse | PostToolUse | Notification | Stop | Unknown
    raw_event: str
    session_id: Optional[str] = None
    cwd: Optional[str] = None
    prompt: Optional[str] = None
    tool_name: Optional[str] = None
    tool_args: Dict[str, Any] = field(default_factory=dict)
    tool_ok: bool = True
    error: Optional[str] = None
    message: Optional[str] = None
    transcript_path: Optional[str] = None
    last_assistant_message: Optional[str] = None
    termination_reason: Optional[str] = None
    plan: Optional[List[Dict[str, str]]] = None
    artifact: Optional[Dict[str, str]] = None


def clean_prompt_title(prompt: str, limit: int = 56) -> Optional[str]:
    if not prompt:
        return None
    s = prompt.strip()
    m = _HC_TAG_RE.match(s)
    if m:
        s = m.group(1).strip() or s[m.end() :].strip()
    first_line = next((line.strip() for line in s.splitlines() if line.strip()), "")
    if not first_line:
        return None
    # Strip markdown heading markers or leading bullets
    first_line = re.sub(r"^[#*\-\s]+", "", first_line).strip()
    return short_text(first_line, limit) if first_line else None


def read_jsonl_tail_assistant(path: Optional[str], max_bytes: int = 65536) -> Optional[str]:
    """Read the last assistant text message from a JSONL transcript without scanning the whole file."""
    if not path or not os.path.isfile(path):
        return None
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()  # discard partial line
            chunk = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None

    lines = [line.strip() for line in chunk.splitlines() if line.strip()]
    for line in reversed(lines):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        text = _extract_assistant_text_from_record(obj)
        if text:
            return text
    return None


def _extract_assistant_text_from_record(obj: Any) -> Optional[str]:
    if not isinstance(obj, dict):
        return None
    # Claude Code transcript format: {"type": "assistant", "message": {"content": [{"type": "text", "text": "..."}]}}
    # or {"role": "assistant", "content": ...}
    role = obj.get("role") or obj.get("type")
    msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj
    if role in ("assistant", "model", "PLANNER_RESPONSE", "plannerResponse"):
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            parts = [
                p.get("text", "")
                for p in content
                if isinstance(p, dict) and p.get("type") in (None, "text", "output_text") and isinstance(p.get("text"), str)
            ]
            joined = "\n".join(p.strip() for p in parts if p.strip())
            if joined:
                return joined
    # Antigravity transcript format variations
    for key in ("plannerResponse", "response", "text", "output"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, dict):
            nested = val.get("response") or val.get("text") or val.get("modifiedResponse")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return None


def normalize_plan_steps(raw_steps: Any) -> Optional[List[Dict[str, str]]]:
    if not isinstance(raw_steps, list) or not raw_steps:
        return None
    out: List[Dict[str, str]] = []
    for s in raw_steps:
        if not isinstance(s, dict):
            continue
        title = s.get("title") or s.get("content") or s.get("subject") or s.get("activeForm") or ""
        status = str(s.get("status") or "pending")
        if status == "completed":
            status = "done"
        if title:
            out.append({"title": str(title), "status": status})
    return out or None


class HarnessAdapter:
    """Base plugin contract for CLI agent harnesses."""

    name: str = "generic"
    display_name: str = "Generic"
    binary: str = ""
    aliases: Sequence[str] = ()
    supports_hooks: bool = False
    prompt_delivery: str = "positional"  # "positional" | "wait_send"
    blocked_tools: Set[str] = set()
    model_map: Dict[str, str] = {}

    def resolve_model(self, model: Optional[str]) -> Optional[str]:
        if not model:
            return None
        return self.model_map.get(model, model)

    def build_launch_cmd(
        self,
        *,
        task: Optional[str] = None,
        model: Optional[str] = None,
        extra_args: Optional[List[str]] = None,
    ) -> List[str]:
        cmd = [self.binary or self.name]
        resolved = self.resolve_model(model)
        if resolved:
            cmd.extend(["--model", resolved])
        if extra_args:
            cmd.extend(extra_args)
        if task and self.prompt_delivery == "positional":
            cmd.append(task)
        return cmd

    def parse_hook_event(self, event_name: str, payload: Dict[str, Any]) -> NormalizedEvent:
        return NormalizedEvent(kind="Unknown", raw_event=event_name)

    def describe_tool_action(self, tool_name: str, args: Dict[str, Any]) -> str:
        summary = args.get("toolSummary")
        if summary:
            return short_text(summary, 52)
        p = args.get("file_path") or args.get("path") or args.get("Path") or args.get("TargetFile") or ""
        if p:
            base = os.path.basename(str(p).rstrip("/")) or str(p)
            return short_text(f"{tool_name}: {base}", 52)
        cmd = args.get("command") or args.get("CommandLine") or args.get("cmd") or ""
        if cmd:
            return short_text(f"Run: {cmd}", 52)
        q = args.get("pattern") or args.get("query") or args.get("Query") or ""
        if q:
            return short_text(f"Search: {q}", 52)
        return short_text(f"Tool: {tool_name}", 52)

    def extract_summary(self, ev: NormalizedEvent) -> Optional[str]:
        if ev.last_assistant_message:
            return ev.last_assistant_message.strip()
        return read_jsonl_tail_assistant(ev.transcript_path)

    def is_blocked_tool(self, tool_name: Optional[str]) -> bool:
        if not tool_name:
            return False
        return tool_name in self.blocked_tools

    def format_deny_response(self, reason: str) -> str:
        return json.dumps({"decision": "deny", "reason": reason}) + "\n"

    def format_passthrough_response(self, event_name: str) -> str:
        return ""

    def to_metadata(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "binary": self.binary or self.name,
            "supports_hooks": self.supports_hooks,
            "prompt_delivery": self.prompt_delivery,
            "blocked_tools": sorted(self.blocked_tools),
            "model_map": dict(self.model_map),
        }
