#!/usr/bin/env python3
"""OpenClaw usage report for supervised/autonomous cycle tracking.

Collects:
- token usage snapshot from `openclaw sessions --json`
- run/task/failure timing signals from `openclaw logs --json`
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any

from openclaw_paths import default_openclaw_bin


PROMPT_END_RE = re.compile(r"embedded run prompt end: .*durationMs=(\d+)")
PROMPT_START_RE = re.compile(r"embedded run prompt start:")
TOOL_START_RE = re.compile(r"embedded run tool start:")
RUN_ERROR_RE = re.compile(r"(isError=true|aborted=true|exec failed)")


@dataclass
class ReportArgs:
    window_minutes: int
    agent: str | None
    log_limit: int
    openclaw_bin: str
    prompt_limit: int
    prompt_window_minutes: int
    as_json: bool


def _extract_first_json_blob(text: str) -> Any:
    """Extract first JSON object/array from noisy CLI output."""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch not in "{[":
            continue
        try:
            obj, _ = decoder.raw_decode(text[i:])
            return obj
        except json.JSONDecodeError:
            continue
    raise ValueError("No JSON payload found in command output")


def _run_openclaw_json(cmd: list[str]) -> Any:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    raw = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    # Some OpenClaw commands may return non-zero while still emitting useful JSON.
    # Prefer parsing payload first, then fail only if none is available.
    try:
        obj = _extract_first_json_blob(raw)
    except ValueError:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{raw[:800]}")

    if proc.returncode != 0 and isinstance(obj, dict):
        # Surface non-zero exit without discarding the payload.
        obj.setdefault("_exit_code", proc.returncode)
        obj.setdefault("_command", cmd)
    return obj


def _parse_log_json_lines(text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            entries.append(obj)
    return entries


def _to_epoch_ms(iso_ts: str) -> int | None:
    try:
        dt_obj = dt.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return int(dt_obj.timestamp() * 1000)


def _non_null_int(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) else 0


def build_report(args: ReportArgs) -> dict[str, Any]:
    now_ms = int(time.time() * 1000)
    window_ms = args.window_minutes * 60 * 1000
    window_start_ms = now_ms - window_ms

    sessions_cmd = [args.openclaw_bin, "sessions", "--all-agents", "--active", str(args.window_minutes), "--json"]
    if args.agent:
        sessions_cmd = [args.openclaw_bin, "sessions", "--agent", args.agent, "--active", str(args.window_minutes), "--json"]
    sessions = _run_openclaw_json(sessions_cmd)

    logs_cmd = [args.openclaw_bin, "logs", "--json", "--limit", str(args.log_limit)]
    logs_proc = subprocess.run(logs_cmd, capture_output=True, text=True, check=False)
    if logs_proc.returncode != 0:
        logs_raw = ((logs_proc.stdout or "") + "\n" + (logs_proc.stderr or "")).strip()
        raise RuntimeError(f"Command failed ({logs_proc.returncode}): {' '.join(logs_cmd)}\n{logs_raw[:800]}")
    log_entries = _parse_log_json_lines(logs_proc.stdout or "")

    session_items = sessions.get("sessions", []) if isinstance(sessions, dict) else []
    if args.agent:
        session_items = [s for s in session_items if s.get("agentId") == args.agent]

    input_tokens = sum(_non_null_int(s.get("inputTokens")) for s in session_items)
    output_tokens = sum(_non_null_int(s.get("outputTokens")) for s in session_items)
    total_tokens = sum(_non_null_int(s.get("totalTokens")) for s in session_items)
    fresh_total_sessions = sum(1 for s in session_items if s.get("totalTokensFresh") is True)

    primary_session_key = None
    primary_session_total_tokens = 0
    primary_session_input_tokens = 0
    primary_session_output_tokens = 0
    if args.agent:
        primary_session_key = f"agent:{args.agent}:main"
        primary = next((s for s in session_items if s.get("key") == primary_session_key), None)
        if isinstance(primary, dict):
            primary_session_total_tokens = _non_null_int(primary.get("totalTokens"))
            primary_session_input_tokens = _non_null_int(primary.get("inputTokens"))
            primary_session_output_tokens = _non_null_int(primary.get("outputTokens"))

    filtered_logs: list[dict[str, Any]] = []
    earliest_log_ms = None
    for entry in log_entries:
        if entry.get("type") != "log":
            continue
        ts = entry.get("time")
        if not isinstance(ts, str):
            continue
        ts_ms = _to_epoch_ms(ts)
        if ts_ms is None:
            continue
        if earliest_log_ms is None or ts_ms < earliest_log_ms:
            earliest_log_ms = ts_ms
        if ts_ms >= window_start_ms:
            filtered_logs.append(entry)

    runs_started = 0
    runs_completed = 0
    run_duration_sum_ms = 0
    tool_calls_started = 0
    run_failures = 0
    error_level_lines = 0

    for entry in filtered_logs:
        message = entry.get("message", "")
        level = str(entry.get("level", "")).lower()
        if level in {"error", "fatal"}:
            error_level_lines += 1

        if isinstance(message, str):
            if PROMPT_START_RE.search(message):
                runs_started += 1
            m_end = PROMPT_END_RE.search(message)
            if m_end:
                runs_completed += 1
                run_duration_sum_ms += int(m_end.group(1))
            if TOOL_START_RE.search(message):
                tool_calls_started += 1
            if RUN_ERROR_RE.search(message):
                run_failures += 1

    avg_duration_ms = int(run_duration_sum_ms / runs_completed) if runs_completed > 0 else 0
    window_covered = bool(earliest_log_ms is not None and earliest_log_ms <= window_start_ms)
    prompts_estimated = runs_started
    utilization_pct = (prompts_estimated / args.prompt_limit * 100.0) if args.prompt_limit > 0 else 0.0
    projected_prompts = (
        prompts_estimated * args.prompt_window_minutes / args.window_minutes
        if args.window_minutes > 0
        else 0.0
    )
    projected_utilization_pct = (
        projected_prompts / args.prompt_limit * 100.0 if args.prompt_limit > 0 else 0.0
    )

    report = {
        "version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "window_minutes": args.window_minutes,
        "agent": args.agent or "all",
        "token_usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens_snapshot": total_tokens,
            "primary_session_key": primary_session_key,
            "primary_session_total_tokens": primary_session_total_tokens,
            "primary_session_input_tokens": primary_session_input_tokens,
            "primary_session_output_tokens": primary_session_output_tokens,
            "fresh_total_sessions": fresh_total_sessions,
            "session_count": len(session_items),
        },
        "runtime": {
            "runs_started": runs_started,
            "tasks_completed": runs_completed,
            "failures": run_failures,
            "error_level_lines": error_level_lines,
            "tool_calls_started": tool_calls_started,
            "duration_ms_sum": run_duration_sum_ms,
            "duration_ms_avg": avg_duration_ms,
        },
        "quota_estimate": {
            "provider": "minimax",
            "prompt_limit": args.prompt_limit,
            "prompt_window_minutes": args.prompt_window_minutes,
            "prompts_estimated_in_window": prompts_estimated,
            "utilization_pct_of_limit": round(utilization_pct, 2),
            "projected_prompts_in_quota_window": round(projected_prompts, 2),
            "projected_utilization_pct_of_limit": round(projected_utilization_pct, 2),
            "projected_over_limit": projected_prompts > args.prompt_limit,
        },
        "log_coverage": {
            "window_fully_covered": window_covered,
            "lines_requested": args.log_limit,
            "lines_parsed": len(filtered_logs),
            "oldest_log_time": (
                dt.datetime.fromtimestamp(earliest_log_ms / 1000, tz=dt.timezone.utc).isoformat()
                if earliest_log_ms
                else None
            ),
        },
        "commands": {
            "sessions": sessions_cmd,
            "logs": logs_cmd,
        },
    }
    return report


def _format_text(report: dict[str, Any]) -> str:
    t = report["token_usage"]
    r = report["runtime"]
    q = report["quota_estimate"]
    c = report["log_coverage"]
    return (
        "OpenClaw Usage Report\n"
        f"- window: {report['window_minutes']}m\n"
        f"- agent: {report['agent']}\n"
        f"- generated_at: {report['generated_at']}\n"
        "\n"
        "Token snapshot\n"
        f"- input_tokens: {t['input_tokens']}\n"
        f"- output_tokens: {t['output_tokens']}\n"
        f"- total_tokens_snapshot: {t['total_tokens_snapshot']}\n"
        f"- fresh_total_sessions: {t['fresh_total_sessions']}/{t['session_count']}\n"
        "\n"
        "Cycle runtime\n"
        f"- tasks_completed: {r['tasks_completed']}\n"
        f"- runs_started: {r['runs_started']}\n"
        f"- failures: {r['failures']}\n"
        f"- error_level_lines: {r['error_level_lines']}\n"
        f"- tool_calls_started: {r['tool_calls_started']}\n"
        f"- duration_sum_sec: {r['duration_ms_sum'] // 1000}\n"
        f"- duration_avg_sec: {r['duration_ms_avg'] // 1000}\n"
        "\n"
        "Quota estimate\n"
        f"- provider: {q['provider']}\n"
        f"- plan_limit: {q['prompt_limit']} prompts / {q['prompt_window_minutes']}m\n"
        f"- prompts_estimated_in_window: {q['prompts_estimated_in_window']}\n"
        f"- utilization_pct_of_limit: {q['utilization_pct_of_limit']}\n"
        f"- projected_prompts_in_quota_window: {q['projected_prompts_in_quota_window']}\n"
        f"- projected_utilization_pct_of_limit: {q['projected_utilization_pct_of_limit']}\n"
        f"- projected_over_limit: {str(q['projected_over_limit']).lower()}\n"
        "\n"
        "Coverage\n"
        f"- window_fully_covered: {str(c['window_fully_covered']).lower()}\n"
        f"- lines_parsed: {c['lines_parsed']} (requested {c['lines_requested']})\n"
        f"- oldest_log_time: {c['oldest_log_time']}\n"
    )


def parse_args(argv: list[str]) -> ReportArgs:
    parser = argparse.ArgumentParser(description="OpenClaw usage report for autonomy cost/throughput tracking.")
    parser.add_argument("--window-minutes", type=int, default=1440, help="Lookback window in minutes (default: 1440).")
    parser.add_argument("--agent", default="main", help="Agent id to report on (default: main). Use 'all' for all agents.")
    parser.add_argument("--log-limit", type=int, default=5000, help="Max log lines to request (default: 5000).")
    parser.add_argument(
        "--prompt-limit",
        type=int,
        default=300,
        help="Provider prompt limit per prompt window (default: 300).",
    )
    parser.add_argument(
        "--prompt-window-minutes",
        type=int,
        default=300,
        help="Provider prompt window in minutes (default: 300 i.e., 5h).",
    )
    parser.add_argument("--openclaw-bin", default=default_openclaw_bin(), help="OpenClaw CLI path.")
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    ns = parser.parse_args(argv)
    agent = None if ns.agent == "all" else ns.agent
    return ReportArgs(
        window_minutes=ns.window_minutes,
        agent=agent,
        log_limit=ns.log_limit,
        openclaw_bin=ns.openclaw_bin,
        prompt_limit=ns.prompt_limit,
        prompt_window_minutes=ns.prompt_window_minutes,
        as_json=ns.json,
    )


def main(argv: list[str]) -> int:
    try:
        args = parse_args(argv)
        report = build_report(args)
    except Exception as exc:  # fail-safe CLI behavior
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "E_USAGE_REPORT_FAILED",
                    "message": str(exc),
                },
                indent=2,
            )
        )
        return 2

    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
