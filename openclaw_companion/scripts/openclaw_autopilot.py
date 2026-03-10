#!/usr/bin/env python3
"""Autopilot mode state + stage-gate contract helper for OpenClaw.

This script is intentionally simple and deterministic:
- persists mode in ~/.openclaw/workspace/.openclaw/autopilot_mode.json
- prints a strict execution contract for supervised/autonomous workflows
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

DEFAULT_STATE_PATH = Path.home() / ".openclaw" / "autopilot_mode.json"


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _load_state(path: Path) -> dict:
    if not path.exists():
        return {
            "version": 1,
            "mode": "supervised",
            "updated_at": _now_iso(),
            "updated_by": "system",
        }
    try:
        data = json.loads(path.read_text())
    except Exception:
        return {
            "version": 1,
            "mode": "supervised",
            "updated_at": _now_iso(),
            "updated_by": "system_recovered",
        }
    if data.get("mode") not in {"supervised", "autonomous"}:
        data["mode"] = "supervised"
    if "version" not in data:
        data["version"] = 1
    return data


def _save_state(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def _contract(mode: str) -> dict:
    if mode == "autonomous":
        return {
            "mode": "autonomous",
            "policy": [
                "Execute full task loop without waiting for approval unless blocked by permissions or destructive policy.",
                "Follow strict stage gate order: Plan -> Build -> Verify -> Report -> Memory.",
                "Stop immediately on failed verification and report blocker.",
                "Do not claim complete without test/screenshot/log artifact paths.",
            ],
            "stage_gates": {
                "plan": "Define scope, assumptions, and exact commands.",
                "build": "Implement only planned changes.",
                "verify": "Run tests/checks and capture outputs.",
                "report": "Summarize changes + evidence + open risks.",
                "memory": (
                    "Write distilled canonical update via vault_tool_router write tools only "
                    "(append_to_section/replace_section); no raw file Edit for canonical notes."
                ),
            },
            "required_report_fields": [
                "commands_run",
                "pass_fail_summary",
                "changed_files",
                "artifact_paths",
                "next_action_or_blocker",
            ],
        }

    return {
        "mode": "supervised",
        "policy": [
            "Prepare plan and wait for user approval before build stage.",
            "After each major stage, provide checkpoint summary.",
            "Do not continue after failed verification without user direction.",
            "No completion claim without artifact evidence.",
        ],
            "stage_gates": {
                "plan": "Propose implementation plan and request approval.",
                "build": "Implement approved steps only.",
                "verify": "Run required checks and capture outputs.",
                "report": "Summarize evidence and ask continue/stop decision.",
                "memory": (
                    "Write distilled canonical update via vault_tool_router write tools only "
                    "(append_to_section/replace_section); no raw file Edit for canonical notes."
                ),
            },
        "required_report_fields": [
            "plan",
            "checkpoint_status",
            "verification_output",
            "artifact_paths",
            "decision_needed",
        ],
    }


def cmd_get(args: argparse.Namespace) -> int:
    path = Path(args.state_path)
    state = _load_state(path)
    payload = {
        "ok": True,
        "state_path": str(path),
        "state": state,
        "contract": _contract(state["mode"]),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"mode={state['mode']}")
        print(f"updated_at={state.get('updated_at')}")
        print(f"updated_by={state.get('updated_by')}")
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    path = Path(args.state_path)
    state = _load_state(path)
    state["mode"] = args.mode
    state["updated_at"] = _now_iso()
    state["updated_by"] = args.updated_by or os.environ.get("USER", "unknown")
    _save_state(path, state)
    payload = {
        "ok": True,
        "state_path": str(path),
        "state": state,
        "contract": _contract(state["mode"]),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"mode set to {state['mode']}")
        print(f"state_path={path}")
    return 0


def cmd_contract(args: argparse.Namespace) -> int:
    mode = args.mode
    if mode is None:
        mode = _load_state(Path(args.state_path))["mode"]
    payload = {
        "ok": True,
        "mode": mode,
        "contract": _contract(mode),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"mode={mode}")
        print("stage-gates: Plan -> Build -> Verify -> Report -> Memory")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OpenClaw autopilot mode manager")
    parser.add_argument("--state-path", default=str(DEFAULT_STATE_PATH), help="Path to autopilot state JSON")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_get = sub.add_parser("get", help="Get current mode and contract")
    p_get.add_argument("--json", action="store_true")
    p_get.set_defaults(func=cmd_get)

    p_set = sub.add_parser("set", help="Set mode")
    p_set.add_argument("--mode", required=True, choices=["supervised", "autonomous"])
    p_set.add_argument("--updated-by", default="")
    p_set.add_argument("--json", action="store_true")
    p_set.set_defaults(func=cmd_set)

    p_contract = sub.add_parser("contract", help="Print current or explicit mode contract")
    p_contract.add_argument("--mode", choices=["supervised", "autonomous"])
    p_contract.add_argument("--json", action="store_true")
    p_contract.set_defaults(func=cmd_contract)

    return parser


def main(argv: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
