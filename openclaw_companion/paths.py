#!/usr/bin/env python3
"""Cross-platform path resolution for vaultmem commands."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OpenClawPaths:
    """Resolved OpenClaw-related paths."""

    state_dir: Path
    config_path: Path
    memory_link: Path
    workspace_memory: Path


def resolve_openclaw_state_dir(explicit_state_dir: Path | None = None) -> Path:
    if explicit_state_dir is not None:
        return explicit_state_dir.expanduser()
    env = os.environ.get("OPENCLAW_STATE_DIR")
    if env:
        return Path(env).expanduser()
    return Path("~/.openclaw").expanduser()


def resolve_openclaw_config_path(
    *,
    explicit_config_path: Path | None = None,
    state_dir: Path | None = None,
) -> Path:
    if explicit_config_path is not None:
        return explicit_config_path.expanduser()
    env = os.environ.get("OPENCLAW_CONFIG_PATH")
    if env:
        return Path(env).expanduser()
    resolved_state = state_dir if state_dir is not None else resolve_openclaw_state_dir()
    return (resolved_state / "openclaw.json").expanduser()


def resolve_openclaw_paths(
    *,
    explicit_state_dir: Path | None = None,
    explicit_config_path: Path | None = None,
    explicit_memory_link: Path | None = None,
    explicit_workspace_memory: Path | None = None,
) -> OpenClawPaths:
    state_dir = resolve_openclaw_state_dir(explicit_state_dir=explicit_state_dir)
    config_path = resolve_openclaw_config_path(
        explicit_config_path=explicit_config_path,
        state_dir=state_dir,
    )
    memory_link = (
        explicit_memory_link.expanduser()
        if explicit_memory_link is not None
        else (state_dir / "memory")
    )
    workspace_memory = (
        explicit_workspace_memory.expanduser()
        if explicit_workspace_memory is not None
        else (state_dir / "workspace" / "memory")
    )
    return OpenClawPaths(
        state_dir=state_dir,
        config_path=config_path,
        memory_link=memory_link,
        workspace_memory=workspace_memory,
    )

