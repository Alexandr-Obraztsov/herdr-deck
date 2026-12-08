#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="${HOME}"

LIB_DIR="${HOME_DIR}/.local/lib/herdr-deck"
BIN_DIR="${HOME_DIR}/.local/bin"
HOOKS_DIR="${HOME_DIR}/.config/herdr-core/hooks"
DECK_STATE_DIR="${HOME_DIR}/.config/herdr-core/deck"
DECK_CFG_DIR="${HOME_DIR}/.config/herdr-deck"
MOD_DIR="${HOME_DIR}/.config/herdr-app/mods/herdr-deck"
SKILL_DIR="${HOME_DIR}/.agents/skills/herdr-orchestration"

echo "==> Installing herdr-deck from ${REPO_DIR}"

mkdir -p "${LIB_DIR}" "${BIN_DIR}" "${HOOKS_DIR}" "${DECK_STATE_DIR}/state" "${DECK_STATE_DIR}/workflows" \
         "${DECK_CFG_DIR}/roles" "${DECK_CFG_DIR}/teams" "${DECK_CFG_DIR}/workflows" "${DECK_CFG_DIR}/harnesses" \
         "${MOD_DIR}" "${SKILL_DIR}"

# 1. Python package + CLI + Hook
rm -rf "${LIB_DIR}/herdr_deck"
cp -R "${REPO_DIR}/herdr_deck" "${LIB_DIR}/herdr_deck"

cp "${REPO_DIR}/bin/hc-deck" "${BIN_DIR}/hc-deck"
chmod +x "${BIN_DIR}/hc-deck"
ln -sf "${BIN_DIR}/hc-deck" "${BIN_DIR}/hc-state"

cp "${REPO_DIR}/hooks/herdr-deck-hook.py" "${HOOKS_DIR}/herdr-deck-hook.py"
chmod +x "${HOOKS_DIR}/herdr-deck-hook.py"

# 2. Native Herdr mod (clean sync for FSEvents hot reload)
rsync -a --delete "${REPO_DIR}/mod/" "${MOD_DIR}/"

# 3. Starter roles, teams, example workflow (do not overwrite user-edited files)
for f in "${REPO_DIR}/defaults/roles/"*.md; do
  base="$(basename "$f")"
  [ -e "${DECK_CFG_DIR}/roles/${base}" ] || cp "$f" "${DECK_CFG_DIR}/roles/${base}"
done
for f in "${REPO_DIR}/defaults/teams/"*.json; do
  base="$(basename "$f")"
  [ -e "${DECK_CFG_DIR}/teams/${base}" ] || cp "$f" "${DECK_CFG_DIR}/teams/${base}"
done
for f in "${REPO_DIR}/defaults/examples/"*.py; do
  base="$(basename "$f")"
  [ -e "${DECK_CFG_DIR}/workflows/${base}" ] || cp "$f" "${DECK_CFG_DIR}/workflows/${base}"
done

# 4. Skill
if [ -f "${SKILL_DIR}/SKILL.md" ]; then
  cp "${SKILL_DIR}/SKILL.md" "${SKILL_DIR}/SKILL.md.bak.$(date +%s)"
fi
cp "${REPO_DIR}/skill/SKILL.md" "${SKILL_DIR}/SKILL.md"

# 5. Merge Claude Code, Antigravity, estro.json, and keys.json safely
python3 - <<'PY'
import json, shutil, time
from pathlib import Path

home = Path.home()
hook_py = str(home / ".config" / "herdr-core" / "hooks" / "herdr-deck-hook.py")
ts = str(int(time.time()))

