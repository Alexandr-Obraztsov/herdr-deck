"""Python Workflow SDK for herdr-deck: async orchestration with live state persistence."""
from __future__ import annotations

import asyncio
import inspect
import os
import signal
import sys
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Sequence, TypeVar

from .control import AgentResult, DeckClient, DeckError, HcBackend, SpawnedAgent
from .paths import atomic_write_json, read_json_safe, workflow_index_path, workflow_path
from .state import now_ms, short_text

T = TypeVar("T")
R = TypeVar("R")

MAX_WORKFLOW_LOGS = 200
MAX_INDEX_ENTRIES = 50


@dataclass
class AgentSpec:
    prompt: Optional[str] = None
    role: Optional[str] = None
    harness: Optional[str] = None
    model: Optional[str] = None
    name: Optional[str] = None
    schema: Optional[Dict[str, Any]] = None
    workspace: str = "inherit"  # inherit | worktree
    cwd: Optional[str] = None
    timeout: int = 300
    max_retries: int = 2
    keep_alive: bool = False


def agent(
    prompt: Optional[str] = None,
    *,
    role: Optional[str] = None,
    harness: Optional[str] = None,
    model: Optional[str] = None,
    name: Optional[str] = None,
    schema: Optional[Dict[str, Any]] = None,
    workspace: str = "inherit",
    cwd: Optional[str] = None,
    timeout: int = 300,
    max_retries: int = 2,
    keep_alive: bool = False,
) -> AgentSpec:
    """Declarative specification for an agent run inside a Workflow."""
    return AgentSpec(
        prompt=prompt,
        role=role,
        harness=harness,
        model=model,
        name=name,
        schema=schema,
        workspace=workspace,
        cwd=cwd,
        timeout=timeout,
        max_retries=max_retries,
        keep_alive=keep_alive,
    )


class AgentSession:
    """Multi-turn persistent agent session within a Workflow."""

    def __init__(self, wf: "Workflow", spawned: SpawnedAgent, spec: AgentSpec) -> None:
        self._wf = wf
        self._spawned = spawned
        self._spec = spec
        self._closed = False

    @property
    def tid(self) -> str:
        return self._spawned.tid

    async def ask(
        self,
        prompt: str,
        *,
        schema: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None,
        max_retries: Optional[int] = None,
    ) -> Any:
        if self._closed:
            raise DeckError(f"AgentSession {self.tid} is already closed")
        eff_schema = schema if schema is not None else self._spec.schema
        eff_timeout = timeout if timeout is not None else self._spec.timeout
        eff_retries = max_retries if max_retries is not None else self._spec.max_retries

        res = await asyncio.to_thread(
            self._wf.client.send,
            self.tid,
            prompt,
            schema=eff_schema,
            wait=True,
            timeout=eff_timeout,
            max_retries=eff_retries,
        )
        if isinstance(res, AgentResult):
            self._wf._record_agent_finished(self.tid, res)
            return res.data
        return res

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if not self._spec.keep_alive:
            await asyncio.to_thread(self._wf.client.backend.kill, self.tid, rm=True)


