"""Agent control API over herdr-core (hc) with dependency-injected backend for testability."""
from __future__ import annotations

import json
import os
import re
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol

from .harnesses import get_harness
from .harnesses.base import clean_prompt_title
from .paths import read_json_safe, state_path
from .roles import RoleSpec, load_role
from .schema import extract_json_from_text, validate_schema
from .state import (
    empty_state,
    gc_states,
    list_states,
    load_state,
    now_ms,
    publish_labels,
    record_result,
    set_contract,
    short_text,
    update_state,
    write_state,
)


class DeckError(Exception):
    """Base error for herdr-deck orchestration."""


class AgentBlockedError(DeckError):
    def __init__(self, tid: str, detail: str = "") -> None:
        self.tid = tid
        self.detail = detail
        super().__init__(f"Agent {tid} is blocked and requires user input: {detail}".strip())


class SchemaValidationError(DeckError):
    def __init__(self, tid: str, errors: List[str], raw: Any = None) -> None:
        self.tid = tid
        self.errors = errors
        self.raw = raw
        super().__init__(f"Agent {tid} output failed schema validation: {'; '.join(errors)}")


class NoResultError(DeckError):
    def __init__(self, tid: str, message: str = "No valid result produced") -> None:
        self.tid = tid
        super().__init__(f"Agent {tid}: {message}")


@dataclass
class AgentResult:
    tid: str
    data: Any
    summary: str
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    plan: List[Dict[str, Any]] = field(default_factory=list)
    state: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tid": self.tid,
            "data": self.data,
            "summary": self.summary,
            "artifacts": self.artifacts,
            "plan": self.plan,
        }


@dataclass
class SpawnedAgent:
    tid: str
    name: Optional[str]
    harness: str
    role: Optional[str]
    cwd: Optional[str]
    turn_id: str
    schema: Optional[Dict[str, Any]] = None
    worktree_path: Optional[str] = None


class HcBackend(Protocol):
    def run_bg(
        self,
        cmd: List[str],
        *,
        name: Optional[str] = None,
        cwd: Optional[str] = None,
        labels: Optional[Dict[str, str]] = None,
        env: Optional[Dict[str, str]] = None,
        no_notify: bool = False,
    ) -> str: ...

    def send(self, tid: str, message: str, *, wait: bool = False) -> Dict[str, Any]: ...

    def wait(self, tids: List[str], *, mode: str = "all", timeout: int = 180) -> Dict[str, Any]: ...

    def ls(self) -> List[Dict[str, Any]]: ...

    def get(self, tid: str) -> Dict[str, Any]: ...

    def read(self, tid: str, *, lines: int = 80) -> str: ...

    def interrupt(self, tid: str) -> None: ...

    def kill(self, tid: str, *, rm: bool = True) -> None: ...

    def label(self, tid: str, labels: Dict[str, str]) -> None: ...


