"""Unified CLI for herdr-deck (`hc-deck` and `hc-state` compatibility alias)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .control import DeckClient, DeckError
from .harnesses import list_harnesses
from .paths import atomic_write_json, read_json_safe, workflow_index_path, workflow_path
from .roles import catalog, list_roles, list_teams
from .schema import validate_schema
from .state import (
    append_artifact,
    list_states,
    load_state,
    now_ms,
    publish_labels,
    record_result,
    short_text,
    update_state,
)
from .workflow import get_workflow, list_workflows, run_workflow_script


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _want_json(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "json", False) or not sys.stdout.isatty())


def _parse_json_arg(raw: Optional[str]) -> Any:
    if not raw:
        return None
    p = Path(raw).expanduser()
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return json.loads(raw)


def _current_tid(explicit: Optional[str]) -> str:
    tid = explicit or os.environ.get("HC_TERMINAL_ID")
    if not tid:
        raise DeckError("Terminal ID is required (pass <tid> or run inside an hc terminal with $HC_TERMINAL_ID)")
    return tid


def cmd_spawn(args: argparse.Namespace, client: DeckClient) -> int:
    schema = _parse_json_arg(args.schema)
    spawned = client.spawn(
        task=args.task or "",
        name=args.name,
        role=args.role,
        harness=args.harness,
        model=args.model,
        cwd=args.cwd,
        workspace=args.workspace,
        schema=schema,
        workflow_id=args.workflow_id,
    )
    out = {
        "tid": spawned.tid,
        "name": spawned.name,
        "harness": spawned.harness,
        "role": spawned.role,
        "cwd": spawned.cwd,
        "turn_id": spawned.turn_id,
    }
    if _want_json(args):
        _print_json(out)
    else:
        print(f"{spawned.tid} ({spawned.harness}{f'/{spawned.role}' if spawned.role else ''})")
    return 0


def cmd_send(args: argparse.Namespace, client: DeckClient) -> int:
    schema = _parse_json_arg(args.schema)
    res = client.send(args.tid, args.prompt, schema=schema, wait=args.wait, timeout=args.timeout)
    if args.wait and hasattr(res, "to_dict"):
        payload = res.to_dict()  # type: ignore[union-attr]
        if _want_json(args):
            _print_json(payload)
        else:
            print(res.summary or json.dumps(res.data, ensure_ascii=False))  # type: ignore[union-attr]
    else:
        if _want_json(args):
            _print_json(res)
        else:
            print(f"Sent to {args.tid}")
    return 0


def cmd_wait(args: argparse.Namespace, client: DeckClient) -> int:
    tids = list(args.tids)
    if args.children:
        tids = [c["tid"] for c in client.children()]
    if not tids:
        _print_json({"waited": [], "results": []}) if _want_json(args) else print("No terminals to wait for.")
        return 0
    if len(tids) == 1 and not args.raw_wait:
        res = client.wait_and_resolve(tids[0], timeout=args.timeout)
        if _want_json(args):
            _print_json(res.to_dict())
        else:
            print(res.summary or json.dumps(res.data, ensure_ascii=False))
        return 0
    raw = client.backend.wait(tids, mode=args.mode, timeout=args.timeout)
    if _want_json(args):
        _print_json(raw)
    else:
        print(json.dumps(raw, ensure_ascii=False))
    return 0


def cmd_finish(args: argparse.Namespace, client: DeckClient) -> int:
    tid = _current_tid(args.tid)
    st = load_state(tid)
    contract = st.get("contract") if isinstance(st.get("contract"), dict) else None
    turn_id = args.turn or (contract.get("turn_id") if contract else None)

    data: Any = None
    if args.json_data:
        data = json.loads(args.json_data)
    elif args.file:
        data = json.loads(Path(args.file).expanduser().read_text(encoding="utf-8"))
    elif not sys.stdin.isatty():
        raw_stdin = sys.stdin.read().strip()
        if raw_stdin:
            try:
                data = json.loads(raw_stdin)
            except ValueError:
                data = raw_stdin

    if contract and isinstance(contract.get("schema"), dict):
        errors = validate_schema(data, contract["schema"])
        if errors:
            err_payload = {"valid": False, "errors": errors}
            sys.stderr.write(json.dumps(err_payload, ensure_ascii=False, indent=2) + "\n")
            return 2

    if args.artifact:
        def _add_arts(d: Dict[str, Any]) -> None:
            for p in args.artifact:
                append_artifact(d, path=p, kind="file", op="ref")
        update_state(tid, _add_arts)

    summary = args.summary or (data if isinstance(data, str) else None)
    updated = record_result(tid, turn_id=turn_id, data=data, valid=True, summary=summary, phase="done")
    publish_labels(tid, rev=updated["rev"], phase="done", action="Ready", wait=True)

    if args.notify:
        parent = updated.get("parent") or os.environ.get("HC_PARENT_ID")
        if parent:
            msg = summary or f"Finished {tid}"
            client.backend.send(parent, f"[deck:{tid}] {short_text(msg, 240)}")

    if _want_json(args):
        _print_json({"ok": True, "tid": tid, "turn_id": turn_id, "rev": updated["rev"]})
    else:
        print(f"Recorded result for {tid}")
    return 0


def cmd_state_get(args: argparse.Namespace, client: DeckClient) -> int:
    tid = _current_tid(args.tid)
    st = load_state(tid)
    if _want_json(args):
        _print_json(st)
    else:
        print(f"{st['tid']} [{st['phase']}] {st.get('title') or ''} — {st.get('action') or ''}")
        if st.get("summary"):
            print(f"Summary: {st['summary']}")
    return 0


def cmd_state_children(args: argparse.Namespace, client: DeckClient) -> int:
    rows = client.children(args.parent)
    if _want_json(args):
        _print_json(rows)
    else:
        if not rows:
            print("No child terminals.")
        for r in rows:
            print(f"{r['tid']} [{r['phase']}] {r.get('title') or ''} — {r.get('action') or ''}")
    return 0


def cmd_state_tree(args: argparse.Namespace, client: DeckClient) -> int:
    t = client.tree()
    if _want_json(args):
        _print_json(t)
    else:
        def _walk(nodes: List[Dict[str, Any]], indent: int = 0) -> None:
            for n in nodes:
                pad = "  " * indent
                print(f"{pad}{n['tid']} [{n['phase']}] {n.get('title') or ''} — {n.get('action') or ''}")
                _walk(n.get("children", []), indent + 1)
        _walk(t)
    return 0


def cmd_state_set(args: argparse.Namespace, client: DeckClient) -> int:
    tid = _current_tid(args.tid)
    def _mut(d: Dict[str, Any]) -> None:
        if args.title is not None:
            d["title"] = short_text(args.title, 64)
            d["title_pinned"] = True
        if args.phase is not None:
            d["phase"] = args.phase
        if args.action is not None:
            d["action"] = short_text(args.action, 64)
        if args.summary is not None:
            d["summary"] = short_text(args.summary, 1000)
        if args.role is not None:
            d["role"] = args.role

    st = update_state(tid, _mut)
    publish_labels(tid, rev=st["rev"], phase=st.get("phase"), action=st.get("action"), role=st.get("role"))
    if _want_json(args):
        _print_json(st)
    else:
        print(f"Updated {tid}")
    return 0


def cmd_state_plan(args: argparse.Namespace, client: DeckClient) -> int:
    tid = _current_tid(args.tid)
    steps = _parse_json_arg(args.steps)
    if not isinstance(steps, list):
        raise DeckError("Plan steps must be a JSON array")
    st = update_state(tid, lambda d: d.__setitem__("plan", steps))
    publish_labels(tid, rev=st["rev"], phase=st.get("phase"))
    if _want_json(args):
        _print_json(st)
    return 0


def _detect_artifact_kind(target: str, explicit: str) -> str:
    if explicit and explicit != "auto":
        return explicit
    low = target.lower()
    if low.startswith("http://") or low.startswith("https://"):
        if "/pull/" in low or "/merge_requests/" in low:
            return "pr"
        if "localhost" in low or "127.0.0.1" in low:
            return "preview"
        return "url"
    if low.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg")):
        return "image"
    if low.endswith((".md", ".mdx", ".txt", ".pdf", ".rst")):
        return "doc"
    return "file"


def cmd_attach(args: argparse.Namespace, _client: DeckClient) -> int:
    tid = _current_tid(args.tid)
    raw = str(args.target).strip()
    if not raw:
        raise DeckError("Artifact target path or URL is required")

    if raw.startswith("http://") or raw.startswith("https://"):
        resolved = raw
    else:
        resolved = str(Path(raw).expanduser().resolve())

    kind = _detect_artifact_kind(resolved, args.kind)
    label = args.title or (raw if resolved.startswith("http") else os.path.basename(resolved.rstrip("/")) or resolved)
    st = update_state(
        tid,
        lambda d: append_artifact(d, path=resolved, kind=kind, label=label, op="attach"),
    )
    publish_labels(tid, rev=st["rev"])
    if _want_json(args):
        _print_json({"ok": True, "tid": tid, "artifact": st["artifacts"][-1]})
    else:
        print(f"Attached [{kind}] {label} to {tid}")
    return 0


def cmd_state_artifact(args: argparse.Namespace, client: DeckClient) -> int:
    tid = _current_tid(args.tid)
    st = update_state(
        tid,
        lambda d: append_artifact(d, path=args.path, kind=args.kind, label=args.label, op="ref"),
    )
    publish_labels(tid, rev=st["rev"])
    if _want_json(args):
        _print_json(st)
    return 0


def cmd_workflow_run(args: argparse.Namespace, client: DeckClient) -> int:
    wf_args = _parse_json_arg(args.args) or {}
    res = run_workflow_script(
        args.script,
        args=wf_args,
        name=args.name,
        cwd=args.cwd,
        backend=client.backend,
    )
    if _want_json(args):
        _print_json(res)
    else:
        print(f"Workflow {res['id']} ({res['status']})")
    return 0


def cmd_workflow_ls(args: argparse.Namespace, _client: DeckClient) -> int:
    rows = list_workflows()
    if _want_json(args):
        _print_json(rows)
    else:
        for w in rows:
            print(f"{w['id']} [{w['status']}] {w['name']} ({w.get('current_phase') or '-'})")
    return 0


def cmd_workflow_status(args: argparse.Namespace, _client: DeckClient) -> int:
    doc = get_workflow(args.id)
    if not doc:
        raise DeckError(f"Workflow not found: {args.id}")
    if _want_json(args):
        _print_json(doc)
    else:
        print(f"{doc['id']} [{doc['status']}] {doc['name']}")
    return 0


def cmd_workflow_stop(args: argparse.Namespace, client: DeckClient) -> int:
    doc = get_workflow(args.id)
    if not doc:
        raise DeckError(f"Workflow not found: {args.id}")
    killed: List[str] = []
    for p in doc.get("phases", []):
        if p.get("status") == "running":
            p["status"] = "cancelled"
            p["finished_at"] = now_ms()
        for a in p.get("agents", []):
            tid = a.get("tid")
            if tid and a.get("status") == "working":
                client.backend.kill(tid, rm=True)
                a["status"] = "cancelled"
                killed.append(tid)
    doc["status"] = "cancelled"
    doc["finished_at"] = now_ms()
    doc["updated_at"] = now_ms()
    atomic_write_json(workflow_path(args.id), doc)
    idx = read_json_safe(workflow_index_path(), default=[])
    if isinstance(idx, list):
        for e in idx:
            if isinstance(e, dict) and e.get("id") == args.id:
                e["status"] = "cancelled"
                e["finished_at"] = doc["finished_at"]
        atomic_write_json(workflow_index_path(), idx)
    if _want_json(args):
        _print_json({"ok": True, "id": args.id, "killed": killed})
    else:
        print(f"Stopped workflow {args.id} (killed {len(killed)} agents)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hc-deck", description="Herdr Deck orchestration & state CLI")
    p.add_argument("--json", action="store_true", help="Force JSON output")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("spawn", help="Spawn a managed agent via hc")
    sp.add_argument("--name")
    sp.add_argument("--role")
    sp.add_argument("--harness")
    sp.add_argument("--model")
    sp.add_argument("--cwd")
    sp.add_argument("--workspace", default="inherit", choices=["inherit", "worktree"])
    sp.add_argument("--schema", help="JSON Schema string or file path")
    sp.add_argument("--workflow-id")
    sp.add_argument("--task", default="")

    sn = sub.add_parser("send", help="Send a prompt to an agent")
    sn.add_argument("tid")
    sn.add_argument("prompt")
    sn.add_argument("--schema")
    sn.add_argument("--wait", action="store_true")
    sn.add_argument("--timeout", type=int, default=300)

    wt = sub.add_parser("wait", help="Wait for agent(s) and resolve output")
    wt.add_argument("tids", nargs="*")
    wt.add_argument("--children", action="store_true")
    wt.add_argument("--mode", default="all", choices=["all", "any"])
    wt.add_argument("--timeout", type=int, default=300)
    wt.add_argument("--raw-wait", action="store_true")

    fn = sub.add_parser("finish", help="Record typed result / summary for current agent")
    fn.add_argument("--tid")
    fn.add_argument("--turn")
    fn.add_argument("--json-data", dest="json_data", help="JSON payload string")
    fn.add_argument("--file", help="Path to JSON payload file")
    fn.add_argument("--summary")
    fn.add_argument("--artifact", action="append", default=[])
    fn.add_argument("--notify", action="store_true")

    intr = sub.add_parser("interrupt", help="Interrupt an agent turn")
    intr.add_argument("tid")

    kl = sub.add_parser("kill", help="Kill and optionally remove an agent terminal")
    kl.add_argument("tid")
    kl.add_argument("--keep-record", action="store_true")

    st = sub.add_parser("state", help="Inspect or mutate agent state")
    st_sub = st.add_subparsers(dest="state_cmd", required=True)

    sg = st_sub.add_parser("get")
    sg.add_argument("tid", nargs="?")

    sc = st_sub.add_parser("children")
    sc.add_argument("parent", nargs="?")

    st_sub.add_parser("tree")

    ss = st_sub.add_parser("set")
    ss.add_argument("--tid")
    ss.add_argument("--title")
    ss.add_argument("--phase")
    ss.add_argument("--action")
    ss.add_argument("--summary")
    ss.add_argument("--role")

    spl = st_sub.add_parser("plan")
    spl.add_argument("steps", help="JSON array or file path")
    spl.add_argument("--tid")

    sa = st_sub.add_parser("artifact")
    sa.add_argument("path")
    sa.add_argument("--kind", default="file", choices=["file", "doc", "image", "pr", "preview", "url", "diff", "report"])
    sa.add_argument("--label")
    sa.add_argument("--tid")

    at = sub.add_parser("attach", help="Attach a deliverable artifact (file, doc, image, PR, URL) to session")
    at.add_argument("target", help="File path or URL")
    at.add_argument("--title", help="Display title for the artifact")
    at.add_argument("--kind", default="auto", choices=["auto", "file", "doc", "image", "pr", "preview", "url", "diff"])
    at.add_argument("--tid")

    wf = sub.add_parser("workflow", help="Run and inspect workflows")
    wf_sub = wf.add_subparsers(dest="wf_cmd", required=True)
    wfr = wf_sub.add_parser("run")
    wfr.add_argument("script")
    wfr.add_argument("--args")
    wfr.add_argument("--name")
    wfr.add_argument("--cwd")
    wf_sub.add_parser("ls")
    wfs = wf_sub.add_parser("status")
    wfs.add_argument("id")
    wfk = wf_sub.add_parser("stop")
    wfk.add_argument("id")

    rl = sub.add_parser("roles", help="List roles")
    rl_sub = rl.add_subparsers(dest="roles_cmd", required=True)
    rls = rl_sub.add_parser("ls")
    rls.add_argument("--cwd")

    tm = sub.add_parser("teams", help="List teams")
    tm_sub = tm.add_subparsers(dest="teams_cmd", required=True)
    tml = tm_sub.add_parser("ls")
    tml.add_argument("--cwd")

    hr = sub.add_parser("harnesses", help="List registered harnesses")
    hr_sub = hr.add_subparsers(dest="harnesses_cmd", required=True)
    hr_sub.add_parser("ls")

    cat = sub.add_parser("catalog", help="Full catalog of harnesses, roles, teams, workflows")
    cat.add_argument("--cwd")

    sub.add_parser("gc", help="Garbage-collect stale state files")

    return p


def main(argv: Optional[List[str]] = None) -> int:
    prog = os.path.basename(sys.argv[0]) if sys.argv else "hc-deck"
    args_list = list(sys.argv[1:] if argv is None else argv)

    # Compatibility shim when invoked as `hc-state <subcmd>`
    if prog == "hc-state" and args_list:
        first = args_list[0]
        if first in ("get", "children", "tree", "set", "plan", "artifact"):
            args_list = ["state", *args_list]
        elif first == "done":
            # Map `hc-state done "<summary>" ...` -> `hc-deck finish --summary "<summary>" ...`
            rest = args_list[1:]
            if rest and not rest[0].startswith("-"):
                args_list = ["finish", "--summary", rest[0], *rest[1:]]
            else:
                args_list = ["finish", *rest]

    force_json = False
    if "--json" in args_list:
        force_json = True
        args_list = [a for a in args_list if a != "--json"]

    parser = build_parser()
    args = parser.parse_args(args_list)
    if force_json:
        args.json = True
    client = DeckClient()

    try:
        if args.command == "spawn":
            return cmd_spawn(args, client)
        if args.command == "send":
            return cmd_send(args, client)
        if args.command == "wait":
            return cmd_wait(args, client)
        if args.command == "finish":
            return cmd_finish(args, client)
        if args.command == "attach":
            return cmd_attach(args, client)
        if args.command == "interrupt":
            client.backend.interrupt(args.tid)
            return 0
        if args.command == "kill":
            client.backend.kill(args.tid, rm=not args.keep_record)
            return 0
        if args.command == "state":
            if args.state_cmd == "get":
                return cmd_state_get(args, client)
            if args.state_cmd == "children":
                return cmd_state_children(args, client)
            if args.state_cmd == "tree":
                return cmd_state_tree(args, client)
            if args.state_cmd == "set":
                return cmd_state_set(args, client)
            if args.state_cmd == "plan":
                return cmd_state_plan(args, client)
            if args.state_cmd == "artifact":
                return cmd_state_artifact(args, client)
        if args.command == "workflow":
            if args.wf_cmd == "run":
                return cmd_workflow_run(args, client)
            if args.wf_cmd == "ls":
                return cmd_workflow_ls(args, client)
            if args.wf_cmd == "status":
                return cmd_workflow_status(args, client)
            if args.wf_cmd == "stop":
                return cmd_workflow_stop(args, client)
        if args.command == "roles":
            _print_json([r.to_dict() for r in list_roles(args.cwd)])
            return 0
        if args.command == "teams":
            _print_json(list_teams(args.cwd))
            return 0
        if args.command == "harnesses":
            _print_json([h.to_metadata() for h in list_harnesses()])
            return 0
        if args.command == "catalog":
            _print_json(catalog(args.cwd))
            return 0
        if args.command == "gc":
            removed = client.gc()
            _print_json({"removed": removed}) if _want_json(args) else print(f"Removed {len(removed)} stale state files")
            return 0
    except DeckError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    return 0
