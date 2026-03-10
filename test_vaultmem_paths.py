import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openclaw_companion.paths import resolve_openclaw_paths


class VaultmemPathResolutionTests(unittest.TestCase):
    def test_env_resolution_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            config = state / "custom-openclaw.json"
            with patch.dict(
                os.environ,
                {
                    "OPENCLAW_STATE_DIR": str(state),
                    "OPENCLAW_CONFIG_PATH": str(config),
                },
                clear=False,
            ):
                resolved = resolve_openclaw_paths()
            self.assertEqual(resolved.state_dir, state)
            self.assertEqual(resolved.config_path, config)
            self.assertEqual(resolved.memory_link, state / "memory")
            self.assertEqual(resolved.workspace_memory, state / "workspace" / "memory")

    def test_explicit_paths_override_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_state = Path(tmp) / "env-state"
            explicit_state = Path(tmp) / "explicit-state"
            explicit_config = Path(tmp) / "config.json"
            explicit_memory = Path(tmp) / "memory-link"
            explicit_workspace = Path(tmp) / "workspace-memory"
            with patch.dict(os.environ, {"OPENCLAW_STATE_DIR": str(env_state)}, clear=False):
                resolved = resolve_openclaw_paths(
                    explicit_state_dir=explicit_state,
                    explicit_config_path=explicit_config,
                    explicit_memory_link=explicit_memory,
                    explicit_workspace_memory=explicit_workspace,
                )
            self.assertEqual(resolved.state_dir, explicit_state)
            self.assertEqual(resolved.config_path, explicit_config)
            self.assertEqual(resolved.memory_link, explicit_memory)
            self.assertEqual(resolved.workspace_memory, explicit_workspace)

    def test_paths_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vaultmem space ") as tmp:
            state = Path(tmp) / "openclaw state"
            with patch.dict(os.environ, {"OPENCLAW_STATE_DIR": str(state)}, clear=False):
                resolved = resolve_openclaw_paths()
            self.assertIn(" ", str(resolved.state_dir))
            self.assertEqual(resolved.memory_link, state / "memory")


if __name__ == "__main__":
    unittest.main()