class Workflow:
    """Orchestration context managing phases, agents, logs, artifacts, and live UI state."""

    def __init__(
        self,
        name: str = "workflow",
        *,
        wf_id: Optional[str] = None,
        cwd: Optional[str] = None,
        client: Optional[DeckClient] = None,
        backend: Optional[HcBackend] = None,
        args: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.id = wf_id or f"wf-{uuid.uuid4().hex[:8]}"
        self.name = name
        self.cwd = cwd or os.getcwd()
        self.client = client or DeckClient(backend=backend)
        self.args: Dict[str, Any] = dict(args or {})
        self.status = "running"
        self.started_at = now_ms()
        self.finished_at: Optional[int] = None
        self.current_phase: Optional[str] = None
        self.phases: List[Dict[str, Any]] = []
        self.logs: List[Dict[str, Any]] = []
        self.artifacts: List[Dict[str, Any]] = []
        self.output: Any = None
        self.error: Optional[str] = None
        self._spawned_tids: List[str] = []
        self._persist()

    def _persist(self) -> None:
        doc = {
            "version": 1,
            "id": self.id,
            "name": self.name,
            "cwd": self.cwd,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "current_phase": self.current_phase,
            "phases": self.phases,
            "logs": self.logs[-MAX_WORKFLOW_LOGS:],
            "artifacts": self.artifacts,
            "output": self.output,
            "error": self.error,
            "updated_at": now_ms(),
        }
        atomic_write_json(workflow_path(self.id), doc)
        self._update_index(doc)

    def _update_index(self, doc: Dict[str, Any]) -> None:
        idx_path = workflow_index_path()
        entries = read_json_safe(idx_path, default=[])
        if not isinstance(entries, list):
            entries = []
        summary = {
            "id": doc["id"],
            "name": doc["name"],
            "status": doc["status"],
            "started_at": doc["started_at"],
            "finished_at": doc["finished_at"],
            "current_phase": doc["current_phase"],
            "phase_count": len(doc["phases"]),
            "updated_at": doc["updated_at"],
        }
        entries = [e for e in entries if isinstance(e, dict) and e.get("id") != doc["id"]]
        entries.insert(0, summary)
        if len(entries) > MAX_INDEX_ENTRIES:
            entries = entries[:MAX_INDEX_ENTRIES]
        atomic_write_json(idx_path, entries)

    def phase(self, name: str) -> None:
        now = now_ms()
        for p in self.phases:
            if p.get("status") == "running":
                p["status"] = "done"
                p["finished_at"] = now
        self.current_phase = name
        self.phases.append(
            {
                "name": name,
                "status": "running",
                "started_at": now,
                "finished_at": None,
                "agents": [],
            }
        )
        self.log(f"Phase: {name}")

    def log(self, message: Any) -> None:
        self.logs.append({"at": now_ms(), "text": str(message)})
        if len(self.logs) > MAX_WORKFLOW_LOGS:
            self.logs = self.logs[-MAX_WORKFLOW_LOGS:]
        self._persist()

    def artifact(self, path: str, *, kind: str = "file", label: Optional[str] = None) -> None:
        entry = {
            "kind": kind,
            "path": str(path),
            "label": label or os.path.basename(str(path).rstrip("/")) or str(path),
            "at": now_ms(),
        }
        self.artifacts = [a for a in self.artifacts if a.get("path") != entry["path"]]
        self.artifacts.append(entry)
        self._persist()

    def _attach_agent(self, spawned: SpawnedAgent) -> None:
        if not self.phases:
            self.phase("Default")
        phase_obj = self.phases[-1]
        phase_obj["agents"].append(
            {
                "tid": spawned.tid,
                "name": spawned.name,
                "role": spawned.role,
                "harness": spawned.harness,
                "status": "working",
                "summary": None,
            }
        )
        self._spawned_tids.append(spawned.tid)
        self._persist()

    def _record_agent_finished(self, tid: str, res: AgentResult, status: str = "done") -> None:
        for p in self.phases:
            for a in p.get("agents", []):
                if a.get("tid") == tid:
                    a["status"] = status
                    a["summary"] = short_text(res.summary, 240) if res.summary else None
        for art in res.artifacts:
            if art.get("path"):
                self.artifact(art["path"], kind=art.get("kind", "file"), label=art.get("label"))
        self._persist()

    async def run(self, spec: AgentSpec, *, raw_result: bool = False) -> Any:
        """Spawn a single-use agent, wait for its result, and clean up unless keep_alive=True."""
        spawned = await asyncio.to_thread(
            self.client.spawn,
            task=spec.prompt or "",
            name=spec.name,
            role=spec.role,
            harness=spec.harness,
            model=spec.model,
            cwd=spec.cwd or self.cwd,
            workspace=spec.workspace,
            schema=spec.schema,
            workflow_id=self.id,
            workflow_phase=self.current_phase,
        )
        self._attach_agent(spawned)
        try:
            res = await asyncio.to_thread(
                self.client.wait_and_resolve,
                spawned.tid,
                turn_id=spawned.turn_id,
                schema=spec.schema,
                timeout=spec.timeout,
                max_retries=spec.max_retries,
            )
            self._record_agent_finished(spawned.tid, res, status="done")
            return res if raw_result else res.data
        except Exception as exc:
            for p in self.phases:
                for a in p.get("agents", []):
                    if a.get("tid") == spawned.tid:
                        a["status"] = "error"
                        a["summary"] = short_text(str(exc), 200)
            self._persist()
            raise
        finally:
            if not spec.keep_alive:
                await asyncio.to_thread(self.client.backend.kill, spawned.tid, rm=True)

    async def session(
        self,
        prompt: Optional[str] = None,
        *,
        role: Optional[str] = None,
        harness: Optional[str] = None,
        model: Optional[str] = None,
        name: Optional[str] = None,
        schema: Optional[Dict[str, Any]] = None,
        workspace: str = "inherit",
        cwd: Optional[str] = None,
        timeout: int = 300,
        max_retries: int = 2,
        keep_alive: bool = False,
    ) -> AgentSession:
        """Start a persistent multi-turn agent session (without sending a turn unless prompt is given)."""
        spec = AgentSpec(
            prompt=prompt,
            role=role,
            harness=harness,
            model=model,
            name=name,
            schema=schema,
            workspace=workspace,
            cwd=cwd or self.cwd,
            timeout=timeout,
            max_retries=max_retries,
            keep_alive=keep_alive,
        )
        spawned = await asyncio.to_thread(
            self.client.spawn,
            task=prompt or "",
            name=name,
            role=role,
            harness=harness,
            model=model,
            cwd=spec.cwd,
            workspace=workspace,
            schema=schema if prompt else None,
            workflow_id=self.id,
            workflow_phase=self.current_phase,
        )
        self._attach_agent(spawned)
        if prompt:
            res = await asyncio.to_thread(
                self.client.wait_and_resolve,
                spawned.tid,
                turn_id=spawned.turn_id,
                schema=schema,
                timeout=timeout,
                max_retries=max_retries,
            )
            self._record_agent_finished(spawned.tid, res)
        return AgentSession(self, spawned, spec)

    async def parallel(
        self,
        items: Iterable[T],
        fn: Callable[[T], Awaitable[R] | AgentSpec],
        *,
        max_concurrency: int = 4,
    ) -> List[R]:
        """Run fn(item) concurrently with bounded concurrency, preserving item order."""
        item_list = list(items)
        sem = asyncio.Semaphore(max(1, max_concurrency))

        async def _one(item: T) -> R:
            async with sem:
                val = fn(item)
                if isinstance(val, AgentSpec):
                    return await self.run(val)  # type: ignore[return-value]
                return await val

        tasks = [asyncio.create_task(_one(item)) for item in item_list]
        try:
            return await asyncio.gather(*tasks)
        except Exception:
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    async def pipeline(
        self,
        items: Iterable[T],
        fn: Callable[[T], Awaitable[R] | AgentSpec],
    ) -> List[R]:
        """Run fn(item) sequentially in order."""
        results: List[R] = []
        for item in items:
            val = fn(item)
            if isinstance(val, AgentSpec):
                results.append(await self.run(val))  # type: ignore[arg-type]
            else:
                results.append(await val)
        return results

    def complete(self, output: Any = None) -> None:
        now = now_ms()
        for p in self.phases:
            if p.get("status") == "running":
                p["status"] = "done"
                p["finished_at"] = now
        self.status = "done"
        self.finished_at = now
        self.output = output
        self._persist()

    def fail(self, error: str) -> None:
        now = now_ms()
        for p in self.phases:
            if p.get("status") == "running":
                p["status"] = "failed"
                p["finished_at"] = now
        self.status = "failed"
        self.finished_at = now
        self.error = error
        self._persist()

    def cancel(self) -> None:
        now = now_ms()
        for p in self.phases:
            if p.get("status") == "running":
                p["status"] = "cancelled"
                p["finished_at"] = now
        self.status = "cancelled"
        self.finished_at = now
        self._persist()
        self.cleanup()

    def cleanup(self) -> None:
        for tid in self._spawned_tids:
            try:
                self.client.backend.kill(tid, rm=True)
            except Exception:
                pass


def list_workflows() -> List[Dict[str, Any]]:
    data = read_json_safe(workflow_index_path(), default=[])
    return data if isinstance(data, list) else []


def get_workflow(wf_id: str) -> Optional[Dict[str, Any]]:
    data = read_json_safe(workflow_path(wf_id))
    return data if isinstance(data, dict) else None


async def run_workflow_coro(wf: Workflow, fn: Callable[[Workflow], Awaitable[Any]]) -> Any:
    try:
        out = await fn(wf)
        wf.complete(out)
        return out
    except asyncio.CancelledError:
        wf.cancel()
        raise
    except Exception as exc:
        wf.fail(f"{type(exc).__name__}: {exc}")
        raise


def run_workflow_script(
    script_path: str,
    *,
    args: Optional[Dict[str, Any]] = None,
    name: Optional[str] = None,
    cwd: Optional[str] = None,
    backend: Optional[HcBackend] = None,
) -> Dict[str, Any]:
    """Load and execute a Python workflow script defining `async def main(wf)`."""
    path = Path(script_path).expanduser().resolve()
    if not path.is_file():
        raise DeckError(f"Workflow script not found: {path}")

    wf_name = name or path.stem
    wf = Workflow(name=wf_name, cwd=cwd or os.getcwd(), backend=backend, args=args)

    namespace: Dict[str, Any] = {
        "__file__": str(path),
        "__name__": "__herdr_workflow__",
        "Workflow": Workflow,
        "agent": agent,
        "wf": wf,
        "args": wf.args,
    }

    code = path.read_text(encoding="utf-8")
    try:
        exec(compile(code, str(path), "exec"), namespace, namespace)
        entry = namespace.get("main")
        if not callable(entry):
            raise DeckError(f"Workflow script {path} must define `main(wf)`")

        async def _runner() -> Any:
            loop = asyncio.get_running_loop()

            def _on_sig(_signum: int, _frame: Any) -> None:
                wf.cancel()
                raise KeyboardInterrupt()

            try:
                signal.signal(signal.SIGTERM, _on_sig)
            except ValueError:
                pass

            res = entry(wf)
            if inspect.isawaitable(res):
                return await res
            return res

        out = asyncio.run(run_workflow_coro(wf, lambda _w: _runner()))
        return {
            "id": wf.id,
            "name": wf.name,
            "status": wf.status,
            "output": out,
        }
    except BaseException as exc:
        if wf.status == "running":
            wf.fail(f"{type(exc).__name__}: {exc}")
            wf.cleanup()
        raise
