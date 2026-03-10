#!/usr/bin/env python3
"""Failure budget guard for OpenClaw autopilot mode.

Policy:
- Read usage metrics from openclaw_usage_report.py (JSON mode).
- If failures exceed threshold while in autonomous mode:
  - switch to supervised mode via openclaw_autopilot.py
  - optionally notify Telegram
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any

from openclaw_paths import default_openclaw_bin, default_repo_root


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


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Auto-pause autonomous mode on failure budget breaches.")
    p.add_argument("--window-minutes", type=int, default=180, help="Usage report lookback window.")
    p.add_argument("--agent", default="main", help="Agent id (or 'all').")
    p.add_argument("--failure-threshold", type=int, default=3, help="Max allowed runtime failures in window.")
    p.add_argument(
        "--error-lines-threshold",
        type=int,
        default=20,
        help="Max allowed error-level log lines in window.",
    )
    p.add_argument("--log-limit", type=int, default=5000, help="Log lines for usage report.")
    p.add_argument("--repo-root", default=default_repo_root(), help="Repo root containing scripts.")
    p.add_argument("--notify-telegram", action="store_true", help="Send Telegram alert if guard trips.")
    p.add_argument("--telegram-target", default="7697501492", help="Telegram chat/user ID for alerts.")
    p.add_argument("--openclaw-bin", default=default_openclaw_bin(), help="OpenClaw binary path.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    usage_cmd = [
        "python3",
        f"{args.repo_root}/scripts/openclaw_usage_report.py",
        "--window-minutes",
        str(args.window_minutes),
        "--agent",
        args.agent,
        "--log-limit",
        str(args.log_limit),
        "--json",
    ]
    autopilot_get_cmd = ["python3", f"{args.repo_root}/scripts/openclaw_autopilot.py", "get", "--json"]
    autopilot_set_cmd = [
        "python3",
        f"{args.repo_root}/scripts/openclaw_autopilot.py",
        "set",
        "--mode",
        "supervised",
        "--updated-by",
        "failure-guard",
        "--json",
    ]

    try:
        usage = _run_json(usage_cmd)
        auto = _run_json(autopilot_get_cmd)
    except Exception as exc:
        payload = {"ok": False, "error": "E_GUARD_EXEC", "message": str(exc)}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(payload["message"])
        return 2

    runtime = usage.get("runtime", {})
    failures = int(runtime.get("failures") or 0)
    error_lines = int(runtime.get("error_level_lines") or 0)
    mode = auto.get("state", {}).get("mode", "unknown")

    over_budget = failures >= args.failure_threshold or error_lines >= args.error_lines_threshold
    should_pause = over_budget and mode == "autonomous"

    action = {
        "ok": True,
        "mode_before": mode,
        "over_budget": over_budget,
        "should_pause": should_pause,
        "failure_threshold": args.failure_threshold,
        "error_lines_threshold": args.error_lines_threshold,
        "runtime_failures": failures,
        "runtime_error_lines": error_lines,
        "action_taken": "none",
        "notified": False,
    }

    if should_pause:
        try:
            switched = _run_json(autopilot_set_cmd)
            action["action_taken"] = "set_supervised"
            action["mode_after"] = switched.get("state", {}).get("mode")
        except Exception as exc:
            action["ok"] = False
            action["error"] = "E_GUARD_SET_MODE"
            action["message"] = str(exc)
            if args.json:
                print(json.dumps(action, indent=2))
            else:
                print(str(action))
            return 2

        if args.notify_telegram:
            msg = (
                "Autopilot guard tripped.\n"
                f"- failures={failures} (threshold={args.failure_threshold})\n"
                f"- error_lines={error_lines} (threshold={args.error_lines_threshold})\n"
                "- action: switched mode to supervised"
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

    if args.json:
        print(json.dumps(action, indent=2))
    else:
        print(
            f"mode_before={action['mode_before']} over_budget={action['over_budget']} "
            f"action={action['action_taken']} notified={action['notified']}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
