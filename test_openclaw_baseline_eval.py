import json
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, cwd=str(cwd))


class OpenClawBaselineEvalTests(unittest.TestCase):
    def _write_usage_report(self, path: Path, *, good: bool) -> None:
        if good:
            runtime = {
                "runs_started": 40,
                "tasks_completed": 36,
                "failures": 2,
                "tool_calls_started": 62,
                "duration_ms_avg": 60000,
            }
            tokens = {"total_tokens_snapshot": 300000}
        else:
            runtime = {
                "runs_started": 20,
                "tasks_completed": 8,
                "failures": 9,
                "tool_calls_started": 180,
                "duration_ms_avg": 500000,
            }
            tokens = {"total_tokens_snapshot": 900000}

        payload = {
            "version": 1,
            "generated_at": "2026-02-28T12:00:00+00:00",
            "runtime": runtime,
            "token_usage": tokens,
            "log_coverage": {"window_fully_covered": True},
        }
        path.write_text(json.dumps(payload) + "\n", encoding="utf-8")

    def _write_hook_log(self, path: Path, *, failures: int) -> None:
        rows = []
        for idx in range(failures):
            rows.append(
                {
                    "timestamp": "2026-02-28T10:00:00+00:00",
                    "event": "command:stop",
                    "action": "stop",
                    "severity": "error",
                    "signal": "session_interruption",
                }
            )
        if not rows:
            rows.append(
                {
                    "timestamp": "2026-02-28T10:00:00+00:00",
                    "event": "command:new",
                    "action": "new",
                    "severity": "info",
                    "signal": "command_activity",
                }
            )
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def test_eval_pass_writes_latest_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usage = root / "usage.json"
            hooks = root / "hook.jsonl"
            out_dir = root / "reports"
            baseline = root / "baseline.json"

            self._write_usage_report(usage, good=True)
            self._write_hook_log(hooks, failures=1)
            baseline.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "benchmark_name": "openclaw-baseline-v1",
                        "score_pct": 65.0,
                        "metrics": {"completion_rate": 0.7},
                    }
                ),
                encoding="utf-8",
            )

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_baseline_eval.py",
                    "--usage-json",
                    str(usage),
                    "--hook-log",
                    str(hooks),
                    "--out-dir",
                    str(out_dir),
                    "--baseline",
                    str(baseline),
                    "--json",
                ],
                cwd=PROJECT_ROOT,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["aggregate"]["status"], "pass")
            self.assertGreater(payload["aggregate"]["score_pct"], 70.0)
            self.assertTrue((out_dir / "latest.json").exists())
            self.assertTrue((out_dir / "latest.md").exists())

    def test_eval_fail_returns_nonzero_with_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usage = root / "usage.json"
            hooks = root / "hook.jsonl"
            out_dir = root / "reports"
            baseline = root / "baseline.json"

            self._write_usage_report(usage, good=False)
            self._write_hook_log(hooks, failures=25)
            baseline.write_text(json.dumps({"version": 1, "metrics": {}}), encoding="utf-8")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_baseline_eval.py",
                    "--usage-json",
                    str(usage),
                    "--hook-log",
                    str(hooks),
                    "--out-dir",
                    str(out_dir),
                    "--baseline",
                    str(baseline),
                    "--fail-on-regression",
                    "--json",
                ],
                cwd=PROJECT_ROOT,
            )
            self.assertEqual(proc.returncode, 3, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["aggregate"]["status"], "fail")
            self.assertGreaterEqual(payload["aggregate"]["hard_fail_count"], 1)

    def test_eval_fail_when_runs_started_below_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usage = root / "usage.json"
            hooks = root / "hook.jsonl"
            out_dir = root / "reports"
            baseline = root / "baseline.json"
            schema = root / "schema.json"

            usage.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "generated_at": "2026-02-28T12:00:00+00:00",
                        "runtime": {
                            "runs_started": 2,
                            "tasks_completed": 2,
                            "failures": 0,
                            "tool_calls_started": 2,
                            "duration_ms_avg": 50000,
                        },
                        "token_usage": {
                            "total_tokens_snapshot": 10000,
                            "primary_session_total_tokens": 10000,
                        },
                        "log_coverage": {"window_fully_covered": True},
                    }
                ),
                encoding="utf-8",
            )
            self._write_hook_log(hooks, failures=0)
            baseline.write_text(json.dumps({"version": 1, "metrics": {}}), encoding="utf-8")
            schema.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "name": "test-schema",
                        "gates": {
                            "minimum_score": 70.0,
                            "minimum_pass_ratio": 0.7,
                            "minimum_runs_started": 5,
                            "allow_hard_fail": False,
                        },
                        "metrics": [
                            {
                                "id": "completion_rate",
                                "label": "Completion Rate",
                                "direction": "higher",
                                "weight": 1.0,
                                "target": 0.9,
                                "pass": 0.75,
                                "fail": 0.55,
                                "unit": "ratio",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_baseline_eval.py",
                    "--schema",
                    str(schema),
                    "--usage-json",
                    str(usage),
                    "--hook-log",
                    str(hooks),
                    "--out-dir",
                    str(out_dir),
                    "--baseline",
                    str(baseline),
                    "--fail-on-regression",
                    "--json",
                ],
                cwd=PROJECT_ROOT,
            )
            self.assertEqual(proc.returncode, 3, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["aggregate"]["status"], "fail")
            self.assertIn("insufficient_runs_started", payload["aggregate"]["fail_reasons"])


if __name__ == "__main__":
    unittest.main()
