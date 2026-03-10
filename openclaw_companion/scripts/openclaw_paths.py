#!/usr/bin/env python3
"""Shared path resolution helpers for portable OpenClaw scripts."""

from __future__ import annotations

import os
import shutil
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_OPENCLAW_BIN_FALLBACK = Path.home() / ".npm-global" / "bin" / "openclaw"


def _resolve(path: Path) -> str:
    return str(path.expanduser().resolve(strict=False))


def default_repo_root() -> str:
    override = os.environ.get("OPENCLAW_REPO_ROOT", "").strip()
    if override:
        return _resolve(Path(override))
    return _resolve(REPO_ROOT)


def default_vault_root() -> str:
    override = os.environ.get("OPENCLAW_VAULT_ROOT", "").strip()
    if override:
        return _resolve(Path(override))

    candidates = [
        Path.home() / ".openclaw" / "memory",
        Path.home() / "agent-memory-vault",
        Path.home() / "Documents" / "agent-memory-vault",
        Path.home() / "Documents" / "OpenClawVault",
        Path.home() / "OpenClawVault",
    ]
    for candidate in candidates:
        if candidate.exists() or candidate.is_symlink():
            return _resolve(candidate)

    return _resolve(candidates[0])


def default_openclaw_bin() -> str:
    override = os.environ.get("OPENCLAW_BIN", "").strip()
    if override:
        return override

    discovered = shutil.which("openclaw")
    if discovered:
        return discovered

    return _resolve(DEFAULT_OPENCLAW_BIN_FALLBACK)
