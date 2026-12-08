---
name: herdr-orchestration
description: Orchestrate multiple AI coding agents and harnesses (Claude Code, Antigravity, Codex, Pi, OpenCode) inside Herdr Desktop (`herdr-app`) and Herdr Core (`hc`) using `hc-deck` and the `herdr_deck` Python Workflow SDK. Use when spawning subagents or peer reviewers in background/sibling panes, running multi-agent workflows, enforcing typed JSON outputs, monitoring state, waiting for completion, or arranging workspaces/tabs.
---

# Herdr Orchestration (`hc` + `hc-deck` + `herdr-app`)

When running inside Herdr (`$HC_TERMINAL_ID` is set), **never** use harness-native hidden subagent tools (Claude `Agent`/`Task`/`TeamCreate`, Antigravity `invoke_subagent`/`define_subagent`/`run_workflow`/`swarm`) — they are blocked by hooks so all subagents stay visible, inspectable, and controllable in Herdr.

> For full command syntax matching the installed binary, run `hc --skill` or `herdr-app --skill`.

## Core Principles

1. **Zero-ceremony by default**: Plain `hc run --bg --name <role> <harness> "<task>"` automatically reports `title`, `phase`, `action`, `plan`, `artifacts`, and `summary` to `~/.config/herdr-core/deck/state/<tid>.json` via hooks.
2. **Do not steal user focus**: Spawn background workers via `hc run --bg` / `hc-deck spawn`, or pass `--focus false` to `herdr-app do ...`.
3. **Never poll in a `sleep` loop**: Use `hc wait <t>`, `hc wait --children all|any`, or `hc-deck wait`.
4. **Structured results first**: Read child state via `hc-deck state children` (or `hc-state children`) instead of parsing raw `hc read` output.
5. **Never restart or kill the user's app/core**: Closing a window does not kill `hc` terminals.

---

## 1. Quick Subagent Delegation (Zero-Ceremony)

```sh
# Start a background subagent (Claude, Antigravity, Codex --no-daemon, etc.)
hc run --bg --name review-auth --cwd /path/to/repo claude "Review src/auth for edge cases and report back."

# Wait for all child helpers to finish
hc wait --children all

# Read structured state, plan, artifacts, and summary
hc-deck state children
# or: hc-state children

# Clean up finished helpers
hc kill review-auth && hc rm review-auth
```

## 2. Role-Based & Typed Control (`hc-deck`)

Use `hc-deck` when you want role presets, isolated git worktrees, or schema-validated JSON outputs:

```sh
# List available harnesses, roles, teams, and workflows
hc-deck catalog --json

# Spawn using a role (and optional JSON Schema)
hc-deck spawn --role reviewer --name rev-api --schema '{"type":"object","required":["approved","issues"],"properties":{"approved":{"type":"boolean"},"issues":{"type":"array","items":{"type":"string"}}}}' --task "Audit src/api.py"

# Wait and automatically extract/validate the JSON result (auto-retries if invalid)
hc-deck wait rev-api --json

# Multi-turn follow-up
hc-deck send rev-api "Also check rate limiting" --wait --json
```

When a schema is requested, the worker simply includes a final ```` ```json ... ``` ```` block (or can explicitly call `hc-deck finish --json-data '...'`).

## 3. Writing & Running Python Workflows (`herdr_deck`)

For multi-step pipelines, fan-out/fan-in, or parallel worktree edits, write a short Python script and run it via `hc-deck workflow run <script.py>` (live progress appears in the **Workflows** tab of Herdr Deck):

```python
from herdr_deck import Workflow, agent

async def main(wf: Workflow):
    wf.phase("Discover")
    files = await wf.run(agent(
        role="explorer",
        harness="antigravity",
        model="fast",
        prompt="List auth files in src/ as a JSON array of paths.",
        schema={"type": "array", "items": {"type": "string"}},
    ))

    wf.phase("Review")
    reviews = await wf.parallel(
        files,
        lambda f: agent(
            role="reviewer",
            name=f"rev-{f.split('/')[-1]}",
            prompt=f"Audit {f} for security bugs.",
            schema={"type": "object", "required": ["approved", "issues"], "properties": {"approved": {"type": "boolean"}, "issues": {"type": "array", "items": {"type": "string"}}}},
        ),
        max_concurrency=3,
    )

    wf.phase("Fix")
    fixer = await wf.session(role="implementer", workspace="worktree")
    for r in [x for x in reviews if not x["approved"]]:
        res = await fixer.ask(f"Fix these issues: {r['issues']}")
        wf.log(res)
    await fixer.close()

    return {"checked": len(reviews)}
```

Run it:
```sh
hc-deck workflow run /tmp/review_wf.py --name "Auth Review" --args '{"target":"src/auth"}'
```

## 4. Attaching Explicit Deliverables (`hc-deck attach`)

When you produce an important deliverable (a report, design doc, screenshot, localhost preview, or PR link) that the user should open in 1 click from the right-hand **Deck** panel, attach it explicitly:

```sh
hc-deck attach ./docs/audit-report.md --title "Security Audit Report"
hc-deck attach http://localhost:3000 --title "Live Preview"
hc-deck attach https://github.com/org/repo/pull/42 --title "PR #42"
```

## 5. Worker Protocol (When You Are a Subagent)

- If you receive `<hc from="t1 ...">...</hc>`, do your assigned work without spawning nested subagents unless explicitly instructed.
- When finished, provide a concise summary (and a ```` ```json ... ``` ```` block if a schema was requested). If you need to notify the parent explicitly, use `hc send <parent_tid> "<concise result>"`.

## 5. Code Review Loop (`herdr-gitview`)

- Inline line notes sent from `herdr-gitview` (`Changes` panel) arrive directly in your terminal input.
- Treat file/line notes as high-priority feedback, apply fixes, and summarize concisely.
