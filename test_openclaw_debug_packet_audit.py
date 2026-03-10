import json
import datetime as dt
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, cwd=str(PROJECT_ROOT))


class OpenClawDebugPacketAuditTests(unittest.TestCase):
    def _write_fake_usage_report(self, repo_root: Path, *, failures: int, error_lines: int) -> None:
        scripts_dir = repo_root / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        script = scripts_dir / "openclaw_usage_report.py"
        script.write_text(
            textwrap.dedent(
                f"""\
                #!/usr/bin/env python3
                import json
                print(json.dumps({{"runtime": {{"failures": {failures}, "error_level_lines": {error_lines}}}}}))
                """
            ),
            encoding="utf-8",
        )
        mode = script.stat().st_mode
        script.chmod(mode | stat.S_IXUSR)

    def _write_packet(self, packet_dir: Path, *, minutes_ago: int, agent: str = "openclaw") -> None:
        run_dir = packet_dir / "run-test"
        run_dir.mkdir(parents=True, exist_ok=True)
        generated = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes_ago)).isoformat()
        payload = {
            "generated_at": generated,
            "request": {"agent": agent},
        }
        (packet_dir / "latest.json").write_text(json.dumps(payload), encoding="utf-8")

    def _write_fake_autopilot(self, repo_root: Path, *, mode: str) -> None:
        scripts_dir = repo_root / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        script = scripts_dir / "openclaw_autopilot.py"
        script.write_text(
            textwrap.dedent(
                f"""\
                #!/usr/bin/env python3
                import json
                print(json.dumps({{"state": {{"mode": "{mode}"}}}}))
                """
            ),
            encoding="utf-8",
        )
        current = script.stat().st_mode
        script.chmod(current | stat.S_IXUSR)

    def test_missing_recent_packet_when_over_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            packet_dir = root / "packets"
            packet_dir.mkdir(parents=True)
            self._write_fake_usage_report(repo_root, failures=3, error_lines=50)
            self._write_fake_autopilot(repo_root, mode="autonomous")
            self._write_packet(packet_dir, minutes_ago=600, agent="openclaw")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_debug_packet_audit.py",
                    "--repo-root",
                    str(repo_root),
                    "--packet-dir",
                    str(packet_dir),
                    "--failure-threshold",
                    "1",
                    "--error-lines-threshold",
                    "10",
                    "--max-packet-age-minutes",
                    "120",
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["over_budget"])
            self.assertTrue(payload["missing_required_packet"])

    def test_recent_packet_satisfies_requirement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            packet_dir = root / "packets"
            packet_dir.mkdir(parents=True)
            self._write_fake_usage_report(repo_root, failures=2, error_lines=15)
            self._write_fake_autopilot(repo_root, mode="autonomous")
            self._write_packet(packet_dir, minutes_ago=10, agent="openclaw")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_debug_packet_audit.py",
                    "--repo-root",
                    str(repo_root),
                    "--packet-dir",
                    str(packet_dir),
                    "--failure-threshold",
                    "1",
                    "--error-lines-threshold",
                    "10",
                    "--max-packet-age-minutes",
                    "120",
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["over_budget"])
            self.assertFalse(payload["missing_required_packet"])

    def test_noop_when_mode_not_autonomous(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            packet_dir = root / "packets"
            packet_dir.mkdir(parents=True)
            self._write_fake_usage_report(repo_root, failures=5, error_lines=99)
            self._write_fake_autopilot(repo_root, mode="supervised")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_debug_packet_audit.py",
                    "--repo-root",
                    str(repo_root),
                    "--packet-dir",
                    str(packet_dir),
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload.get("action"), "no_op")
            self.assertEqual(payload.get("reason"), "mode_not_autonomous")
            self.assertEqual(payload.get("mode"), "supervised")


if __name__ == "__main__":
    unittest.main()
