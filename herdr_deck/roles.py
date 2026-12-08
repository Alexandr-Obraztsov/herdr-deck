"""Roles, teams, and saved workflow discovery (~/.config/herdr-deck/ + <cwd>/.herdr-deck/)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .harnesses import list_harnesses
from .paths import read_json_safe, user_config_dir


@dataclass
class RoleSpec:
    name: str
    title: str
    description: str = ""
    harness: Optional[str] = None
    model: Optional[str] = None
    mode: str = "workspace"  # read-only | workspace | worktree
    output_schema: Optional[Dict[str, Any]] = None
    allow_subagents: bool = False
    timeout_sec: int = 300
    instructions: str = ""
    source: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "harness": self.harness,
            "model": self.model,
            "mode": self.mode,
            "output_schema": self.output_schema,
            "allow_subagents": self.allow_subagents,
            "timeout_sec": self.timeout_sec,
            "source": self.source,
        }


def _parse_scalar(val: str) -> Any:
    s = val.strip()
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    if s in ("null", "None", "~"):
        return None
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    if s.startswith("{") or s.startswith("["):
        try:
            return json.loads(s)
        except ValueError:
            return s
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    return s


def parse_frontmatter(text: str) -> tuple[Dict[str, Any], str]:
    """Parse simple YAML-like frontmatter + markdown body without external dependencies."""
    if not text.startswith("---"):
        return {}, text.strip()
    lines = text.splitlines()
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return {}, text.strip()

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :]).strip()
    meta: Dict[str, Any] = {}
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if not m:
            i += 1
            continue
        key, rest = m.group(1), m.group(2).strip()
        if rest == "" or rest == "|" or rest == ">":
            # Collect indented block
            block_lines: List[str] = []
            j = i + 1
            while j < len(fm_lines) and (fm_lines[j].startswith("  ") or fm_lines[j].startswith("\t") or not fm_lines[j].strip()):
                block_lines.append(fm_lines[j][2:] if fm_lines[j].startswith("  ") else fm_lines[j].lstrip("\t"))
                j += 1
            joined = "\n".join(block_lines).strip()
            if joined.startswith("{") or joined.startswith("["):
                try:
                    meta[key] = json.loads(joined)
                except ValueError:
                    meta[key] = joined
            else:
                meta[key] = joined
            i = j
            continue
        meta[key] = _parse_scalar(rest)
        i += 1
    return meta, body


def _search_roots(cwd: Optional[str]) -> List[Path]:
    roots = [user_config_dir()]
    if cwd:
        proj = Path(cwd).expanduser().resolve() / ".herdr-deck"
        if proj.is_dir():
            roots.append(proj)
    return roots


def load_role(name: str, cwd: Optional[str] = None) -> Optional[RoleSpec]:
    for root in reversed(_search_roots(cwd)):
        candidate = root / "roles" / f"{name}.md"
        if candidate.is_file():
            return _role_from_file(candidate)
    return None


def _role_from_file(path: Path) -> RoleSpec:
    text = path.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)
    name = str(meta.get("name") or path.stem)
    title = str(meta.get("title") or name.replace("-", " ").title())
    schema = meta.get("output_schema")
    if isinstance(schema, str):
        try:
            schema = json.loads(schema)
        except ValueError:
            schema = None
    return RoleSpec(
        name=name,
        title=title,
        description=str(meta.get("description") or ""),
        harness=str(meta["harness"]) if meta.get("harness") else None,
        model=str(meta["model"]) if meta.get("model") else None,
        mode=str(meta.get("mode") or "workspace"),
        output_schema=schema if isinstance(schema, dict) else None,
        allow_subagents=bool(meta.get("allow_subagents", False)),
        timeout_sec=int(meta.get("timeout_sec") or 300),
        instructions=body,
        source=str(path),
    )


def list_roles(cwd: Optional[str] = None) -> List[RoleSpec]:
    by_name: Dict[str, RoleSpec] = {}
    for root in _search_roots(cwd):
        rdir = root / "roles"
        if not rdir.is_dir():
            continue
        for md in sorted(rdir.glob("*.md")):
            try:
                spec = _role_from_file(md)
                by_name[spec.name] = spec
            except Exception:
                continue
    return list(by_name.values())


def list_teams(cwd: Optional[str] = None) -> List[Dict[str, Any]]:
    by_name: Dict[str, Dict[str, Any]] = {}
    for root in _search_roots(cwd):
        tdir = root / "teams"
        if not tdir.is_dir():
            continue
        for jf in sorted(tdir.glob("*.json")):
            data = read_json_safe(jf)
            if isinstance(data, dict):
                name = str(data.get("name") or jf.stem)
                entry = dict(data)
                entry["name"] = name
                entry["source"] = str(jf)
                by_name[name] = entry
    return list(by_name.values())


def list_saved_workflows(cwd: Optional[str] = None) -> List[Dict[str, Any]]:
    by_name: Dict[str, Dict[str, Any]] = {}
    for root in _search_roots(cwd):
        wdir = root / "workflows"
        if not wdir.is_dir():
            continue
        for py in sorted(wdir.glob("*.py")):
            if py.name.startswith("_"):
                continue
            name = py.stem
            desc = ""
            try:
                head = py.read_text(encoding="utf-8")[:400].splitlines()
                for line in head:
                    s = line.strip()
                    if s.startswith('"""') or s.startswith("'''"):
                        desc = s.strip("\"' ")
                        break
                    if s.startswith("#") and not s.startswith("#!"):
                        desc = s.lstrip("# ")
                        break
            except OSError:
                pass
            by_name[name] = {
                "name": name,
                "path": str(py),
                "description": desc,
            }
    return list(by_name.values())


def catalog(cwd: Optional[str] = None) -> Dict[str, Any]:
    return {
        "harnesses": [h.to_metadata() for h in list_harnesses()],
        "roles": [r.to_dict() for r in list_roles(cwd)],
        "teams": list_teams(cwd),
        "workflows": list_saved_workflows(cwd),
    }
