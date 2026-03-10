#!/usr/bin/env python3
"""OpenClaw command helpers for vaultmem."""

from __future__ import annotations

import json
import shutil
import subprocess
from json import JSONDecodeError
from pathlib import Path
from typing import Any

from .verify_openclaw_memory import verify_payloads


def find_openclaw_binary() -> str | None:
    candidates = [
        shutil.which("openclaw"),
        str(Path("~/.npm-global/bin/openclaw").expanduser()),
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        path = Path(candidate)
        if path.exists() and path.is_file():
            return str(path)
    return None


def extract_first_json_value(raw: str) -> Any:
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(raw):
        if ch not in "{[":
            continue
        try:
            obj, _end = decoder.raw_decode(raw[idx:])
            return obj
        except JSONDecodeError:
            continue
    raise JSONDecodeError("No JSON object/array found in payload", raw, 0)


def load_json_with_preamble(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except JSONDecodeError:
        return extract_first_json_value(text)


def run_openclaw_memory_json(*, openclaw_bin: str, agent: str, command: str, query: str | None = None) -> Any:
    cmd = [openclaw_bin, "memory", command, "--agent", agent, "--json"]
    if query is not None:
        cmd.append(query)
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"openclaw memory {command} failed with code {proc.returncode}: "
            f"{(proc.stderr or proc.stdout).strip()}"
        )
    return extract_first_json_value(proc.stdout)


def verify_openclaw_contract(
    *,
    vault_root: Path,
    status_payload: Any,
    search_payload: Any | None,
    openclaw_config_path: Path,
    session_check_mode: str,
    canonical_subdirs: list[str],
    suppress_missing_session_warning: bool,
) -> tuple[int, dict[str, Any]]:
    report = verify_payloads(
        vault_root=vault_root,
        status_payload=status_payload,
        search_payload=search_payload,
        openclaw_config_path=openclaw_config_path,
        session_check_mode=session_check_mode,
        canonical_subdirs=canonical_subdirs,
        suppress_missing_session_warning=suppress_missing_session_warning,
    )
    code = 1 if report["summary"]["failed"] > 0 else 0
    return code, report
