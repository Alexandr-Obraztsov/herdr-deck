"""Path resolution and atomic JSON I/O helpers for herdr-deck."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def deck_runtime_dir() -> Path:
    """Return runtime directory for live state and workflows."""
    env = os.environ.get("HERDR_DECK_STATE_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".config" / "herdr-core" / "deck"


def state_dir() -> Path:
    return deck_runtime_dir() / "state"


def workflows_dir() -> Path:
    return deck_runtime_dir() / "workflows"


def workflow_index_path() -> Path:
    return workflows_dir() / "index.json"


def user_config_dir() -> Path:
    """Return user configuration directory for harnesses, roles, teams, workflows."""
    env = os.environ.get("HERDR_DECK_CONFIG_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".config" / "herdr-deck"


def safe_tid(tid: str) -> str:
    """Convert a terminal ID (possibly machine/t1) into a safe filename stem."""
    return str(tid).strip().replace("/", "_").replace("\\", "_")


def state_path(tid: str) -> Path:
    return state_dir() / f"{safe_tid(tid)}.json"


def workflow_path(wf_id: str) -> Path:
    return workflows_dir() / f"{safe_tid(wf_id)}.json"


def read_json_safe(path: Path, default: Any = None) -> Any:
    """Read JSON from path, returning default if missing or invalid."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def atomic_write_json(path: Path, data: Any) -> None:
    """Atomically write JSON to path via a temporary file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
