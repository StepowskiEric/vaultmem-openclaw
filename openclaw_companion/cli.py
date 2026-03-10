#!/usr/bin/env python3
"""CLI for OpenClaw-specific memory integration."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from vaultmem.health import run_health_check

from .configure_openclaw_memory import configure as configure_openclaw
from .openclaw import (
    find_openclaw_binary,
    load_json_with_preamble,
    run_openclaw_memory_json,
    verify_openclaw_contract,
)
from .paths import resolve_openclaw_paths


def _emit_report(report: dict[str, Any], *, pretty: bool, json_out: str | None) -> None:
    text = json.dumps(report, indent=2 if pretty else None)
    if json_out:
        out = Path(json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(text)


def _fatal(message: str, *, json_out: str | None = None) -> int:
    _emit_report({"error": message}, pretty=False, json_out=json_out)
    return 2


def _handle_configure_openclaw(args: argparse.Namespace) -> int:
    resolved = resolve_openclaw_paths(
        explicit_state_dir=Path(args.openclaw_state_dir).expanduser() if args.openclaw_state_dir else None,
        explicit_config_path=Path(args.openclaw_config).expanduser() if args.openclaw_config else None,
        explicit_memory_link=Path(args.memory_link).expanduser() if args.memory_link else None,
        explicit_workspace_memory=Path(args.workspace_memory).expanduser() if args.workspace_memory else None,
    )
    canonical_subdirs = args.canonical_subdirs or ["Knowledge_Base", "Entities"]
    code, report = configure_openclaw(
        vault_root=Path(args.vault_root).expanduser(),
        openclaw_config=resolved.config_path,
        memory_link=resolved.memory_link,
        workspace_memory=resolved.workspace_memory,
        canonical_subdirs=canonical_subdirs,
        apply=bool(args.apply),
        force_replace_memory_link=bool(args.force_replace_memory_link),
    )
    report["resolved_paths"] = {
        "state_dir": str(resolved.state_dir),
        "openclaw_config": str(resolved.config_path),
        "memory_link": str(resolved.memory_link),
        "workspace_memory": str(resolved.workspace_memory),
    }
    _emit_report(report, pretty=args.pretty, json_out=args.json_out)
    return code


def _handle_verify_openclaw(args: argparse.Namespace) -> int:
    vault_root = Path(args.vault_root).expanduser()
    if not vault_root.exists() or not vault_root.is_dir():
        return _fatal(f"vault root is not a directory: {vault_root}", json_out=args.json_out)

    resolved = resolve_openclaw_paths(
        explicit_state_dir=Path(args.openclaw_state_dir).expanduser() if args.openclaw_state_dir else None,
        explicit_config_path=Path(args.openclaw_config).expanduser() if args.openclaw_config else None,
    )
    canonical_subdirs = args.canonical_subdirs or ["Knowledge_Base", "Entities"]

    try:
        if args.status_json:
            status_path = Path(args.status_json).expanduser()
            if not status_path.exists():
                return _fatal(f"status JSON file does not exist: {status_path}", json_out=args.json_out)
            status_payload = load_json_with_preamble(status_path)
            status_source = str(status_path)
        else:
            openclaw_bin = find_openclaw_binary()
            if openclaw_bin is None:
                return _fatal("openclaw binary not found; provide --status-json or install openclaw", json_out=args.json_out)
            status_payload = run_openclaw_memory_json(
                openclaw_bin=openclaw_bin,
                agent=args.agent,
                command="status",
            )
            status_source = "openclaw memory status --json"

        if args.search_json:
            search_path = Path(args.search_json).expanduser()
            if not search_path.exists():
                return _fatal(f"search JSON file does not exist: {search_path}", json_out=args.json_out)
            search_payload = load_json_with_preamble(search_path)
            search_source = str(search_path)
        else:
            openclaw_bin = find_openclaw_binary()
            if openclaw_bin is None:
                search_payload = None
                search_source = None
            else:
                search_payload = run_openclaw_memory_json(
                    openclaw_bin=openclaw_bin,
                    agent=args.agent,
                    command="search",
                    query=args.query,
                )
                search_source = f'openclaw memory search --json "{args.query}"'
    except json.JSONDecodeError as exc:
        return _fatal(f"invalid JSON input: {exc}", json_out=args.json_out)
    except RuntimeError as exc:
        return _fatal(str(exc), json_out=args.json_out)

    code, report = verify_openclaw_contract(
        vault_root=vault_root,
        status_payload=status_payload,
        search_payload=search_payload,
        openclaw_config_path=resolved.config_path,
        session_check_mode=args.session_check_mode,
        canonical_subdirs=canonical_subdirs,
        suppress_missing_session_warning=bool(args.suppress_missing_session_warning),
    )
    report["status_json"] = status_source
    report["search_json"] = search_source
    report["agent"] = args.agent
    report["query"] = args.query
    _emit_report(report, pretty=args.pretty, json_out=args.json_out)
    return code


def _handle_health_check(args: argparse.Namespace) -> int:
    vault_root = Path(args.vault_root).expanduser()
    if not vault_root.exists() or not vault_root.is_dir():
        return _fatal(f"vault root is not a directory: {vault_root}", json_out=args.json_out)

    resolved = resolve_openclaw_paths(
        explicit_state_dir=Path(args.openclaw_state_dir).expanduser() if args.openclaw_state_dir else None,
        explicit_config_path=Path(args.openclaw_config).expanduser() if args.openclaw_config else None,
    )
    canonical_subdirs = args.canonical_subdirs or ["Knowledge_Base", "Entities"]
    openclaw_verify_report: dict[str, Any] | None = None
    suppress_missing_session_warning = True if not args.skip_openclaw else bool(args.suppress_missing_session_warning)

    if not args.skip_openclaw:
        try:
            if args.status_json:
                status_path = Path(args.status_json).expanduser()
                if not status_path.exists():
                    return _fatal(f"status JSON file does not exist: {status_path}", json_out=args.json_out)
                status_payload = load_json_with_preamble(status_path)
            else:
                openclaw_bin = find_openclaw_binary()
                if openclaw_bin is None:
                    return _fatal(
                        "openclaw binary not found; provide --status-json/--search-json or use --skip-openclaw",
                        json_out=args.json_out,
                    )
                status_payload = run_openclaw_memory_json(
                    openclaw_bin=openclaw_bin,
                    agent=args.agent,
                    command="status",
                )

            if args.search_json:
                search_path = Path(args.search_json).expanduser()
                if not search_path.exists():
                    return _fatal(f"search JSON file does not exist: {search_path}", json_out=args.json_out)
                search_payload = load_json_with_preamble(search_path)
            else:
                openclaw_bin = find_openclaw_binary()
                if openclaw_bin is None:
                    search_payload = None
                else:
                    search_payload = run_openclaw_memory_json(
                        openclaw_bin=openclaw_bin,
                        agent=args.agent,
                        command="search",
                        query=args.query,
                    )
        except json.JSONDecodeError as exc:
            return _fatal(f"invalid JSON input: {exc}", json_out=args.json_out)
        except RuntimeError as exc:
            return _fatal(str(exc), json_out=args.json_out)

        _code, openclaw_verify_report = verify_openclaw_contract(
            vault_root=vault_root,
            status_payload=status_payload,
            search_payload=search_payload,
            openclaw_config_path=resolved.config_path,
            session_check_mode=args.session_check_mode,
            canonical_subdirs=canonical_subdirs,
            suppress_missing_session_warning=suppress_missing_session_warning,
        )

    code, report = run_health_check(
        vault_root=vault_root,
        openclaw_verify_report=openclaw_verify_report,
        map_max_age_seconds=float(args.map_max_age_seconds),
        canonical_subdirs=canonical_subdirs,
        check_services=not bool(args.skip_services),
        check_agent_wrappers=not bool(args.skip_agent_wrappers),
        vaultd_socket_path=Path(args.vaultd_socket_path).expanduser(),
    )
    _emit_report(report, pretty=args.pretty, json_out=args.json_out)
    return code


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="openclaw_companion",
        description="OpenClaw-specific companion CLI for vaultmem integrations.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    configure = sub.add_parser("configure-openclaw", help="Apply canonical-only OpenClaw memory configuration.")
    configure.add_argument("--vault-root", required=True)
    configure.add_argument("--openclaw-state-dir")
    configure.add_argument("--openclaw-config")
    configure.add_argument("--memory-link")
    configure.add_argument("--workspace-memory")
    configure.add_argument("--canonical-subdir", action="append", dest="canonical_subdirs")
    configure.add_argument("--force-replace-memory-link", action="store_true")
    configure.add_argument("--apply", action="store_true")
    configure.add_argument("--pretty", action="store_true")
    configure.add_argument("--json-out")

    verify = sub.add_parser("verify-openclaw", help="Verify OpenClaw canonical memory contract.")
    verify.add_argument("--vault-root", required=True)
    verify.add_argument("--openclaw-state-dir")
    verify.add_argument("--openclaw-config")
    verify.add_argument("--agent", default="main")
    verify.add_argument("--query", default="Hans_Memory")
    verify.add_argument("--status-json")
    verify.add_argument("--search-json")
    verify.add_argument("--session-check-mode", choices=["fallback_warn", "strict_status", "disabled"], default="fallback_warn")
    verify.add_argument("--canonical-subdir", action="append", dest="canonical_subdirs")
    verify.add_argument("--suppress-missing-session-warning", action="store_true")
    verify.add_argument("--pretty", action="store_true")
    verify.add_argument("--json-out")

    health = sub.add_parser("health-check", help="Run OpenClaw + vault memory health checks.")
    health.add_argument("--vault-root", required=True)
    health.add_argument("--openclaw-state-dir")
    health.add_argument("--openclaw-config")
    health.add_argument("--agent", default="main")
    health.add_argument("--query", default="Lessons")
    health.add_argument("--status-json")
    health.add_argument("--search-json")
    health.add_argument("--session-check-mode", choices=["fallback_warn", "strict_status", "disabled"], default="fallback_warn")
    health.add_argument("--canonical-subdir", action="append", dest="canonical_subdirs")
    health.add_argument("--suppress-missing-session-warning", action="store_true")
    health.add_argument("--map-max-age-seconds", type=float, default=600.0)
    health.add_argument("--vaultd-socket-path", default="~/.local/state/vaultd/vaultd.sock")
    health.add_argument("--skip-openclaw", action="store_true")
    health.add_argument("--skip-services", action="store_true")
    health.add_argument("--skip-agent-wrappers", action="store_true")
    health.add_argument("--pretty", action="store_true")
    health.add_argument("--json-out")

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    if args.command == "configure-openclaw":
        return _handle_configure_openclaw(args)
    if args.command == "verify-openclaw":
        return _handle_verify_openclaw(args)
    if args.command == "health-check":
        return _handle_health_check(args)
    return _fatal(f"unknown command: {args.command}")
