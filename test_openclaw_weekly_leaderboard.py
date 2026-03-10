import json
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, cwd=str(cwd))


def _write_report(path: Path, *, run_id: str, generated_at: str, score: float, status: str, fail_metric: str | None) -> None:
    metrics = []
    if fail_metric:
        metrics.append({"metric_id": fail_metric, "status": "fail"})
    payload = {
        "version": 1,
        "run_id": run_id,
        "generated_at": generated_at,
        "aggregate": {"score_pct": score, "status": status},
        "derived_metrics": {
            "completion_rate": 0.8,
            "failure_rate": 0.1,
            "hook_failure_signals_24h": 3,
        },
        "metrics": metrics,
    }
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")


class OpenClawWeeklyLeaderboardTests(unittest.TestCase):
    def test_weekly_leaderboard_filters_window_and_ranks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reports_dir = root / "reports"
            reports_dir.mkdir(parents=True)
            json_out = root / "weekly.json"
            md_out = root / "weekly.md"

            _write_report(
                reports_dir / "run-1.json",
                run_id="run-1",
                generated_at="2026-02-27T10:00:00+00:00",
                score=85.0,
                status="pass",
                fail_metric=None,
            )
            _write_report(
                reports_dir / "run-2.json",
                run_id="run-2",
                generated_at="2026-02-24T10:00:00+00:00",
                score=74.0,
                status="fail",
                fail_metric="failure_rate",
            )
            _write_report(
                reports_dir / "run-3.json",
                run_id="run-3",
                generated_at="2026-02-10T10:00:00+00:00",
                score=99.0,
                status="pass",
                fail_metric=None,
            )

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_weekly_leaderboard.py",
                    "--reports-dir",
                    str(reports_dir),
                    "--days",
                    "7",
                    "--now",
                    "2026-02-28T12:00:00+00:00",
                    "--json-out",
                    str(json_out),
                    "--md-out",
                    str(md_out),
                    "--json",
                ],
                cwd=PROJECT_ROOT,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["aggregate"]["run_count"], 2)
            self.assertEqual(payload["leaderboard"][0]["run_id"], "run-1")
            self.assertEqual(payload["failure_hotspots"][0]["metric_id"], "failure_rate")
            self.assertTrue(json_out.exists())
            self.assertTrue(md_out.exists())


if __name__ == "__main__":
    unittest.main()
