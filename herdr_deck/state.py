"""Unified structured state bus (~/.config/herdr-core/deck/state/<tid>.json) + hc label bridge."""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .paths import atomic_write_json, read_json_safe, state_dir, state_path

SCHEMA_VERSION = 1
MAX_ARTIFACTS = 25

VALID_PHASES = {
    "thinking",
    "planning",
    "working",
    "waiting",
    "blocked",
    "done",
    "error",
    "idle",
}


def now_ms() -> int:
    return int(time.time() * 1000)


def short_text(text: Any, limit: int = 64) -> str:
    s = " ".join(str(text or "").split())
    if len(s) <= limit:
        return s
    return s[: max(0, limit - 3)] + "..."


def sanitize_label_value(text: Any, limit: int = 56) -> str:
    s = short_text(text, limit)
    # Keep labels clean single-line ASCII/UTF-8 without control chars
    return re.sub(r"[\r\n\t\x00-\x1f]", " ", s).strip()


def empty_state(tid: str) -> Dict[str, Any]:
    ts = now_ms()
    return {
        "version": SCHEMA_VERSION,
        "tid": tid,
        "parent": os.environ.get("HC_PARENT_ID") or None,
        "harness": None,
        "model": None,
        "role": None,
        "workflow_id": None,
        "workflow_phase": None,
        "session_id": None,
        "cwd": None,
        "phase": "idle",
        "title": None,
        "title_pinned": False,
        "task": None,
        "action": None,
        "last_tool": None,
        "plan": [],
        "artifacts": [],
        "touched_files": [],
        "contract": None,
        "result": None,
        "summary": None,
        "error": None,
        "rev": ts,
        "updated_at": ts,
    }


def load_state(tid: str) -> Dict[str, Any]:
    data = read_json_safe(state_path(tid))
    if not isinstance(data, dict):
        return empty_state(tid)
    merged = empty_state(tid)
    merged.update(data)
    merged["tid"] = tid
    return merged


def write_state(tid: str, data: Dict[str, Any]) -> Dict[str, Any]:
    ts = now_ms()
    data["version"] = SCHEMA_VERSION
    data["tid"] = tid
    data["rev"] = ts
    data["updated_at"] = ts
    atomic_write_json(state_path(tid), data)
    return data


def update_state(tid: str, mutator: Callable[[Dict[str, Any]], None]) -> Dict[str, Any]:
    data = load_state(tid)
    mutator(data)
    return write_state(tid, data)


def append_artifact(
    data: Dict[str, Any],
    *,
    path: str,
    kind: str = "file",
    label: Optional[str] = None,
    op: str = "attach",
) -> None:
    if not path:
        return
    arts: List[Dict[str, Any]] = list(data.get("artifacts") or [])
    entry = {
        "kind": kind,
        "path": str(path),
        "label": label or os.path.basename(str(path).rstrip("/")) or str(path),
        "op": op,
        "at": now_ms(),
    }
    arts = [a for a in arts if a.get("path") != entry["path"]]
    arts.append(entry)
    if len(arts) > MAX_ARTIFACTS:
        arts = arts[-MAX_ARTIFACTS:]
    data["artifacts"] = arts


def append_touched_file(data: Dict[str, Any], path: str, op: str = "edit") -> None:
    if not path:
        return
    files: List[Dict[str, Any]] = list(data.get("touched_files") or [])
    entry = {
        "path": str(path),
        "label": os.path.basename(str(path).rstrip("/")) or str(path),
        "op": op,
        "at": now_ms(),
    }
    files = [f for f in files if f.get("path") != entry["path"]]
    files.append(entry)
    if len(files) > 30:
        files = files[-30:]
    data["touched_files"] = files


def set_contract(tid: str, turn_id: str, schema: Optional[Dict[str, Any]], required: bool = True) -> Dict[str, Any]:
    def _mutate(d: Dict[str, Any]) -> None:
        d["contract"] = {
            "turn_id": turn_id,
            "schema": schema,
            "required": required,
            "created_at": now_ms(),
        }
        d["result"] = None

    return update_state(tid, _mutate)


def record_result(
    tid: str,
    *,
    turn_id: Optional[str],
    data: Any,
    valid: bool = True,
    summary: Optional[str] = None,
    phase: Optional[str] = "done",
) -> Dict[str, Any]:
    def _mutate(d: Dict[str, Any]) -> None:
        d["result"] = {
            "turn_id": turn_id or (d.get("contract") or {}).get("turn_id"),
            "data": data,
            "valid": valid,
            "submitted_at": now_ms(),
        }
        if summary is not None:
            d["summary"] = short_text(summary, 1000)
        if phase:
            d["phase"] = phase
            if phase == "done":
                d["action"] = "Ready"
                d["error"] = None

    return update_state(tid, _mutate)


def list_states() -> List[Dict[str, Any]]:
    sdir = state_dir()
    if not sdir.exists():
        return []
    out: List[Dict[str, Any]] = []
    for p in sorted(sdir.glob("*.json")):
        data = read_json_safe(p)
        if isinstance(data, dict) and data.get("tid"):
            out.append(data)
    return out


def gc_states(live_tids: set[str]) -> List[str]:
    """Remove state files whose tid is not in live_tids. Returns removed filenames."""
    sdir = state_dir()
    if not sdir.exists():
        return []
    removed: List[str] = []
    for p in list(sdir.glob("*.json")):
        data = read_json_safe(p)
        tid = data.get("tid") if isinstance(data, dict) else None
        if not tid or tid not in live_tids:
            try:
                p.unlink()
                removed.append(p.name)
            except OSError:
                pass
    return removed


def publish_labels(
    tid: str,
    *,
    rev: Optional[int] = None,
    phase: Optional[str] = None,
    action: Optional[str] = None,
    workflow_id: Optional[str] = None,
    role: Optional[str] = None,
    hc_bin: Optional[str] = None,
    wait: bool = False,
) -> None:
    """Publish lightweight state labels to hc so herdr-app reacts immediately."""
    if not tid:
        return
    binary = hc_bin or os.environ.get("HC_BIN") or "hc"
    pairs: List[str] = []
    if rev is not None:
        pairs.append(f"state_rev={rev}")
    if phase:
        pairs.append(f"deck_phase={sanitize_label_value(phase, 24)}")
    if action:
        pairs.append(f"action={sanitize_label_value(action, 56)}")
    if workflow_id is not None:
        pairs.append(f"deck_wf={sanitize_label_value(workflow_id, 48)}")
    if role is not None:
        pairs.append(f"deck_role={sanitize_label_value(role, 32)}")
    if not pairs:
        return

    cmd = [binary, "label", tid, *pairs]
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        if wait:
            try:
                proc.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                pass
    except OSError:
        pass
