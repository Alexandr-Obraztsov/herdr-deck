"""Codex and generic CLI harness adapters."""
from __future__ import annotations

from typing import List, Optional

from .base import HarnessAdapter


class CodexAdapter(HarnessAdapter):
    name = "codex"
    display_name = "Codex"
    binary = "codex"
    aliases = ("openai-codex",)
    supports_hooks = False
    prompt_delivery = "positional"
    blocked_tools = set()
    model_map = {}

    def build_launch_cmd(
        self,
        *,
        task: Optional[str] = None,
        model: Optional[str] = None,
        extra_args: Optional[List[str]] = None,
    ) -> List[str]:
        # Codex MUST run with --no-daemon inside hc so commands don't execute outside hc.
        cmd = [self.binary, "--no-daemon"]
        resolved = self.resolve_model(model)
        if resolved:
            cmd.extend(["--model", resolved])
        if extra_args:
            cmd.extend(extra_args)
        if task:
            cmd.append(task)
        return cmd


class GenericAdapter(HarnessAdapter):
    name = "generic"
    display_name = "Generic"
    binary = "sh"
    aliases = ()
    supports_hooks = False
    prompt_delivery = "wait_send"
    blocked_tools = set()
    model_map = {}

    def __init__(self, binary_override: Optional[str] = None) -> None:
        if binary_override:
            self.name = binary_override
            self.display_name = binary_override
            self.binary = binary_override
        if self.binary in ("sh", "bash", "zsh"):
            self.prompt_delivery = "positional"

    def build_launch_cmd(
        self,
        *,
        task: Optional[str] = None,
        model: Optional[str] = None,
        extra_args: Optional[List[str]] = None,
    ) -> List[str]:
        if self.binary in ("sh", "bash", "zsh"):
            cmd = [self.binary]
            if extra_args:
                cmd.extend(extra_args)
            if task:
                cmd.extend(["-c", task])
            return cmd
        return super().build_launch_cmd(task=task, model=model, extra_args=extra_args)