def backup_and_write(path: Path, data: dict) -> None:
    if path.exists():
        shutil.copy2(path, path.with_name(f"{path.name}.bak.{ts}"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

# A) ~/.claude/settings.json
claude_path = home / ".claude" / "settings.json"
if claude_path.exists():
    claude = json.loads(claude_path.read_text(encoding="utf-8"))
else:
    claude = {}

hooks = claude.setdefault("hooks", {})
claude_events = {
    "SessionStart": None,
    "UserPromptSubmit": None,
    "PreToolUse": "*",
    "PostToolUse": "*",
    "Notification": None,
    "Stop": None,
}
for ev, matcher in claude_events.items():
    existing = hooks.get(ev, [])
    if not isinstance(existing, list):
        existing = []
    # Remove old herdr-agent-hook.sh or previous herdr-deck-hook.py entries, keep everything else (e.g. codegraph)
    filtered = []
    for entry in existing:
        if not isinstance(entry, dict):
            continue
        inner = entry.get("hooks")
        if isinstance(inner, list) and any(
            isinstance(h, dict) and ("herdr-agent-hook.sh" in str(h.get("command", "")) or "herdr-deck-hook.py" in str(h.get("command", "")))
            for h in inner
        ):
            continue
        filtered.append(entry)
    new_entry = {
        "hooks": [{"type": "command", "command": f"{hook_py} --harness claude --event {ev}"}]
    }
    if matcher is not None:
        new_entry["matcher"] = matcher
    filtered.append(new_entry)
    hooks[ev] = filtered

backup_and_write(claude_path, claude)
print(f"Updated {claude_path}")

# B) ~/.gemini/config/hooks.json
agy_path = home / ".gemini" / "config" / "hooks.json"
if agy_path.exists():
    agy = json.loads(agy_path.read_text(encoding="utf-8"))
else:
    agy = {}

agy.pop("herdr-status", None)
agy["herdr-deck"] = {
    "SessionStart": [
        {"type": "command", "command": f"{hook_py} --harness antigravity --event SessionStart", "timeout": 5}
    ],
    "PreInvocation": [
        {"type": "command", "command": f"{hook_py} --harness antigravity --event PreInvocation", "timeout": 5}
    ],
    "PreToolUse": [
        {
            "matcher": "*",
            "hooks": [
                {"type": "command", "command": f"{hook_py} --harness antigravity --event PreToolUse", "timeout": 5}
            ],
        }
    ],
    "PostToolUse": [
        {
            "matcher": "*",
            "hooks": [
                {"type": "command", "command": f"{hook_py} --harness antigravity --event PostToolUse", "timeout": 5}
            ],
        }
    ],
    "Stop": [
        {"type": "command", "command": f"{hook_py} --harness antigravity --event Stop", "timeout": 5}
    ],
}
backup_and_write(agy_path, agy)
print(f"Updated {agy_path}")

# C) ~/.config/herdr-app/layouts/estro.json
estro_path = home / ".config" / "herdr-app" / "layouts" / "estro.json"
if estro_path.exists():
    estro = json.loads(estro_path.read_text(encoding="utf-8"))

    def find_node(node, target_id):
        if isinstance(node, dict):
            if node.get("id") == target_id:
                return node
            for ch in node.get("children", []):
                found = find_node(ch, target_id)
                if found is not None:
                    return found
        return None

    changed = False

    # 1) Left sidebar: clean better-sidebar
    sidebar_lists = find_node(estro, "sidebar-lists")
    if sidebar_lists and isinstance(sidebar_lists, dict):
        desired_sidebar = {"mod": "better-sidebar", "props": {"view": "lists"}}
        if sidebar_lists.get("content") != desired_sidebar:
            sidebar_lists["content"] = desired_sidebar
            changed = True

    # 2) Ensure work-body has no leftover deck-preview column (native right split panes are used instead)
    work_body = find_node(estro, "work-body")
    if work_body and isinstance(work_body.get("children"), list):
        wb_children = [c for c in work_body["children"] if not (isinstance(c, dict) and c.get("id") == "deck-preview")]
        if work_body["children"] != wb_children:
            work_body["children"] = wb_children
            changed = True

    # 3) Right panel: ZCode-style Deck (Session | Workflows)
    panel_body = find_node(estro, "panel-body")
    if panel_body and isinstance(panel_body.get("children"), list):
        desired_deck_block = {"id": "deck", "type": "block", "content": {"mod": "herdr-deck", "props": {"view": "deck"}}}
        new_children = []
        found_deck = False
        for c in panel_body["children"]:
            if isinstance(c, dict) and c.get("id") in ("deck", "workflows"):
                if not found_deck:
                    if c != desired_deck_block:
                        changed = True
                    new_children.append(desired_deck_block)
                    found_deck = True
                else:
                    changed = True
            else:
                new_children.append(c)
        if not found_deck:
            new_children.append(desired_deck_block)
            changed = True
        panel_body["children"] = new_children
        if panel_body.get("active") == "workflows":
            panel_body["active"] = "deck"
            changed = True

    tabs_node = find_node(estro, "tabs")
    if tabs_node and isinstance(tabs_node.get("content", {}).get("props", {}).get("buttons"), list):
        btns = tabs_node["content"]["props"]["buttons"]
        desired_btn = {
            "id": "deck",
            "label": "Deck",
            "icon": "mods/herdr-deck/icons/deck.svg",
            "group": "panels",
            "action": {
                "type": "panel",
                "container": "panel",
                "stack": "panel-body",
                "target": "deck",
            },
        }
        new_btns = []
        found_btn = False
        for b in btns:
            if isinstance(b, dict) and b.get("id") in ("deck", "workflows"):
                if not found_btn:
                    if b != desired_btn:
                        changed = True
                    new_btns.append(desired_btn)
                    found_btn = True
                else:
                    changed = True
            else:
                new_btns.append(b)
        if not found_btn:
            new_btns.append(desired_btn)
            changed = True
        tabs_node["content"]["props"]["buttons"] = new_btns

    if changed:
        backup_and_write(estro_path, estro)
        print(f"Updated {estro_path}")
    else:
        print(f"Already up to date: {estro_path}")

# D) ~/.config/herdr-app/keys.json
keys_path = home / ".config" / "herdr-app" / "keys.json"
if keys_path.exists():
    keys = json.loads(keys_path.read_text(encoding="utf-8"))
    g = keys.setdefault("global", {})
    if g.get("cmd-shift-k") in (None, "better-tabs.button:workflows"):
        if g.get("cmd-shift-k") != "better-tabs.button:deck":
            g["cmd-shift-k"] = "better-tabs.button:deck"
            backup_and_write(keys_path, keys)
            print(f"Updated {keys_path}")
PY

echo "==> Done! Run 'herdr-app check ~/.config/herdr-app/mods/herdr-deck' to verify."
