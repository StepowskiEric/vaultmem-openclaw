import json
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, cwd=str(PROJECT_ROOT))


class OpenClawTaskQueueTests(unittest.TestCase):
    def test_next_prefers_overdue_high_impact_ready_task(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            init_proc = _run(["python3", "openclaw_companion/scripts/openclaw_task_queue.py", "--vault-root", str(vault), "--json", "init"])
            self.assertEqual(init_proc.returncode, 0, msg=init_proc.stderr or init_proc.stdout)

            low_proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "add",
                    "--title",
                    "Routine docs cleanup",
                    "--description",
                    "cleanup",
                    "--priority",
                    "p1",
                    "--impact",
                    "2",
                ]
            )
            self.assertEqual(low_proc.returncode, 0, msg=low_proc.stderr or low_proc.stdout)
            low_id = json.loads(low_proc.stdout)["task"]["id"]

            high_proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "add",
                    "--title",
                    "Fix outage",
                    "--description",
                    "critical bug fix",
                    "--priority",
                    "p1",
                    "--impact",
                    "5",
                    "--due-at",
                    "2000-01-01T00:00:00Z",
                ]
            )
            self.assertEqual(high_proc.returncode, 0, msg=high_proc.stderr or high_proc.stdout)
            high_id = json.loads(high_proc.stdout)["task"]["id"]

            for task_id in (low_id, high_id):
                mv = _run(
                    [
                        "python3",
                        "openclaw_companion/scripts/openclaw_task_queue.py",
                        "--vault-root",
                        str(vault),
                        "--json",
                        "move",
                        "--id",
                        task_id,
                        "--to-status",
                        "ready",
                    ]
                )
                self.assertEqual(mv.returncode, 0, msg=mv.stderr or mv.stdout)

            nxt = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "next",
                ]
            )
            self.assertEqual(nxt.returncode, 0, msg=nxt.stderr or nxt.stdout)
            payload = json.loads(nxt.stdout)
            self.assertEqual(payload["task"]["id"], high_id)
            self.assertEqual(payload["selection"]["due_status"], "overdue")

    def test_bug_task_requires_debug_packet_artifact_on_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            init_proc = _run(["python3", "openclaw_companion/scripts/openclaw_task_queue.py", "--vault-root", str(vault), "--json", "init"])
            self.assertEqual(init_proc.returncode, 0, msg=init_proc.stderr or init_proc.stdout)

            add_proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "add",
                    "--title",
                    "Fix login crash",
                    "--description",
                    "auth failure",
                    "--priority",
                    "p1",
                    "--work-type",
                    "bug",
                ]
            )
            self.assertEqual(add_proc.returncode, 0, msg=add_proc.stderr or add_proc.stdout)
            task_id = json.loads(add_proc.stdout)["task"]["id"]

            for status in ("ready", "in_progress"):
                mv = _run(
                    [
                        "python3",
                        "openclaw_companion/scripts/openclaw_task_queue.py",
                        "--vault-root",
                        str(vault),
                        "--json",
                        "move",
                        "--id",
                        task_id,
                        "--to-status",
                        status,
                    ]
                )
                self.assertEqual(mv.returncode, 0, msg=mv.stderr or mv.stdout)

            review = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "move",
                    "--id",
                    task_id,
                    "--to-status",
                    "review",
                    "--artifact",
                    "/tmp/screenshot.png",
                ]
            )
            self.assertEqual(review.returncode, 2)
            payload = json.loads(review.stdout)
            self.assertIn("E_DEBUG_PACKET_REQUIRED", payload.get("error", ""))

    def test_bug_task_can_move_with_debug_packet_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            _run(["python3", "openclaw_companion/scripts/openclaw_task_queue.py", "--vault-root", str(vault), "--json", "init"])
            add_proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "add",
                    "--title",
                    "Regression on payments",
                    "--description",
                    "broken flow",
                    "--priority",
                    "p1",
                    "--work-type",
                    "bug",
                ]
            )
            task_id = json.loads(add_proc.stdout)["task"]["id"]

            _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "move",
                    "--id",
                    task_id,
                    "--to-status",
                    "ready",
                ]
            )
            _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "move",
                    "--id",
                    task_id,
                    "--to-status",
                    "in_progress",
                ]
            )

            review = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "move",
                    "--id",
                    task_id,
                    "--to-status",
                    "review",
                    "--artifact",
                    "/tmp/debug_packets_v1/run-abc/packet.json",
                    "--artifact",
                    "/tmp/screenshot.png",
                ]
            )
            self.assertEqual(review.returncode, 0, msg=review.stderr or review.stdout)

    def test_non_bug_task_still_only_needs_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / "vault"
            _run(["python3", "openclaw_companion/scripts/openclaw_task_queue.py", "--vault-root", str(vault), "--json", "init"])
            add_proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "add",
                    "--title",
                    "Build leaderboard",
                    "--description",
                    "new reporting feature",
                    "--priority",
                    "p2",
                    "--work-type",
                    "feature",
                ]
            )
            task_id = json.loads(add_proc.stdout)["task"]["id"]

            _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "move",
                    "--id",
                    task_id,
                    "--to-status",
                    "ready",
                ]
            )
            _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "move",
                    "--id",
                    task_id,
                    "--to-status",
                    "in_progress",
                ]
            )

            review = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "move",
                    "--id",
                    task_id,
                    "--to-status",
                    "review",
                    "--artifact",
                    "/tmp/test-report.txt",
                ]
            )
            self.assertEqual(review.returncode, 0, msg=review.stderr or review.stdout)


if __name__ == "__main__":
    unittest.main()
