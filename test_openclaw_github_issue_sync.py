import json
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, cwd=str(PROJECT_ROOT))


class OpenClawGithubIssueSyncTests(unittest.TestCase):
    def test_sync_creates_ready_tasks_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            issues_file = root / "issues.json"
            issues_file.write_text(
                json.dumps(
                    [
                        {
                            "number": 101,
                            "title": "Fix crash on login",
                            "body": "App crashes after submitting credentials.",
                            "url": "https://github.com/acme/app/issues/101",
                            "labels": [{"name": "bug"}, {"name": "p1"}],
                            "assignees": [{"login": "main"}],
                            "milestone": {},
                        },
                        {
                            "number": 102,
                            "title": "Add settings export",
                            "body": "Users need export to JSON.",
                            "url": "https://github.com/acme/app/issues/102",
                            "labels": [{"name": "feature"}, {"name": "impact:4"}],
                            "assignees": [],
                            "milestone": {},
                        },
                    ],
                    indent=2,
                )
            )

            cmd = [
                "python3",
                "openclaw_companion/scripts/openclaw_github_issue_sync.py",
                "--repo",
                "acme/app",
                "--vault-root",
                str(vault),
                "--issues-file",
                str(issues_file),
                "--json",
            ]
            first = _run(cmd)
            self.assertEqual(first.returncode, 0, msg=first.stderr or first.stdout)
            first_payload = json.loads(first.stdout)
            self.assertEqual(first_payload["created"], 2)
            self.assertEqual(first_payload["moved_ready"], 2)

            second = _run(cmd)
            self.assertEqual(second.returncode, 0, msg=second.stderr or second.stdout)
            second_payload = json.loads(second.stdout)
            self.assertEqual(second_payload["created"], 0)
            self.assertGreaterEqual(second_payload["updated"], 2)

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
            self.assertEqual(len(items), 2)
            self.assertTrue(all(str(item.get("status")) == "ready" for item in items))


if __name__ == "__main__":
    unittest.main()