class SubprocessHcBackend:
    """Production backend invoking the `hc` CLI."""

    def __init__(self, hc_bin: Optional[str] = None) -> None:
        self.hc_bin = hc_bin or os.environ.get("HC_BIN") or "hc"

    def _run(self, args: List[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            [self.hc_bin, *args],
            capture_output=True,
            text=True,
        )
        if check and proc.returncode != 0:
            msg = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
            raise DeckError(f"hc {' '.join(args[:2])} failed: {msg}")
        return proc

    def run_bg(
        self,
        cmd: List[str],
        *,
        name: Optional[str] = None,
        cwd: Optional[str] = None,
        labels: Optional[Dict[str, str]] = None,
        env: Optional[Dict[str, str]] = None,
        no_notify: bool = False,
    ) -> str:
        args = ["run", "--bg", "--json"]
        if no_notify:
            args.append("--no-notify")
        if name:
            args.extend(["--name", name])
        if cwd:
            args.extend(["--cwd", cwd])
        if labels:
            for k, v in labels.items():
                args.extend(["--label", f"{k}={v}"])
        args.append("--")
        if env:
            args.extend(["env", *(f"{k}={v}" for k, v in env.items())])
        args.extend(cmd)
        proc = self._run(args)
        try:
            payload = json.loads(proc.stdout.strip())
            tid = payload.get("address") or payload.get("id") or payload.get("terminal")
            if tid:
                return str(tid)
        except ValueError:
            pass
        # Fallback: parse base-36 terminal IDs like t12, t2s, remote/t1d
        m = re.search(r"\b([a-zA-Z0-9_-]+/)?t[a-z0-9]+\b", proc.stdout)
        if m:
            return m.group(0)
        raise DeckError(f"Could not parse terminal ID from hc run output: {proc.stdout!r}")

    def send(self, tid: str, message: str, *, wait: bool = False) -> Dict[str, Any]:
        args = ["send", "--json"]
        if wait:
            args.append("--wait")
        args.extend([tid, message])
        proc = self._run(args)
        try:
            return json.loads(proc.stdout.strip() or "{}")
        except ValueError:
            return {"ok": True, "raw": proc.stdout}

    def wait(self, tids: List[str], *, mode: str = "all", timeout: int = 180) -> Dict[str, Any]:
        if not tids:
            return {"reason": "empty"}
        if len(tids) == 1:
            proc = self._run(["wait", "--json", "--timeout", str(timeout), tids[0]], check=False)
            try:
                return json.loads(proc.stdout.strip() or "{}")
            except ValueError:
                return {"reason": "unknown", "returncode": proc.returncode, "raw": proc.stdout}

        results: Dict[str, Any] = {}
        with ThreadPoolExecutor(max_workers=len(tids)) as pool:
            futs = {pool.submit(self.wait, [tid], timeout=timeout): tid for tid in tids}
            for fut in as_completed(futs):
                tid = futs[fut]
                results[tid] = fut.result()
                if mode == "any":
                    return {"mode": "any", "tid": tid, "result": results[tid]}
        return {"mode": "all", "results": results}

    def ls(self) -> List[Dict[str, Any]]:
        proc = self._run(["ls", "--json"], check=False)
        if proc.returncode != 0:
            return []
        try:
            data = json.loads(proc.stdout.strip() or "[]")
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and isinstance(data.get("terminals"), list):
                return data["terminals"]
            return []
        except ValueError:
            return []

    def get(self, tid: str) -> Dict[str, Any]:
        proc = self._run(["get", "--json", tid], check=False)
        if proc.returncode != 0:
            return {}
        try:
            data = json.loads(proc.stdout.strip() or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def read(self, tid: str, *, lines: int = 80) -> str:
        proc = self._run(["read", "--lines", str(lines), tid], check=False)
        return proc.stdout if proc.returncode == 0 else ""

    def interrupt(self, tid: str) -> None:
        self._run(["interrupt", tid], check=False)

    def kill(self, tid: str, *, rm: bool = True) -> None:
        self._run(["kill", tid], check=False)
        if rm:
            self._run(["rm", tid], check=False)

    def label(self, tid: str, labels: Dict[str, str]) -> None:
        pairs = [f"{k}={v}" for k, v in labels.items()]
        if pairs:
            self._run(["label", tid, *pairs], check=False)


def _new_turn_id() -> str:
    return f"turn-{uuid.uuid4().hex[:10]}"


def build_agent_prompt(
    task: str,
    *,
    role_spec: Optional[RoleSpec] = None,
    schema: Optional[Dict[str, Any]] = None,
    turn_id: Optional[str] = None,
    parent_tid: Optional[str] = None,
) -> str:
    parts: List[str] = []
    if role_spec and role_spec.instructions:
        parts.append(role_spec.instructions.strip())
    if task:
        parts.append(task.strip())
    if schema:
        schema_str = json.dumps(schema, ensure_ascii=False)
        parts.append(
            "Output format requirement: at the end of your response, provide a valid JSON block "
            f"(```json ... ```) matching this JSON Schema:\n{schema_str}"
        )
    if parent_tid and not role_spec:
        parts.append(f"When done or stuck, summarize your findings concisely.")
    return "\n\n".join(parts)


def create_git_worktree(base_cwd: str, name: str) -> str:
    """Create an isolated git worktree under ~/.herdr/worktrees/<repo>/<branch>."""
    repo_root_proc = subprocess.run(
        ["git", "-C", base_cwd, "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
    )
    if repo_root_proc.returncode != 0:
        raise DeckError(f"Cannot create worktree: {base_cwd} is not a git repository")
    repo_root = Path(repo_root_proc.stdout.strip())
    repo_name = repo_root.name
    safe_branch = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or f"deck-{uuid.uuid4().hex[:6]}"
    branch = f"deck/{safe_branch}-{uuid.uuid4().hex[:4]}"
    wt_dir = Path.home() / ".herdr" / "worktrees" / repo_name / branch.replace("/", "-")
    wt_dir.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "add", "-b", branch, str(wt_dir)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise DeckError(f"git worktree add failed: {proc.stderr.strip()}")
    return str(wt_dir)


class DeckClient:
    """High-level control API for spawning, steering, waiting, and collecting agent results."""

    def __init__(self, backend: Optional[HcBackend] = None) -> None:
        self.backend: HcBackend = backend or SubprocessHcBackend()

    def spawn(
        self,
        *,
        task: str = "",
        name: Optional[str] = None,
        role: Optional[str] = None,
        harness: Optional[str] = None,
        model: Optional[str] = None,
        cwd: Optional[str] = None,
        workspace: str = "inherit",
        schema: Optional[Dict[str, Any]] = None,
        workflow_id: Optional[str] = None,
        workflow_phase: Optional[str] = None,
        extra_args: Optional[List[str]] = None,
    ) -> SpawnedAgent:
        work_cwd = cwd or os.getcwd()
        role_spec = load_role(role, work_cwd) if role else None
        effective_harness = harness or (role_spec.harness if role_spec else None) or "claude"
        effective_model = model or (role_spec.model if role_spec else None)
        effective_schema = schema if schema is not None else (role_spec.output_schema if role_spec else None)

        wt_path: Optional[str] = None
        if workspace == "worktree" or (role_spec and role_spec.mode == "worktree" and workspace == "inherit"):
            wt_path = create_git_worktree(work_cwd, name or role or "worker")
            work_cwd = wt_path

        turn_id = _new_turn_id()
        parent_tid = os.environ.get("HC_TERMINAL_ID") or None
        prompt = build_agent_prompt(
            task,
            role_spec=role_spec,
            schema=effective_schema,
            turn_id=turn_id,
            parent_tid=parent_tid,
        )

        adapter = get_harness(effective_harness)
        launch_task = prompt if adapter.prompt_delivery == "positional" else None
        cmd = adapter.build_launch_cmd(task=launch_task, model=effective_model, extra_args=extra_args)

        labels: Dict[str, str] = {"deck_phase": "thinking"}
        if workflow_id:
            labels["deck_wf"] = workflow_id
        if role:
            labels["deck_role"] = role

        env_vars: Dict[str, str] = {}
        if role_spec and role_spec.allow_subagents:
            env_vars["HERDR_DECK_ALLOW_NATIVE_SUBAGENTS"] = "1"

        tid = self.backend.run_bg(
            cmd,
            name=name,
            cwd=work_cwd,
            labels=labels,
            env=env_vars or None,
            no_notify=bool(workflow_id),
        )

        # Initialize state file immediately so UI & hooks share role/workflow/contract metadata
        def _init_state(d: Dict[str, Any]) -> None:
            d["parent"] = parent_tid or d.get("parent")
            d["harness"] = adapter.name
            d["model"] = effective_model
            d["role"] = role
            d["workflow_id"] = workflow_id
            d["workflow_phase"] = workflow_phase
            d["cwd"] = work_cwd
            d["phase"] = "thinking"
            d["task"] = short_text(task, 160) if task else d.get("task")
            derived = clean_prompt_title(task, 48) if task else None
            d["title"] = derived or short_text(name or (role_spec.title if role_spec else ""), 48) or d.get("title")
            d["action"] = "Starting..."
            if effective_schema is not None:
                d["contract"] = {
                    "turn_id": turn_id,
                    "schema": effective_schema,
                    "required": True,
                    "created_at": now_ms(),
                }
                d["result"] = None

        st = update_state(tid, _init_state)
        self.backend.label(
            tid,
            {
                "state_rev": str(st["rev"]),
                "deck_phase": "thinking",
                "action": "Starting...",
                **({"deck_wf": workflow_id} if workflow_id else {}),
                **({"deck_role": role} if role else {}),
            },
        )

        if adapter.prompt_delivery == "wait_send" and prompt:
            self.backend.wait([tid], timeout=60)
            self.backend.send(tid, prompt)

        return SpawnedAgent(
            tid=tid,
            name=name,
            harness=adapter.name,
            role=role,
            cwd=work_cwd,
            turn_id=turn_id,
            schema=effective_schema,
            worktree_path=wt_path,
        )

    def send(
        self,
        tid: str,
        prompt: str,
        *,
        schema: Optional[Dict[str, Any]] = None,
        wait: bool = False,
        timeout: int = 300,
        max_retries: int = 2,
    ) -> Dict[str, Any] | AgentResult:
        turn_id = _new_turn_id()
        full_prompt = build_agent_prompt(prompt, schema=schema, turn_id=turn_id)
        if schema is not None:
            set_contract(tid, turn_id, schema, required=True)
        else:
            update_state(tid, lambda d: d.update({"phase": "thinking", "action": short_text(prompt, 52), "result": None}))

        res = self.backend.send(tid, full_prompt, wait=False)
        if not wait:
            return res
        return self.wait_and_resolve(tid, turn_id=turn_id, schema=schema, timeout=timeout, max_retries=max_retries)

    def wait_and_resolve(
        self,
        tid: str,
        *,
        turn_id: Optional[str] = None,
        schema: Optional[Dict[str, Any]] = None,
        timeout: int = 300,
        max_retries: int = 2,
    ) -> AgentResult:
        attempts = 0
        while True:
            self.backend.wait([tid], timeout=timeout)
            info = self.backend.get(tid)
            status = info.get("status")
            if status == "blocked":
                tail = self.backend.read(tid, lines=25)
                raise AgentBlockedError(tid, short_text(tail.splitlines()[-1] if tail.splitlines() else "", 160))

            st = load_state(tid)
            # Tier 1: Explicit result already recorded for this turn
            res = st.get("result")
            if isinstance(res, dict) and (turn_id is None or res.get("turn_id") == turn_id):
                data = res.get("data")
                errs = validate_schema(data, schema) if schema else []
                if not errs:
                    return AgentResult(
                        tid=tid,
                        data=data,
                        summary=str(st.get("summary") or ""),
                        artifacts=list(st.get("artifacts") or []),
                        plan=list(st.get("plan") or []),
                        state=st,
                    )

            # Tier 2: Auto-extract from summary or terminal output
            summary_text = str(st.get("summary") or "").strip()
            screen_text = ""
            if not summary_text:
                screen_text = self.backend.read(tid, lines=120).strip()

            candidate_text = summary_text or screen_text
            if schema is None:
                # Zero-ceremony mode: return summary/screen text directly
                return AgentResult(
                    tid=tid,
                    data=candidate_text,
                    summary=candidate_text,
                    artifacts=list(st.get("artifacts") or []),
                    plan=list(st.get("plan") or []),
                    state=st,
                )

            parsed, found = extract_json_from_text(candidate_text)
            if not found and summary_text:
                screen_text = self.backend.read(tid, lines=120).strip()
                parsed, found = extract_json_from_text(screen_text)

            errs: List[str] = []
            if found:
                errs = validate_schema(parsed, schema)
                if not errs:
                    record_result(tid, turn_id=turn_id, data=parsed, valid=True, summary=summary_text or None)
                    st = load_state(tid)
                    return AgentResult(
                        tid=tid,
                        data=parsed,
                        summary=str(st.get("summary") or ""),
                        artifacts=list(st.get("artifacts") or []),
                        plan=list(st.get("plan") or []),
                        state=st,
                    )

            # Tier 3: Corrective retry via hc send
            if attempts >= max_retries:
                if found:
                    raise SchemaValidationError(tid, errs, raw=parsed)
                raise NoResultError(tid, "Did not find valid JSON matching the required schema.")

            attempts += 1
            reason = (
                f"Validation errors: {'; '.join(errs)}"
                if found
                else "No valid JSON block was found in your final response."
            )
            retry_msg = (
                f"Your previous response did not match the required JSON Schema. {reason}\n"
                f"Please reply with ONLY a valid ```json ... ``` block matching:\n"
                f"{json.dumps(schema, ensure_ascii=False)}"
            )
            self.backend.send(tid, retry_msg)

    def children(self, parent_tid: Optional[str] = None) -> List[Dict[str, Any]]:
        parent = parent_tid or os.environ.get("HC_TERMINAL_ID")
        terms = self.backend.ls()
        states = {s["tid"]: s for s in list_states()}
        if not parent:
            return [self._merge_term_state(t, states.get(t.get("address", ""))) for t in terms]

        by_parent: Dict[str, List[Dict[str, Any]]] = {}
        for t in terms:
            p = t.get("parent")
            if p:
                by_parent.setdefault(p, []).append(t)

        collected: List[Dict[str, Any]] = []
        queue = list(by_parent.get(parent, []))
        seen = set()
        while queue:
            t = queue.pop(0)
            addr = t.get("address", "")
            if not addr or addr in seen:
                continue
            seen.add(addr)
            collected.append(self._merge_term_state(t, states.get(addr)))
            queue.extend(by_parent.get(addr, []))
        return collected

    def tree(self) -> List[Dict[str, Any]]:
        terms = self.backend.ls()
        states = {s["tid"]: s for s in list_states()}
        nodes: Dict[str, Dict[str, Any]] = {}
        for t in terms:
            addr = t.get("address", "")
            if addr:
                node = self._merge_term_state(t, states.get(addr))
                node["children"] = []
                nodes[addr] = node

        roots: List[Dict[str, Any]] = []
        for addr, node in nodes.items():
            p = node.get("parent")
            if p and p in nodes:
                nodes[p]["children"].append(node)
            else:
                roots.append(node)
        return roots

    def gc(self) -> List[str]:
        terms = self.backend.ls()
        live = {t.get("address", "") for t in terms if t.get("state") == "live" and t.get("address")}
        return gc_states(live)

    def _merge_term_state(self, term: Dict[str, Any], st: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        addr = term.get("address", "")
        merged = {
            "tid": addr,
            "name": term.get("name"),
            "parent": term.get("parent"),
            "status": term.get("status"),
            "state": term.get("state"),
            "cwd": (st or {}).get("cwd") or term.get("cwd"),
            "harness": (st or {}).get("harness"),
            "role": (st or {}).get("role"),
            "phase": (st or {}).get("phase") or term.get("status") or "idle",
            "title": (st or {}).get("title") or term.get("name") or addr,
            "action": (st or {}).get("action") or (term.get("labels") or {}).get("action"),
            "plan": (st or {}).get("plan") or [],
            "artifacts": (st or {}).get("artifacts") or [],
            "summary": (st or {}).get("summary"),
            "result": (st or {}).get("result"),
            "error": (st or {}).get("error"),
        }
        return merged
