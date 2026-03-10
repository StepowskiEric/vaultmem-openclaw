#!/usr/bin/env python3
"""Configure OpenClaw memory settings for canonical-only retrieval."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _set_nested(root: dict[str, Any], keys: list[str], value: Any) -> None:
    cursor: dict[str, Any] = root
    for key in keys[:-1]:
        next_value = cursor.get(key)
        if not isinstance(next_value, dict):
            next_value = {}
            cursor[key] = next_value
        cursor = next_value
    cursor[keys[-1]] = value


def _get_nested(root: dict[str, Any], keys: list[str]) -> Any:
    cursor: Any = root
    for key in keys:
        if not isinstance(cursor, dict) or key not in cursor:
            return None
        cursor = cursor[key]
    return cursor


def _now_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _ensure_memory_symlink(
    *,
    link_path: Path,
    target_path: Path,
    apply: bool,
    force_replace: bool,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "path": str(link_path),
        "target": str(target_path),
        "changed": False,
        "warning": None,
    }

    if link_path.exists() or link_path.is_symlink():
        if link_path.is_symlink():
            current = Path(os.readlink(link_path))
            if current == target_path:
                report["status"] = "already_correct"
                return report
            report["status"] = "repoint_symlink"
            if apply:
                link_path.unlink()
                link_path.symlink_to(target_path)
                report["changed"] = True
            return report

        if not force_replace:
            report["status"] = "blocked_non_symlink"
            report["warning"] = "memory link path exists and is not a symlink; use --force-replace-memory-link"
            return report

        backup = link_path.with_name(f"{link_path.name}.backup.{_now_slug()}")
        report["status"] = "replace_non_symlink"
        report["backup_path"] = str(backup)
        if apply:
            link_path.rename(backup)
            link_path.symlink_to(target_path)
            report["changed"] = True
        return report

    report["status"] = "create_symlink"
    if apply:
        link_path.parent.mkdir(parents=True, exist_ok=True)
        link_path.symlink_to(target_path)
        report["changed"] = True
    return report


def _ensure_workspace_memory_dir(*, path: Path, apply: bool) -> dict[str, Any]:
    report: dict[str, Any] = {"path": str(path), "changed": False, "warning": None}

    if path.is_symlink():
        target = Path(os.readlink(path))
        rollback = path.with_name(f"{path.name}.rollback.{_now_slug()}")
        report["status"] = "replace_symlink_with_dir"
        report["previous_target"] = str(target)
        report["rollback_link"] = str(rollback)
        if apply:
            rollback.symlink_to(target)
            path.unlink()
            path.mkdir(parents=True, exist_ok=True)
            report["changed"] = True
        return report

    if path.exists() and path.is_dir():
        report["status"] = "already_dir"
        return report

    if path.exists() and not path.is_dir():
        report["status"] = "blocked_non_dir"
        report["warning"] = "workspace memory path exists and is not a directory"
        return report

    report["status"] = "create_dir"
    if apply:
        path.mkdir(parents=True, exist_ok=True)
        report["changed"] = True
    return report


def configure(
    *,
    vault_root: Path,
    openclaw_config: Path,
    memory_link: Path,
    workspace_memory: Path,
    canonical_subdirs: list[str],
    apply: bool,
    force_replace_memory_link: bool,
) -> tuple[int, dict[str, Any]]:
    if not openclaw_config.exists():
        return 2, {"error": f"OpenClaw config not found: {openclaw_config}"}
    if not vault_root.exists() or not vault_root.is_dir():
        return 2, {"error": f"Vault root does not exist or is not a directory: {vault_root}"}

    config = json.loads(openclaw_config.read_text(encoding="utf-8"))
    before = {
        "sources": _get_nested(config, ["agents", "defaults", "memorySearch", "sources"]),
        "extraPaths": _get_nested(config, ["agents", "defaults", "memorySearch", "extraPaths"]),
        "sessionMemory": _get_nested(
            config, ["agents", "defaults", "memorySearch", "experimental", "sessionMemory"]
        ),
    }

    expected_extra_paths = [str((vault_root / name).resolve()) for name in canonical_subdirs]
    _set_nested(config, ["agents", "defaults", "memorySearch", "enabled"], True)
    _set_nested(config, ["agents", "defaults", "memorySearch", "sources"], ["memory"])
    _set_nested(config, ["agents", "defaults", "memorySearch", "extraPaths"], expected_extra_paths)
    _set_nested(config, ["agents", "defaults", "memorySearch", "experimental", "sessionMemory"], False)

    after = {
        "sources": _get_nested(config, ["agents", "defaults", "memorySearch", "sources"]),
        "extraPaths": _get_nested(config, ["agents", "defaults", "memorySearch", "extraPaths"]),
        "sessionMemory": _get_nested(
            config, ["agents", "defaults", "memorySearch", "experimental", "sessionMemory"]
        ),
    }

    report: dict[str, Any] = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "apply": apply,
        "vault_root": str(vault_root.resolve()),
        "openclaw_config": str(openclaw_config),
        "before": before,
        "after": after,
        "config_changed": before != after,
    }

    if apply:
        backup = openclaw_config.with_name(f"{openclaw_config.name}.backup.{_now_slug()}")
        backup.write_text(openclaw_config.read_text(encoding="utf-8"), encoding="utf-8")
        openclaw_config.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        report["config_backup"] = str(backup)

    mem_report = _ensure_memory_symlink(
        link_path=memory_link,
        target_path=vault_root.resolve(),
        apply=apply,
        force_replace=force_replace_memory_link,
    )
    ws_report = _ensure_workspace_memory_dir(path=workspace_memory, apply=apply)
    report["memory_link"] = mem_report
    report["workspace_memory"] = ws_report

    warnings: list[str] = []
    if mem_report.get("warning"):
        warnings.append(str(mem_report["warning"]))
    if ws_report.get("warning"):
        warnings.append(str(ws_report["warning"]))
    report["warnings"] = warnings
    return (1 if warnings else 0), report


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Apply canonical-only OpenClaw memory settings.")
    parser.add_argument("--vault-root", required=True, help="Canonical vault root path")
    parser.add_argument("--openclaw-config", default="~/.openclaw/openclaw.json")
    parser.add_argument("--memory-link", default="~/.openclaw/memory")
    parser.add_argument("--workspace-memory", default="~/.openclaw/workspace/memory")
    parser.add_argument(
        "--canonical-subdir",
        action="append",
        dest="canonical_subdirs",
        help="Canonical subdirectory (default: Knowledge_Base and Entities)",
    )
    parser.add_argument("--apply", action="store_true", help="Persist changes")
    parser.add_argument(
        "--force-replace-memory-link",
        action="store_true",
        help="Replace non-symlink memory path with symlink by moving old path to a timestamped backup",
    )
    parser.add_argument("--json-out", help="Optional output report path")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print report")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    canonical_subdirs = args.canonical_subdirs or ["Knowledge_Base", "Entities"]
    code, report = configure(
        vault_root=Path(args.vault_root).expanduser(),
        openclaw_config=Path(args.openclaw_config).expanduser(),
        memory_link=Path(args.memory_link).expanduser(),
        workspace_memory=Path(args.workspace_memory).expanduser(),
        canonical_subdirs=canonical_subdirs,
        apply=args.apply,
        force_replace_memory_link=args.force_replace_memory_link,
    )
    text = json.dumps(report, indent=2 if args.pretty else None)
    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(text)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
