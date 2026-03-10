#!/usr/bin/env python3
"""Build a weekly leaderboard from baseline eval reports."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any


def _parse_iso_ts(raw: Any) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _safe_float(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    return 0.0


def _load_report(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _render_md(summary: dict[str, Any]) -> str:
    agg = summary.get("aggregate", {})
    rows = summary.get("leaderboard", [])
    hot = summary.get("failure_hotspots", [])

    lines = [
        "# OpenClaw Weekly Baseline Leaderboard",
        "",
        f"- Generated at: `{summary.get('generated_at')}`",
        f"- Window days: `{summary.get('window_days')}`",
        f"- Runs in window: `{agg.get('run_count')}`",
        f"- Pass runs: `{agg.get('pass_runs')}`",
        f"- Avg score: `{agg.get('avg_score_pct')}`",
        f"- Best score: `{agg.get('best_score_pct')}`",
        f"- Worst score: `{agg.get('worst_score_pct')}`",
        "",
        "## Leaderboard",
        "",
        "| Rank | Run ID | Score | Status | Completion | Failure | Hook failures |",
        "|---:|---|---:|---|---:|---:|---:|",
    ]

    for row in rows:
        lines.append(
            "| {rank} | {run_id} | {score:.2f} | {status} | {completion:.3f} | {failure:.3f} | {hook:.0f} |".format(
                rank=row.get("rank", 0),
                run_id=row.get("run_id", ""),
                score=float(row.get("score_pct", 0.0)),
                status=row.get("status", "unknown"),
                completion=float(row.get("completion_rate", 0.0)),
                failure=float(row.get("failure_rate", 0.0)),
                hook=float(row.get("hook_failure_signals_24h", 0.0)),
            )
        )

    if hot:
        lines.extend(["", "## Failure Hotspots", ""])
        for item in hot:
            lines.append(f"- `{item.get('metric_id')}` in `{item.get('fail_count')}` run(s)")

    return "\n".join(lines) + "\n"


def build_weekly_leaderboard(*, reports_dir: Path, now_utc: dt.datetime, days: int) -> dict[str, Any]:
    cutoff = now_utc - dt.timedelta(days=days)
    candidates: list[dict[str, Any]] = []
    for path in sorted(reports_dir.glob("run-*.json")):
        payload = _load_report(path)
        if payload is None:
            continue
        ts = _parse_iso_ts(payload.get("generated_at"))
        if ts is None or ts < cutoff:
            continue
        agg = payload.get("aggregate", {}) if isinstance(payload.get("aggregate"), dict) else {}
        derived = payload.get("derived_metrics", {}) if isinstance(payload.get("derived_metrics"), dict) else {}
        metrics = payload.get("metrics", []) if isinstance(payload.get("metrics"), list) else []
        fail_metrics = [m.get("metric_id") for m in metrics if isinstance(m, dict) and m.get("status") == "fail"]
        candidates.append(
            {
                "run_id": payload.get("run_id", path.stem.replace("run-", "")),
                "generated_at": ts.isoformat(),
                "score_pct": _safe_float(agg.get("score_pct")),
                "status": agg.get("status", "unknown"),
                "completion_rate": _safe_float(derived.get("completion_rate")),
                "failure_rate": _safe_float(derived.get("failure_rate")),
                "hook_failure_signals_24h": _safe_float(derived.get("hook_failure_signals_24h")),
                "fail_metrics": fail_metrics,
            }
        )

    ranked = sorted(candidates, key=lambda row: row.get("score_pct", 0.0), reverse=True)
    for idx, row in enumerate(ranked, start=1):
        row["rank"] = idx

    run_count = len(ranked)
    pass_runs = sum(1 for row in ranked if row.get("status") == "pass")
    avg_score = round(sum(_safe_float(row.get("score_pct")) for row in ranked) / run_count, 4) if ranked else 0.0
    best_score = _safe_float(ranked[0]["score_pct"]) if ranked else 0.0
    worst_score = _safe_float(ranked[-1]["score_pct"]) if ranked else 0.0

    fail_counts: dict[str, int] = {}
    for row in ranked:
        for metric_id in row.get("fail_metrics", []):
            if not isinstance(metric_id, str) or not metric_id:
                continue
            fail_counts[metric_id] = fail_counts.get(metric_id, 0) + 1

    hotspots = [
        {"metric_id": metric_id, "fail_count": count}
        for metric_id, count in sorted(fail_counts.items(), key=lambda item: item[1], reverse=True)
    ][:10]

    return {
        "version": 1,
        "generated_at": now_utc.isoformat(),
        "window_days": days,
        "aggregate": {
            "run_count": run_count,
            "pass_runs": pass_runs,
            "pass_rate": round((pass_runs / run_count), 4) if run_count else 0.0,
            "avg_score_pct": avg_score,
            "best_score_pct": best_score,
            "worst_score_pct": worst_score,
        },
        "leaderboard": ranked,
        "failure_hotspots": hotspots,
    }


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate weekly leaderboard from baseline eval reports.")
    parser.add_argument("--reports-dir", default="evals/reports/baseline_v1", help="Directory with run-*.json reports.")
    parser.add_argument("--days", type=int, default=7, help="Window length in days.")
    parser.add_argument("--json-out", default="evals/reports/baseline_v1/weekly-leaderboard.json")
    parser.add_argument("--md-out", default="evals/reports/baseline_v1/weekly-leaderboard.md")
    parser.add_argument("--now", help="Optional ISO-8601 timestamp for deterministic runs.")
    parser.add_argument("--json", action="store_true", help="Print leaderboard JSON to stdout.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    ns = parse_args(argv)
    now_utc = _parse_iso_ts(ns.now) if ns.now else dt.datetime.now(dt.timezone.utc)
    if now_utc is None:
        print(json.dumps({"ok": False, "error": "E_INVALID_NOW", "message": "--now timestamp is invalid"}, indent=2))
        return 2

    reports_dir = Path(ns.reports_dir)
    summary = build_weekly_leaderboard(reports_dir=reports_dir, now_utc=now_utc, days=ns.days)
    if summary["aggregate"]["run_count"] == 0:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "E_NO_REPORTS",
                    "message": f"No run-*.json files found in window under {reports_dir}",
                },
                indent=2,
            )
        )
        return 4

    json_out = Path(ns.json_out)
    md_out = Path(ns.md_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    md_out.write_text(_render_md(summary), encoding="utf-8")

    if ns.json:
        print(json.dumps(summary, indent=2))
    else:
        agg = summary["aggregate"]
        print(
            "OpenClaw Weekly Baseline Leaderboard\n"
            f"- run_count: {agg['run_count']}\n"
            f"- pass_rate: {agg['pass_rate']}\n"
            f"- avg_score_pct: {agg['avg_score_pct']}\n"
            f"- json_out: {json_out}\n"
            f"- md_out: {md_out}\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
