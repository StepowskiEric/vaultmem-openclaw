#!/usr/bin/env python3
"""Nightly baseline regression evaluator for OpenClaw objective completion."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openclaw_paths import default_openclaw_bin
from openclaw_usage_report import ReportArgs, build_report


DEFAULT_SCHEMA_PATH = Path("evals/datasets/openclaw_baseline_benchmark_v1.json")
DEFAULT_BASELINE_PATH = Path("evals/baselines/openclaw_baseline_v1.json")
DEFAULT_OUT_DIR = Path("evals/reports/baseline_v1")
DEFAULT_HOOK_LOG_PATH = Path.home() / ".openclaw" / "workspace" / "memory" / "baseline_failure_events.jsonl"
DEFAULT_FALLBACK_COMMAND_LOG_PATH = Path.home() / ".openclaw" / "logs" / "commands.log"

_FAILURE_SIGNALS = {
    "failure",
    "session_interruption",
    "tool_error",
    "command_error",
}
_FAILURE_SEVERITIES = {"error", "fatal"}


@dataclass
class MetricConfig:
    metric_id: str
    label: str
    direction: str
    weight: float
    target: float
    pass_threshold: float
    fail_threshold: float
    unit: str


class BaselineEvalError(ValueError):
    """Raised for invalid benchmark schema or report shape."""


def _load_json(path: Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise BaselineEvalError(f"JSON path not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise BaselineEvalError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise BaselineEvalError(f"JSON root in {path} must be an object")
    return loaded


def _parse_metric_config(row: dict[str, Any]) -> MetricConfig:
    metric_id = row.get("id")
    label = row.get("label")
    direction = row.get("direction")
    weight = row.get("weight")
    target = row.get("target")
    pass_threshold = row.get("pass")
    fail_threshold = row.get("fail")
    unit = row.get("unit", "raw")

    if not isinstance(metric_id, str) or not metric_id.strip():
        raise BaselineEvalError("metric id must be a non-empty string")
    if not isinstance(label, str) or not label.strip():
        raise BaselineEvalError(f"metric {metric_id} label must be a non-empty string")
    if direction not in {"higher", "lower"}:
        raise BaselineEvalError(f"metric {metric_id} direction must be 'higher' or 'lower'")
    if not isinstance(weight, (int, float)) or float(weight) <= 0:
        raise BaselineEvalError(f"metric {metric_id} weight must be > 0")
    if not isinstance(target, (int, float)) or not isinstance(pass_threshold, (int, float)) or not isinstance(
        fail_threshold, (int, float)
    ):
        raise BaselineEvalError(f"metric {metric_id} target/pass/fail must be numeric")
    if direction == "higher":
        if not (float(target) >= float(pass_threshold) >= float(fail_threshold)):
            raise BaselineEvalError(
                f"metric {metric_id} must satisfy target >= pass >= fail for higher direction"
            )
    else:
        if not (float(target) <= float(pass_threshold) <= float(fail_threshold)):
            raise BaselineEvalError(
                f"metric {metric_id} must satisfy target <= pass <= fail for lower direction"
            )

    return MetricConfig(
        metric_id=metric_id.strip(),
        label=label.strip(),
        direction=direction,
        weight=float(weight),
        target=float(target),
        pass_threshold=float(pass_threshold),
        fail_threshold=float(fail_threshold),
        unit=str(unit),
    )


def _parse_schema(path: Path) -> tuple[dict[str, Any], list[MetricConfig]]:
    schema = _load_json(path)
    metrics = schema.get("metrics")
    if not isinstance(metrics, list) or not metrics:
        raise BaselineEvalError("benchmark schema must include a non-empty metrics list")
    parsed: list[MetricConfig] = []
    seen: set[str] = set()
    for item in metrics:
        if not isinstance(item, dict):
            raise BaselineEvalError("each benchmark metric must be an object")
        cfg = _parse_metric_config(item)
        if cfg.metric_id in seen:
            raise BaselineEvalError(f"duplicate metric id in schema: {cfg.metric_id}")
        seen.add(cfg.metric_id)
        parsed.append(cfg)
    return schema, parsed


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


def _summarize_hook_log(path: Path, *, now_utc: dt.datetime, window_minutes: int) -> dict[str, Any]:
    cutoff = now_utc - dt.timedelta(minutes=window_minutes)
    effective_path = path
    fallback_path = None
    if not effective_path.exists() or not effective_path.is_file():
        if DEFAULT_FALLBACK_COMMAND_LOG_PATH.exists() and DEFAULT_FALLBACK_COMMAND_LOG_PATH.is_file():
            effective_path = DEFAULT_FALLBACK_COMMAND_LOG_PATH
            fallback_path = str(DEFAULT_FALLBACK_COMMAND_LOG_PATH)
        else:
            return {
                "log_path": str(path),
                "log_found": False,
                "window_minutes": window_minutes,
                "total_events": 0,
                "failure_count": 0,
                "unique_actions": 0,
                "event_counts": {},
            }

    if not effective_path.exists() or not effective_path.is_file():
        return {
            "log_path": str(path),
            "log_found": False,
            "window_minutes": window_minutes,
            "total_events": 0,
            "failure_count": 0,
            "unique_actions": 0,
            "event_counts": {},
        }

    total_events = 0
    failure_count = 0
    actions: set[str] = set()
    event_counts: dict[str, int] = {}

    for raw_line in effective_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        ts = _parse_iso_ts(row.get("timestamp") or row.get("time") or row.get("ts"))
        if ts is None or ts < cutoff:
            continue

        total_events += 1
        action = row.get("action")
        if isinstance(action, str) and action.strip():
            actions.add(action.strip())
        event_name = row.get("event")
        if isinstance(event_name, str) and event_name.strip():
            event_counts[event_name.strip()] = event_counts.get(event_name.strip(), 0) + 1

        severity = str(row.get("severity", "")).strip().lower()
        signal = str(row.get("signal", "")).strip().lower()
        if severity in _FAILURE_SEVERITIES or signal in _FAILURE_SIGNALS:
            failure_count += 1

    return {
        "log_path": str(effective_path),
        "configured_log_path": str(path),
        "fallback_used": bool(fallback_path),
        "fallback_path": fallback_path,
        "log_found": True,
        "window_minutes": window_minutes,
        "total_events": total_events,
        "failure_count": failure_count,
        "unique_actions": len(actions),
        "event_counts": event_counts,
    }


def _derive_metrics(usage_report: dict[str, Any], hook_summary: dict[str, Any]) -> dict[str, Any]:
    runtime = usage_report.get("runtime", {}) if isinstance(usage_report.get("runtime"), dict) else {}
    token_usage = usage_report.get("token_usage", {}) if isinstance(usage_report.get("token_usage"), dict) else {}
    coverage = usage_report.get("log_coverage", {}) if isinstance(usage_report.get("log_coverage"), dict) else {}

    runs_started = _safe_float(runtime.get("runs_started"))
    completions = _safe_float(runtime.get("tasks_completed"))
    failures = _safe_float(runtime.get("failures"))
    tool_calls = _safe_float(runtime.get("tool_calls_started"))
    avg_duration_sec = _safe_float(runtime.get("duration_ms_avg")) / 1000.0
    total_tokens_snapshot = _safe_float(token_usage.get("total_tokens_snapshot"))
    primary_session_total_tokens = _safe_float(token_usage.get("primary_session_total_tokens"))
    total_tokens = primary_session_total_tokens if primary_session_total_tokens > 0 else total_tokens_snapshot

    completion_rate = completions / runs_started if runs_started > 0 else 0.0
    failure_rate = failures / runs_started if runs_started > 0 else 0.0
    tool_calls_per_run = tool_calls / runs_started if runs_started > 0 else 0.0
    tokens_per_completion = total_tokens / completions if completions > 0 else total_tokens
    hook_failure_signals_24h = _safe_float(hook_summary.get("failure_count"))
    log_window_coverage = 1.0 if bool(coverage.get("window_fully_covered")) else 0.0

    return {
        "runs_started": runs_started,
        "tasks_completed": completions,
        "failures": failures,
        "tokens_source": ("primary_session_total_tokens" if primary_session_total_tokens > 0 else "total_tokens_snapshot"),
        "completion_rate": round(completion_rate, 6),
        "failure_rate": round(failure_rate, 6),
        "avg_duration_sec": round(avg_duration_sec, 6),
        "tool_calls_per_run": round(tool_calls_per_run, 6),
        "tokens_per_completion": round(tokens_per_completion, 6),
        "hook_failure_signals_24h": round(hook_failure_signals_24h, 6),
        "log_window_coverage": round(log_window_coverage, 6),
    }


def _normalize_metric(cfg: MetricConfig, value: float) -> float:
    if cfg.direction == "higher":
        if value >= cfg.target:
            return 1.0
        if value <= cfg.fail_threshold:
            return 0.0
        denom = cfg.target - cfg.fail_threshold
        return 0.0 if denom <= 0 else (value - cfg.fail_threshold) / denom

    if value <= cfg.target:
        return 1.0
    if value >= cfg.fail_threshold:
        return 0.0
    denom = cfg.fail_threshold - cfg.target
    return 0.0 if denom <= 0 else (cfg.fail_threshold - value) / denom


def _pass_and_hard_fail(cfg: MetricConfig, value: float) -> tuple[bool, bool]:
    if cfg.direction == "higher":
        pass_ok = value >= cfg.pass_threshold
        hard_fail = value < cfg.fail_threshold
        return pass_ok, hard_fail
    pass_ok = value <= cfg.pass_threshold
    hard_fail = value > cfg.fail_threshold
    return pass_ok, hard_fail


def _render_md(report: dict[str, Any]) -> str:
    agg = report.get("aggregate", {})
    hook = report.get("hook_summary", {})
    reg = report.get("regression", {})
    derived = report.get("derived_metrics", {})

    lines = [
        "# OpenClaw Baseline Eval v1",
        "",
        f"- Run ID: `{report.get('run_id')}`",
        f"- Generated at: `{report.get('generated_at')}`",
        f"- Status: `{agg.get('status')}`",
        f"- Score: `{agg.get('score_pct')}`",
        f"- Pass ratio: `{agg.get('pass_ratio')}`",
        f"- Runs started: `{derived.get('runs_started')}`",
        f"- Hard fails: `{agg.get('hard_fail_count')}`",
        "",
        "## Metrics",
        "",
        "| Metric | Value | Target | Pass | Fail | Score | Status |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]

    for row in report.get("metrics", []):
        if not isinstance(row, dict):
            continue
        lines.append(
            "| {label} | {value:.4f} | {target:.4f} | {passv:.4f} | {failv:.4f} | {score:.2f} | {status} |".format(
                label=row.get("label", row.get("metric_id")),
                value=float(row.get("value", 0.0)),
                target=float(row.get("target", 0.0)),
                passv=float(row.get("pass_threshold", 0.0)),
                failv=float(row.get("fail_threshold", 0.0)),
                score=float(row.get("weighted_points", 0.0)),
                status=row.get("status", "unknown"),
            )
        )

    lines.extend(
        [
            "",
            "## Hook Summary",
            "",
            f"- Hook log found: `{hook.get('log_found')}`",
            f"- Events in window: `{hook.get('total_events')}`",
            f"- Failure signals in window: `{hook.get('failure_count')}`",
            f"- Unique actions in window: `{hook.get('unique_actions')}`",
            "",
            "## Regression",
            "",
            f"- Baseline path: `{reg.get('baseline_path')}`",
            f"- Baseline present: `{reg.get('baseline_present')}`",
            f"- Score delta: `{reg.get('score_delta')}`",
            f"- Trend: `{reg.get('trend')}`",
            "",
        ]
    )

    return "\n".join(lines)


def _load_baseline(path: Path) -> dict[str, Any] | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _collect_usage_report(ns: argparse.Namespace) -> dict[str, Any]:
    if ns.usage_json:
        return _load_json(Path(ns.usage_json))
    report_args = ReportArgs(
        window_minutes=ns.window_minutes,
        agent=(None if ns.agent == "all" else ns.agent),
        log_limit=ns.log_limit,
        openclaw_bin=ns.openclaw_bin,
        prompt_limit=ns.prompt_limit,
        prompt_window_minutes=ns.prompt_window_minutes,
        as_json=True,
    )
    return build_report(report_args)


def run_baseline_eval(ns: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    now_utc = dt.datetime.now(dt.timezone.utc)
    schema_path = Path(ns.schema)
    baseline_path = Path(ns.baseline)
    out_dir = Path(ns.out_dir)
    hook_log_path = Path(ns.hook_log)

    schema, metric_cfgs = _parse_schema(schema_path)
    usage_report = _collect_usage_report(ns)
    hook_summary = _summarize_hook_log(hook_log_path, now_utc=now_utc, window_minutes=ns.window_minutes)
    metric_values = _derive_metrics(usage_report, hook_summary)

    baseline = _load_baseline(baseline_path)
    baseline_metrics = baseline.get("metrics", {}) if isinstance(baseline, dict) else {}
    if not isinstance(baseline_metrics, dict):
        baseline_metrics = {}

    evaluated: list[dict[str, Any]] = []
    pass_count = 0
    hard_fail_count = 0
    total_weight = 0.0
    weighted_points = 0.0

    for cfg in metric_cfgs:
        value = _safe_float(metric_values.get(cfg.metric_id))
        normalized = _normalize_metric(cfg, value)
        pass_ok, hard_fail = _pass_and_hard_fail(cfg, value)
        points = normalized * cfg.weight
        status = "pass" if pass_ok else ("fail" if hard_fail else "warn")
        baseline_value = baseline_metrics.get(cfg.metric_id)
        baseline_value_num = _safe_float(baseline_value) if isinstance(baseline_value, (int, float)) else None

        if pass_ok:
            pass_count += 1
        if hard_fail:
            hard_fail_count += 1
        total_weight += cfg.weight
        weighted_points += points

        evaluated.append(
            {
                "metric_id": cfg.metric_id,
                "label": cfg.label,
                "direction": cfg.direction,
                "unit": cfg.unit,
                "value": round(value, 6),
                "target": cfg.target,
                "pass_threshold": cfg.pass_threshold,
                "fail_threshold": cfg.fail_threshold,
                "normalized_score": round(normalized, 6),
                "weight": cfg.weight,
                "weighted_points": round(points * 100.0, 4),
                "status": status,
                "delta_vs_baseline": (
                    round(value - baseline_value_num, 6) if baseline_value_num is not None else None
                ),
            }
        )

    pass_ratio = (pass_count / len(metric_cfgs)) if metric_cfgs else 0.0
    score_pct = (weighted_points / total_weight * 100.0) if total_weight > 0 else 0.0

    gates = schema.get("gates", {}) if isinstance(schema.get("gates"), dict) else {}
    min_score = float(gates.get("minimum_score", 70.0))
    min_pass_ratio = float(gates.get("minimum_pass_ratio", 0.7))
    min_runs_started = int(gates.get("minimum_runs_started", 1))
    allow_hard_fail = bool(gates.get("allow_hard_fail", False))

    status = "pass"
    fail_reasons: list[str] = []
    if hard_fail_count > 0 and not allow_hard_fail:
        status = "fail"
        fail_reasons.append("hard_fail_metric")
    if score_pct < min_score:
        status = "fail"
        fail_reasons.append("score_below_gate")
    if pass_ratio < min_pass_ratio:
        status = "fail"
        fail_reasons.append("pass_ratio_below_gate")
    if _safe_float(metric_values.get("runs_started")) < float(min_runs_started):
        status = "fail"
        fail_reasons.append("insufficient_runs_started")

    baseline_score = baseline.get("score_pct") if isinstance(baseline, dict) else None
    baseline_score_num = _safe_float(baseline_score) if isinstance(baseline_score, (int, float)) else None
    score_delta = round(score_pct - baseline_score_num, 4) if baseline_score_num is not None else None
    if score_delta is None:
        trend = "no_baseline"
    elif score_delta > 2.0:
        trend = "improved"
    elif score_delta < -2.0:
        trend = "regressed"
    else:
        trend = "steady"

    run_id = now_utc.strftime("%Y%m%dT%H%M%SZ")
    report = {
        "version": 1,
        "run_id": run_id,
        "generated_at": now_utc.isoformat(),
        "benchmark": {
            "name": schema.get("name", "openclaw-baseline-v1"),
            "schema_path": str(schema_path),
        },
        "aggregate": {
            "status": status,
            "score_pct": round(score_pct, 4),
            "pass_ratio": round(pass_ratio, 4),
            "pass_count": pass_count,
            "metric_count": len(metric_cfgs),
            "hard_fail_count": hard_fail_count,
            "fail_reasons": fail_reasons,
            "gate_minimum_score": min_score,
            "gate_minimum_pass_ratio": min_pass_ratio,
            "gate_minimum_runs_started": min_runs_started,
        },
        "derived_metrics": metric_values,
        "metrics": evaluated,
        "regression": {
            "baseline_path": str(baseline_path),
            "baseline_present": baseline is not None,
            "baseline_score_pct": baseline_score_num,
            "score_delta": score_delta,
            "trend": trend,
        },
        "hook_summary": hook_summary,
        "usage_report": usage_report,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    json_run_path = out_dir / f"run-{run_id}.json"
    md_run_path = out_dir / f"run-{run_id}.md"
    json_latest_path = out_dir / "latest.json"
    md_latest_path = out_dir / "latest.md"

    md_text = _render_md(report)
    json_payload = json.dumps(report, indent=2)
    json_run_path.write_text(json_payload + "\n", encoding="utf-8")
    md_run_path.write_text(md_text, encoding="utf-8")
    json_latest_path.write_text(json_payload + "\n", encoding="utf-8")
    md_latest_path.write_text(md_text, encoding="utf-8")

    report["artifacts"] = {
        "json_run_path": str(json_run_path),
        "md_run_path": str(md_run_path),
        "json_latest_path": str(json_latest_path),
        "md_latest_path": str(md_latest_path),
    }

    if ns.update_baseline:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_payload = {
            "version": 1,
            "benchmark_name": schema.get("name", "openclaw-baseline-v1"),
            "updated_at": now_utc.isoformat(),
            "source_run_id": run_id,
            "score_pct": round(score_pct, 4),
            "metrics": {row["metric_id"]: row["value"] for row in evaluated},
        }
        baseline_path.write_text(json.dumps(baseline_payload, indent=2) + "\n", encoding="utf-8")
        report["regression"]["baseline_updated"] = True
    else:
        report["regression"]["baseline_updated"] = False

    exit_code = 0
    if status == "fail" and ns.fail_on_regression:
        exit_code = 3
    return exit_code, report


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run OpenClaw baseline objective-completion regression eval.")
    parser.add_argument("--schema", default=str(DEFAULT_SCHEMA_PATH), help="Benchmark schema JSON path.")
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE_PATH), help="Baseline JSON path.")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="Output directory for reports.")
    parser.add_argument(
        "--hook-log",
        default=str(DEFAULT_HOOK_LOG_PATH),
        help="Path to hook failure log JSONL file.",
    )
    parser.add_argument(
        "--usage-json",
        help="Optional existing usage report JSON path. When provided, OpenClaw CLI is not called.",
    )

    parser.add_argument("--window-minutes", type=int, default=1440, help="Usage/failure lookback window.")
    parser.add_argument("--agent", default="main", help="Agent id or 'all'.")
    parser.add_argument("--log-limit", type=int, default=5000, help="Log lines requested from OpenClaw.")
    parser.add_argument("--openclaw-bin", default=default_openclaw_bin(), help="OpenClaw CLI path.")
    parser.add_argument("--prompt-limit", type=int, default=300, help="Provider prompt limit for usage report.")
    parser.add_argument(
        "--prompt-window-minutes",
        type=int,
        default=300,
        help="Provider prompt quota window in minutes.",
    )

    parser.add_argument("--update-baseline", action="store_true", help="Write the current run as the baseline.")
    parser.add_argument("--fail-on-regression", action="store_true", help="Exit non-zero when aggregate status is fail.")
    parser.add_argument("--json", action="store_true", help="Emit full JSON payload to stdout.")
    return parser.parse_args(argv)


def _format_summary(report: dict[str, Any]) -> str:
    agg = report.get("aggregate", {})
    metrics = report.get("derived_metrics", {})
    artifacts = report.get("artifacts", {})
    return (
        "OpenClaw Baseline Eval v1\n"
        f"- status: {agg.get('status')}\n"
        f"- score_pct: {agg.get('score_pct')}\n"
        f"- pass_ratio: {agg.get('pass_ratio')}\n"
        f"- completion_rate: {metrics.get('completion_rate')}\n"
        f"- failure_rate: {metrics.get('failure_rate')}\n"
        f"- tokens_per_completion: {metrics.get('tokens_per_completion')}\n"
        f"- hook_failure_signals_24h: {metrics.get('hook_failure_signals_24h')}\n"
        f"- latest_json: {artifacts.get('json_latest_path')}\n"
        f"- latest_md: {artifacts.get('md_latest_path')}\n"
    )


def main(argv: list[str]) -> int:
    try:
        ns = parse_args(argv)
        code, report = run_baseline_eval(ns)
    except Exception as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "E_BASELINE_EVAL_FAILED",
                    "message": str(exc),
                },
                indent=2,
            )
        )
        return 2

    if ns.json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_summary(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
