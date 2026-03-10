import json
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
COMPANION_ROOT = PROJECT_ROOT / "openclaw_companion"


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        text=True,
        capture_output=True,
        cwd=str(PROJECT_ROOT),
    )


class OpenClawOrchestratorTickTests(unittest.TestCase):
    def _set_mode(self, state_path: Path, mode: str) -> None:
        proc = _run(
            [
                "python3",
                "openclaw_companion/scripts/openclaw_autopilot.py",
                "--state-path",
                str(state_path),
                "set",
                "--mode",
                mode,
                "--json",
            ]
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)

    def _add_ready_task(self, vault_root: Path, *, title: str = "Task") -> str:
        init_proc = _run(["python3", "openclaw_companion/scripts/openclaw_task_queue.py", "--vault-root", str(vault_root), "--json", "init"])
        self.assertEqual(init_proc.returncode, 0, msg=init_proc.stderr or init_proc.stdout)
        add_proc = _run(
            [
                "python3",
                "openclaw_companion/scripts/openclaw_task_queue.py",
                "--vault-root",
                str(vault_root),
                "--json",
                "add",
                "--title",
                title,
                "--description",
                "desc",
                "--priority",
                "p1",
            ]
        )
        self.assertEqual(add_proc.returncode, 0, msg=add_proc.stderr or add_proc.stdout)
        task_id = json.loads(add_proc.stdout)["task"]["id"]
        move_proc = _run(
            [
                "python3",
                "openclaw_companion/scripts/openclaw_task_queue.py",
                "--vault-root",
                str(vault_root),
                "--json",
                "move",
                "--id",
                task_id,
                "--to-status",
                "ready",
            ]
        )
        self.assertEqual(move_proc.returncode, 0, msg=move_proc.stderr or move_proc.stdout)
        return task_id

    def test_noop_when_mode_not_autonomous(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            state = root / "autopilot.json"
            (vault / "_System").mkdir(parents=True)
            self._set_mode(state, "supervised")
            self._add_ready_task(vault)

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_orchestrator_tick.py",
                    "--repo-root",
                    str(COMPANION_ROOT),
                    "--vault-root",
                    str(vault),
                    "--state-path",
                    str(state),
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["action"], "no_op")
            self.assertEqual(payload["reason"], "mode_not_autonomous")

    def test_packet_created_for_ready_task_in_autonomous_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            state = root / "autopilot.json"
            (vault / "_System").mkdir(parents=True)
            self._set_mode(state, "autonomous")
            task_id = self._add_ready_task(vault, title="Ship feature")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_orchestrator_tick.py",
                    "--repo-root",
                    str(COMPANION_ROOT),
                    "--vault-root",
                    str(vault),
                    "--state-path",
                    str(state),
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["action"], "packet_created")
            self.assertEqual(payload["task_id"], task_id)
            self.assertTrue(Path(payload["packet_path"]).exists())
            self.assertTrue(Path(payload["prompt_path"]).exists())
            self.assertTrue((vault / "_System" / "orchestrator_packets" / "latest.json").exists())
            self.assertTrue((vault / "_System" / "orchestrator_packets" / "latest.md").exists())
            prompt_text = Path(payload["prompt_path"]).read_text(encoding="utf-8")
            self.assertIn("Do NOT use raw file Edit/replace on canonical notes.", prompt_text)
            self.assertIn('"tool":"append_to_section"', prompt_text)
            self.assertIn("Audit evidence path to report after write:", prompt_text)

    def test_dispatch_failure_requeues_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            state = root / "autopilot.json"
            (vault / "_System").mkdir(parents=True)
            self._set_mode(state, "autonomous")
            task_id = self._add_ready_task(vault, title="Requeue me")

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_orchestrator_tick.py",
                    "--repo-root",
                    str(COMPANION_ROOT),
                    "--vault-root",
                    str(vault),
                    "--state-path",
                    str(state),
                    "--execute-cmd",
                    "exit 9",
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["action"], "dispatch_failed_requeued")
            self.assertIn("requeue", payload)

            listed = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_task_queue.py",
                    "--vault-root",
                    str(vault),
                    "--json",
                    "list",
                ]
            )
            self.assertEqual(listed.returncode, 0, msg=listed.stderr or listed.stdout)
            items = json.loads(listed.stdout)["items"]
            current = next(item for item in items if item["id"] == task_id)
            self.assertEqual(current["status"], "ready")

    def test_github_sync_populates_queue_before_claim(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            state = root / "autopilot.json"
            issues = root / "issues.json"
            (vault / "_System").mkdir(parents=True)
            self._set_mode(state, "autonomous")
            issues.write_text(
                json.dumps(
                    [
                        {
                            "number": 7,
                            "title": "Implement GH sync path",
                            "body": "Need GitHub issue ingestion",
                            "url": "https://github.com/acme/app/issues/7",
                            "labels": [{"name": "feature"}, {"name": "p1"}],
                            "assignees": [],
                            "milestone": {},
                        }
                    ],
                    indent=2,
                )
            )

            proc = _run(
                [
                    "python3",
                    "openclaw_companion/scripts/openclaw_orchestrator_tick.py",
                    "--repo-root",
                    str(COMPANION_ROOT),
                    "--vault-root",
                    str(vault),
                    "--state-path",
                    str(state),
                    "--github-repo",
                    "acme/app",
                    "--github-issues-file",
                    str(issues),
                    "--json",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["action"], "packet_created")
            self.assertIn("github_sync", payload)
            self.assertTrue(payload["github_sync"].get("ok"))
            self.assertIn("[GH #7]", payload["task_title"])


if __name__ == "__main__":
    unittest.main()
