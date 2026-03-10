#!/usr/bin/env python3
"""Audit whether recent failures have a recent debug packet artifact."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from openclaw_paths import default_openclaw_bin, default_repo_root


def _parse_iso(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    value = str(raw).strip()
    if not value:
        return None
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _run_json(cmd: list[str]) -> dict[str, Any]:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout[:500]}\n"
            f"stderr:\n{proc.stderr[:500]}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON from command {' '.join(cmd)}: {exc}") from exc


def _run_text(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def _find_latest_packet(packet_dir: Path) -> dict[str, Any]:
    latest = packet_dir / "latest.json"
    if latest.exists() and latest.is_file():
        try:
            payload = json.loads(latest.read_text(encoding="utf-8"))
            generated = _parse_iso(str(payload.get("generated_at", "")))
            return {
                "found": True,
                "path": str(latest),
                "generated_at": generated.isoformat() if generated else None,
                "request_agent": str(payload.get("request", {}).get("agent", "")).strip() or None,
            }
        except Exception:
            pass

    candidates = sorted(packet_dir.glob("run-*/packet.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        return {"found": False, "path": None, "generated_at": None, "request_agent": None}

    first = candidates[0]
    generated_at = None
    request_agent = None
    try:
        payload = json.loads(first.read_text(encoding="utf-8"))
        parsed = _parse_iso(str(payload.get("generated_at", "")))
        generated_at = parsed.isoformat() if parsed else None
        request_agent = str(payload.get("request", {}).get("agent", "")).strip() or None
    except Exception:
        pass

    return {
        "found": True,
        "path": str(first),
        "generated_at": generated_at,
        "request_agent": request_agent,
    }


def _load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _save_state(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit debug packet freshness against recent failures.")
    parser.add_argument("--window-minutes", type=int, default=60, help="Lookback window for usage failures.")
    parser.add_argument("--agent", default="main", help="Agent for usage report.")
    parser.add_argument("--failure-threshold", type=int, default=1)
    parser.add_argument("--error-lines-threshold", type=int, default=10)
    parser.add_argument("--max-packet-age-minutes", type=int, default=180)
    parser.add_argument("--repo-root", default=default_repo_root())
    parser.add_argument("--packet-dir", help="Default: <repo-root>/evals/reports/debug_packets_v1")
    parser.add_argument(
        "--require-autonomous",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="If true, no-op unless autopilot mode is autonomous.",
    )
    parser.add_argument("--state-path", default=str(Path.home() / ".openclaw" / "autopilot_mode.json"))
    parser.add_argument("--expected-packet-agent", default="openclaw")
    parser.add_argument("--notify-telegram", action="store_true")
    parser.add_argument("--telegram-target", default="7697501492")
    parser.add_argument("--openclaw-bin", default=default_openclaw_bin())
    parser.add_argument("--cooldown-minutes", type=int, default=180)
    parser.add_argument("--audit-state-path", help="Optional state JSON path for alert cooldown tracking.")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    repo_root = Path(args.repo_root)
    packet_dir = Path(args.packet_dir) if args.packet_dir else (repo_root / "evals" / "reports" / "debug_packets_v1")
    state_path = Path(args.audit_state_path) if args.audit_state_path else (packet_dir / "audit-state.json")

    mode = "unknown"
    if args.require_autonomous:
        mode_cmd = [
            "python3",
            str(repo_root / "scripts" / "openclaw_autopilot.py"),
            "--state-path",
            str(Path(args.state_path)),
            "get",
            "--json",
        ]
        try:
            mode_payload = _run_json(mode_cmd)
            mode = str(mode_payload.get("state", {}).get("mode", "unknown"))
        except Exception as exc:
            payload = {"ok": False, "error": "E_AUDIT_AUTOPILOT", "message": str(exc)}
            print(json.dumps(payload, indent=2) if args.json else payload["message"])
            return 2

        if mode != "autonomous":
            payload = {
                "ok": True,
                "action": "no_op",
                "reason": "mode_not_autonomous",
                "mode": mode,
                "require_autonomous": True,
            }
            print(json.dumps(payload, indent=2) if args.json else str(payload))
            return 0

    usage_cmd = [
        "python3",
        str(repo_root / "scripts" / "openclaw_usage_report.py"),
        "--window-minutes",
        str(args.window_minutes),
        "--agent",
        args.agent,
        "--json",
    ]

    try:
        usage = _run_json(usage_cmd)
    except Exception as exc:
        payload = {"ok": False, "error": "E_AUDIT_USAGE", "message": str(exc)}
        print(json.dumps(payload, indent=2) if args.json else payload["message"])
        return 2

    runtime = usage.get("runtime", {}) if isinstance(usage.get("runtime"), dict) else {}
    failures = int(runtime.get("failures") or 0)
    error_lines = int(runtime.get("error_level_lines") or 0)

    latest = _find_latest_packet(packet_dir)
    packet_ts = _parse_iso(str(latest.get("generated_at") or ""))
    packet_age_minutes = None
    if packet_ts is not None:
        packet_age_minutes = int((now - packet_ts).total_seconds() // 60)

    expected_agent = (args.expected_packet_agent or "").strip().lower()
    packet_agent = str(latest.get("request_agent") or "").strip().lower()
    packet_agent_matches = True
    if expected_agent:
        packet_agent_matches = packet_agent == expected_agent

    packet_recent = (
        latest.get("found") is True
        and packet_ts is not None
        and packet_age_minutes is not None
        and packet_age_minutes <= int(args.max_packet_age_minutes)
        and packet_agent_matches
    )

    over_budget = failures >= int(args.failure_threshold) or error_lines >= int(args.error_lines_threshold)
    missing_required_packet = over_budget and not packet_recent

    action: dict[str, Any] = {
        "ok": True,
        "action": "audited",
        "mode": mode,
        "over_budget": over_budget,
        "missing_required_packet": missing_required_packet,
        "runtime_failures": failures,
        "runtime_error_lines": error_lines,
        "failure_threshold": int(args.failure_threshold),
        "error_lines_threshold": int(args.error_lines_threshold),
        "latest_packet": latest,
        "packet_age_minutes": packet_age_minutes,
        "max_packet_age_minutes": int(args.max_packet_age_minutes),
        "expected_packet_agent": expected_agent or None,
        "packet_agent_matches": packet_agent_matches,
        "notified": False,
        "notify_exit_code": None,
        "cooldown_blocked": False,
        "recommended_command": (
            f"cd {repo_root} && "
            "debug-packet-openclaw --platform both --agent openclaw "
            "--issue \"auto-captured from failure audit\" --retention-days 7 --json"
        ),
    }

    if missing_required_packet and args.notify_telegram:
        state = _load_state(state_path)
        last_notified = _parse_iso(str(state.get("last_notified_at") or ""))
        cooldown_ok = True
        if last_notified is not None:
            elapsed = int((now - last_notified).total_seconds() // 60)
            cooldown_ok = elapsed >= int(args.cooldown_minutes)
        if not cooldown_ok:
            action["cooldown_blocked"] = True
        else:
            generated = latest.get("generated_at") or "none"
            msg = (
                "Debug packet enforcement alert.\n"
                f"- failures={failures} (threshold={args.failure_threshold})\n"
                f"- error_lines={error_lines} (threshold={args.error_lines_threshold})\n"
                f"- latest_packet_generated_at={generated}\n"
                f"- latest_packet_agent={latest.get('request_agent') or 'unknown'}\n"
                f"- required: run {action['recommended_command']}"
            )
            notify_cmd = [
                args.openclaw_bin,
                "message",
                "send",
                "--channel",
                "telegram",
                "--target",
                args.telegram_target,
                "--message",
                msg,
                "--json",
            ]
            sent = _run_text(notify_cmd)
            action["notified"] = sent.returncode == 0
            action["notify_exit_code"] = sent.returncode
            if sent.returncode == 0:
                _save_state(
                    state_path,
                    {
                        "version": 1,
                        "last_notified_at": now.isoformat(),
                        "last_event": {
                            "failures": failures,
                            "error_lines": error_lines,
                            "packet_generated_at": generated,
                        },
                    },
                )

    print(json.dumps(action, indent=2) if args.json else str(action))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
