import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, cwd=str(PROJECT_ROOT))


class OpenClawDebugPacketTests(unittest.TestCase):
    def test_packet_collects_command_and_redacts_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            out_dir = root / "reports"
            repo_root.mkdir(parents=True)
            extra = root / "extra.log"
            extra.write_text("password=supersecret\nFlutterError: bad state\n", encoding="utf-8")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_debug_packet.py",
                    "--platform",
                    "web",
                    "--agent",
                    "codex",
                    "--issue",
                    "auth regression",
                    "--repo-root",
                    str(repo_root),
                    "--out-dir",
                    str(out_dir),
                    "--command",
                    "echo 'api_key=abc123'; echo 'Exception: boom' 1>&2",
                    "--artifact",
                    str(extra),
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)

            self.assertEqual(payload["request"]["agent"], "codex")
            self.assertGreaterEqual(payload["diagnostics"]["command_failure_count"], 0)
            self.assertTrue(payload["diagnostics"]["key_error_lines"])  # includes exception/fluttererror lines

            cmd0 = payload["commands"][0]
            stdout_path = Path(cmd0["stdout_path"])
            stderr_path = Path(cmd0["stderr_path"])
            self.assertTrue(stdout_path.exists())
            self.assertTrue(stderr_path.exists())
            self.assertNotIn("abc123", stdout_path.read_text(encoding="utf-8"))
            self.assertIn("[REDACTED]", stdout_path.read_text(encoding="utf-8"))

            copied = payload["artifacts"]["extra_artifacts"][0]
            copied_path = Path(copied["dest"])
            self.assertTrue(copied_path.exists())
            copied_text = copied_path.read_text(encoding="utf-8")
            self.assertNotIn("supersecret", copied_text)
            self.assertIn("[REDACTED]", copied_text)

    def test_web_artifact_dir_ingestion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "reports"
            web_dir = root / "web"
            web_dir.mkdir(parents=True)
            (web_dir / "screenshot.png").write_bytes(b"PNG")
            (web_dir / "snapshot.json").write_text('{"state":"ok"}\n', encoding="utf-8")
            (web_dir / "errors.json").write_text('{"errors": []}\n', encoding="utf-8")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_debug_packet.py",
                    "--platform",
                    "web",
                    "--agent",
                    "openclaw",
                    "--issue",
                    "ui bug",
                    "--repo-root",
                    str(root),
                    "--out-dir",
                    str(out_dir),
                    "--web-artifact-dir",
                    str(web_dir),
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            web = payload["collectors"]["web"]
            self.assertEqual(web["status"], "ok")
            copied_files = {Path(item["dest"]).name for item in web["copied"] if item["status"] == "copied"}
            self.assertIn("screenshot.png", copied_files)
            self.assertIn("snapshot.json", copied_files)
            self.assertIn("errors.json", copied_files)

    def test_android_logcat_file_is_ingested_when_adb_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "reports"
            logcat = root / "logcat.txt"
            logcat.write_text("E/Flutter: Exception in widget tree\n", encoding="utf-8")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_debug_packet.py",
                    "--platform",
                    "android",
                    "--agent",
                    "claude",
                    "--issue",
                    "android crash",
                    "--repo-root",
                    str(root),
                    "--out-dir",
                    str(out_dir),
                    "--android-logcat-file",
                    str(logcat),
                    "--skip-adb-capture",
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            android = payload["collectors"]["android"]
            self.assertEqual(android["status"], "partial")
            copied = android["copied"]
            self.assertTrue(copied)
            copied_path = Path(copied[0]["dest"])
            self.assertTrue(copied_path.exists())

    def test_retention_prunes_old_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "reports"
            out_dir.mkdir(parents=True)
            stale = out_dir / "run-19990101T000000Z-old"
            stale.mkdir(parents=True)
            stale_file = stale / "packet.json"
            stale_file.write_text("{}\n", encoding="utf-8")
            old_ts = 946684800  # 2000-01-01 UTC
            os.utime(stale, (old_ts, old_ts))
            os.utime(stale_file, (old_ts, old_ts))

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_debug_packet.py",
                    "--platform",
                    "web",
                    "--agent",
                    "openclaw",
                    "--issue",
                    "retention test",
                    "--repo-root",
                    str(root),
                    "--out-dir",
                    str(out_dir),
                    "--retention-days",
                    "7",
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            deleted = payload["artifacts"]["retention_deleted"]
            self.assertIn(str(stale), deleted)
            self.assertFalse(stale.exists())


if __name__ == "__main__":
    unittest.main()
