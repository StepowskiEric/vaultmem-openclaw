import json
import subprocess
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, cwd=str(PROJECT_ROOT))


class OpenClawAutopilotContractTests(unittest.TestCase):
    def test_autonomous_memory_stage_requires_router_write_tools(self) -> None:
        proc = _run(
            [
                "python3",
                "openclaw_companion/scripts/openclaw_autopilot.py",
                "contract",
                "--mode",
                "autonomous",
                "--json",
            ]
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        payload = json.loads(proc.stdout)
        memory_stage = payload["contract"]["stage_gates"]["memory"]
        self.assertIn("vault_tool_router", memory_stage)
        self.assertIn("no raw file Edit", memory_stage)

    def test_supervised_memory_stage_requires_router_write_tools(self) -> None:
        proc = _run(
            [
                "python3",
                "openclaw_companion/scripts/openclaw_autopilot.py",
                "contract",
                "--mode",
                "supervised",
                "--json",
            ]
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        payload = json.loads(proc.stdout)
        memory_stage = payload["contract"]["stage_gates"]["memory"]
        self.assertIn("vault_tool_router", memory_stage)
        self.assertIn("no raw file Edit", memory_stage)


if __name__ == "__main__":
    unittest.main()
