"""Pluggable harness registry with user plugin loading (~/.config/herdr-deck/harnesses/)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Dict, List, Optional

from ..paths import read_json_safe, user_config_dir
from .antigravity import AntigravityAdapter
from .base import HarnessAdapter
from .codex import CodexAdapter, GenericAdapter
from .claude import ClaudeAdapter

_BUILTIN_CLASSES = (ClaudeAdapter, AntigravityAdapter, CodexAdapter, GenericAdapter)


class _Registry:
    def __init__(self) -> None:
        self._adapters: Dict[str, HarnessAdapter] = {}
        self._aliases: Dict[str, str] = {}
        self._loaded_plugins = False
        for cls in _BUILTIN_CLASSES:
            self.register(cls())

    def register(self, adapter: HarnessAdapter) -> None:
        key = adapter.name.lower()
        self._adapters[key] = adapter
        for alias in getattr(adapter, "aliases", ()):
            self._aliases[str(alias).lower()] = key

    def ensure_plugins(self) -> None:
        if self._loaded_plugins:
            return
        self._loaded_plugins = True
        hdir = user_config_dir() / "harnesses"
        if not hdir.is_dir():
            return

        # 1. Declarative harnesses.json
        decl = read_json_safe(hdir / "harnesses.json")
        if isinstance(decl, dict):
            for name, cfg in decl.items():
                if not isinstance(cfg, dict):
                    continue
                adapter = GenericAdapter(binary_override=str(cfg.get("binary") or name))
                adapter.name = str(name)
                adapter.display_name = str(cfg.get("display_name") or name)
                adapter.prompt_delivery = str(cfg.get("prompt_delivery") or "positional")
                if isinstance(cfg.get("model_map"), dict):
                    adapter.model_map = {str(k): str(v) for k, v in cfg["model_map"].items()}
                self.register(adapter)

        # 2. Python plugin modules (*.py)
        for py_file in sorted(hdir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"herdr_deck_plugin_{py_file.stem}", py_file)
                if not spec or not spec.loader:
                    continue
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                if hasattr(mod, "register") and callable(mod.register):
                    mod.register(self)
                elif hasattr(mod, "ADAPTER") and isinstance(mod.ADAPTER, HarnessAdapter):
                    self.register(mod.ADAPTER)
            except Exception:
                continue

    def get(self, name: Optional[str]) -> HarnessAdapter:
        self.ensure_plugins()
        if not name:
            return self._adapters["claude"]
        key = name.strip().lower()
        key = self._aliases.get(key, key)
        if key in self._adapters:
            return self._adapters[key]
        return GenericAdapter(binary_override=name.strip())

    def list(self) -> List[HarnessAdapter]:
        self.ensure_plugins()
        return list(self._adapters.values())


_REGISTRY = _Registry()


def get_harness(name: Optional[str]) -> HarnessAdapter:
    return _REGISTRY.get(name)


def list_harnesses() -> List[HarnessAdapter]:
    return _REGISTRY.list()


def register_harness(adapter: HarnessAdapter) -> None:
    _REGISTRY.register(adapter)
