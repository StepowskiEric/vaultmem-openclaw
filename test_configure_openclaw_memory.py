import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
CONFIG_SCRIPT = PROJECT_ROOT / "openclaw_companion" / "configure_openclaw_memory.py"


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True)


class ConfigureOpenClawMemoryTests(unittest.TestCase):
    def _write_json(self, path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def test_apply_updates_config_and_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            config = root / ".openclaw" / "openclaw.json"
            memory_link = root / ".openclaw" / "memory"
            workspace_memory = root / ".openclaw" / "workspace" / "memory"
            old_target = root / "old_vault"

            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)
            old_target.mkdir(parents=True)
            workspace_memory.parent.mkdir(parents=True, exist_ok=True)
            workspace_memory.symlink_to(old_target)

            self._write_json(
                config,
                {
                    "agents": {
                        "defaults": {
                            "memorySearch": {
                                "enabled": True,
                                "sources": ["memory", "sessions"],
                                "extraPaths": [str(old_target)],
                                "experimental": {"sessionMemory": True},
                            }
                        }
                    }
                },
            )

            proc = _run(
                [
                    sys.executable,
                    str(CONFIG_SCRIPT),
                    "--vault-root",
                    str(vault),
                    "--openclaw-config",
                    str(config),
                    "--memory-link",
                    str(memory_link),
                    "--workspace-memory",
                    str(workspace_memory),
                    "--apply",
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}")
            report = json.loads(proc.stdout)
            self.assertTrue(report["config_changed"])
            self.assertTrue(Path(report["config_backup"]).exists())

            updated = json.loads(config.read_text(encoding="utf-8"))
            mem = updated["agents"]["defaults"]["memorySearch"]
            self.assertEqual(mem["sources"], ["memory"])
            self.assertEqual(mem["experimental"]["sessionMemory"], False)
            self.assertEqual(
                mem["extraPaths"],
                [str((vault / "Knowledge_Base").resolve()), str((vault / "Entities").resolve())],
            )

            self.assertTrue(memory_link.is_symlink())
            self.assertEqual(os.readlink(memory_link), str(vault.resolve()))
            self.assertTrue(workspace_memory.exists())
            self.assertTrue(workspace_memory.is_dir())
            self.assertFalse(workspace_memory.is_symlink())
            rollback = list(workspace_memory.parent.glob("memory.rollback.*"))
            self.assertGreaterEqual(len(rollback), 1)

    def test_dry_run_does_not_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            config = root / ".openclaw" / "openclaw.json"
            memory_link = root / ".openclaw" / "memory"
            workspace_memory = root / ".openclaw" / "workspace" / "memory"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)
            self._write_json(config, {"agents": {"defaults": {"memorySearch": {}}}})

            proc = _run(
                [
                    sys.executable,
                    str(CONFIG_SCRIPT),
                    "--vault-root",
                    str(vault),
                    "--openclaw-config",
                    str(config),
                    "--memory-link",
                    str(memory_link),
                    "--workspace-memory",
                    str(workspace_memory),
                ]
            )
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}")
            report = json.loads(proc.stdout)
            self.assertFalse("config_backup" in report)
            self.assertFalse(memory_link.exists())
            self.assertFalse(workspace_memory.exists())


if __name__ == "__main__":
    unittest.main()
