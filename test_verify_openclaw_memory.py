import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
VERIFY_SCRIPT = PROJECT_ROOT / "openclaw_companion" / "verify_openclaw_memory.py"


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True)


class VerifyOpenClawMemoryTests(unittest.TestCase):
    def _write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _base_status(self, vault: Path) -> dict:
        return {
            "backend": "builtin",
            "sources": ["memory"],
            "extraPaths": [
                str((vault / "Knowledge_Base").resolve()),
                str((vault / "Entities").resolve()),
            ],
            "sourceCounts": [{"source": "memory", "files": 2, "chunks": 4}],
        }

    def _status_payload(self, status: dict, *, agent_id: str = "main") -> list[dict]:
        return [{"agentId": agent_id, "status": status, "scan": {"sources": [], "totalFiles": 0, "issues": []}}]

    def _search_payload(self, vault: Path) -> dict:
        return {
            "results": [
                {"path": str((vault / "Knowledge_Base" / "Alpha.md").resolve())},
                {"path": str((vault / "Entities" / "Service.md").resolve())},
            ]
        }

    def _run_verify(
        self,
        *,
        vault: Path,
        status_path: Path,
        search_path: Path | None = None,
        config_path: Path | None = None,
        session_check_mode: str | None = None,
        suppress_missing_session_warning: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        cmd = [
            sys.executable,
            str(VERIFY_SCRIPT),
            "--vault-root",
            str(vault),
            "--status-json",
            str(status_path),
        ]
        if search_path is not None:
            cmd.extend(["--search-json", str(search_path)])
        if config_path is not None:
            cmd.extend(["--openclaw-config", str(config_path)])
        if session_check_mode is not None:
            cmd.extend(["--session-check-mode", session_check_mode])
        if suppress_missing_session_warning:
            cmd.append("--suppress-missing-session-warning")
        return _run(cmd)

    def test_passes_for_canonical_status_and_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)
            status = self._base_status(vault)
            status["experimental"] = {"sessionMemory": False}

            status_path = root / "status.json"
            search_path = root / "search.json"
            self._write_json(status_path, self._status_payload(status))
            self._write_json(search_path, self._search_payload(vault))

            proc = self._run_verify(vault=vault, status_path=status_path, search_path=search_path)
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            self.assertEqual(report["summary"]["failed"], 0)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "pass")
            self.assertEqual(session["details"]["source"], "status")

    def test_fails_when_status_sources_include_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status["sources"] = ["memory", "sessions"]
            status["experimental"] = {"sessionMemory": False}
            status_path = root / "status.json"
            self._write_json(status_path, self._status_payload(status))

            proc = self._run_verify(vault=vault, status_path=status_path)
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            failed_ids = {check["id"] for check in report["checks"] if check["status"] == "fail"}
            self.assertIn("C_STATUS_SOURCES", failed_ids)
            self.assertIn("C_STATUS_SESSION_MEMORY", failed_ids)

    def test_fails_when_source_counts_indicate_sessions_indexed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status["sourceCounts"] = [
                {"source": "memory", "files": 2, "chunks": 4},
                {"source": "sessions", "files": 1, "chunks": 3},
            ]
            status_path = root / "status.json"
            self._write_json(status_path, self._status_payload(status))

            proc = self._run_verify(vault=vault, status_path=status_path)
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "fail")
            self.assertIn("sourceCounts", session["message"])

    def test_qmd_config_fallback_passes_when_runtime_omits_extra_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = {
                "backend": "qmd",
                "sources": ["memory"],
                "sourceCounts": [{"source": "memory", "files": 8, "chunks": 8}],
            }
            status_path = root / "status.json"
            config_path = root / "openclaw.json"
            self._write_json(status_path, self._status_payload(status))
            self._write_json(
                config_path,
                {
                    "memory": {
                        "backend": "qmd",
                        "qmd": {
                            "includeDefaultMemory": False,
                            "paths": [
                                {"path": str((vault / "Knowledge_Base").resolve()), "name": "canonical-kb"},
                                {"path": str((vault / "Entities").resolve()), "name": "canonical-entities"},
                            ],
                        },
                    },
                    "agents": {"defaults": {"memorySearch": {"experimental": {"sessionMemory": False}}}},
                },
            )

            proc = self._run_verify(vault=vault, status_path=status_path, config_path=config_path)
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            extra_paths = next(check for check in report["checks"] if check["id"] == "C_STATUS_EXTRA_PATHS")
            self.assertEqual(extra_paths["status"], "pass")
            self.assertEqual(extra_paths["details"]["source"], "config_fallback_qmd_paths")

    def test_runtime_session_false_wins_over_config_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status["experimental"] = {"sessionMemory": False}
            status_path = root / "status.json"
            config_path = root / "openclaw.json"

            self._write_json(status_path, self._status_payload(status))
            self._write_json(
                config_path,
                {
                    "agents": {
                        "defaults": {"memorySearch": {"experimental": {"sessionMemory": True}}},
                        "entries": {"main": {"memorySearch": {"experimental": {"sessionMemory": True}}}},
                    }
                },
            )

            proc = self._run_verify(vault=vault, status_path=status_path, config_path=config_path)
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "pass")
            self.assertEqual(session["details"]["source"], "status")

    def test_runtime_session_true_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status["experimental"] = {"sessionMemory": True}
            status_path = root / "status.json"
            self._write_json(status_path, self._status_payload(status))

            proc = self._run_verify(vault=vault, status_path=status_path)
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "fail")
            self.assertEqual(session["details"]["source"], "status")

    def test_fallback_warn_passes_with_config_false_and_adds_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status_path = root / "status.json"
            config_path = root / "openclaw.json"

            self._write_json(status_path, self._status_payload(status))
            self._write_json(
                config_path,
                {"agents": {"defaults": {"memorySearch": {"experimental": {"sessionMemory": False}}}}},
            )

            proc = self._run_verify(vault=vault, status_path=status_path, config_path=config_path)
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            warning = next(check for check in report["checks"] if check["id"] == "W_STATUS_SESSION_MEMORY_MISSING")
            self.assertEqual(session["status"], "pass")
            self.assertIn(session["details"]["source"], {"config_fallback", "mixed"})
            self.assertEqual(warning["status"], "warn")

    def test_fallback_warn_fails_when_config_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status_path = root / "status.json"
            config_path = root / "openclaw.json"
            self._write_json(status_path, self._status_payload(status))
            self._write_json(
                config_path,
                {"agents": {"defaults": {"memorySearch": {"experimental": {"sessionMemory": True}}}}},
            )

            proc = self._run_verify(vault=vault, status_path=status_path, config_path=config_path)
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "fail")
            self.assertEqual(session["details"]["source"], "config_fallback")

    def test_fallback_warn_fails_when_config_unresolved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status_path = root / "status.json"
            config_path = root / "openclaw.json"
            self._write_json(status_path, self._status_payload(status))
            self._write_json(config_path, {"agents": {"defaults": {"memorySearch": {}}}})

            proc = self._run_verify(vault=vault, status_path=status_path, config_path=config_path)
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "fail")
            self.assertEqual(session["details"]["source"], "config_fallback")

    def test_suppress_missing_session_warning_moves_signal_to_info_details(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status_path = root / "status.json"
            config_path = root / "openclaw.json"
            self._write_json(status_path, self._status_payload(status))
            self._write_json(
                config_path,
                {"agents": {"defaults": {"memorySearch": {"experimental": {"sessionMemory": False}}}}},
            )

            proc = self._run_verify(
                vault=vault,
                status_path=status_path,
                config_path=config_path,
                suppress_missing_session_warning=True,
            )
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "pass")
            self.assertIn("runtime_field_omission_info", session["details"])
            omission = session["details"]["runtime_field_omission_info"]
            self.assertEqual(omission["missing_agents"], ["main"])
            self.assertEqual(omission["openclaw_config"], str(config_path))
            ids = {check["id"] for check in report["checks"]}
            self.assertNotIn("W_STATUS_SESSION_MEMORY_MISSING", ids)

    def test_suppress_missing_session_warning_does_not_mask_config_true_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status_path = root / "status.json"
            config_path = root / "openclaw.json"
            self._write_json(status_path, self._status_payload(status))
            self._write_json(
                config_path,
                {"agents": {"defaults": {"memorySearch": {"experimental": {"sessionMemory": True}}}}},
            )

            proc = self._run_verify(
                vault=vault,
                status_path=status_path,
                config_path=config_path,
                suppress_missing_session_warning=True,
            )
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "fail")
            self.assertEqual(session["details"]["source"], "config_fallback")

    def test_strict_status_fails_when_runtime_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status_path = root / "status.json"
            self._write_json(status_path, self._status_payload(status))

            proc = self._run_verify(vault=vault, status_path=status_path, session_check_mode="strict_status")
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "fail")

    def test_disabled_mode_warns_instead_of_failing_session_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status = self._base_status(vault)
            status_path = root / "status.json"
            self._write_json(status_path, self._status_payload(status))

            proc = self._run_verify(vault=vault, status_path=status_path, session_check_mode="disabled")
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            session = next(check for check in report["checks"] if check["id"] == "C_STATUS_SESSION_MEMORY")
            self.assertEqual(session["status"], "warn")

    def test_fails_when_search_includes_archive_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)
            status = self._base_status(vault)
            status["experimental"] = {"sessionMemory": False}

            status_path = root / "status.json"
            search_path = root / "search.json"
            self._write_json(status_path, self._status_payload(status))
            self._write_json(
                search_path,
                {"results": [{"path": str((vault / "Archives" / "Legacy.md").resolve())}]},
            )

            proc = self._run_verify(vault=vault, status_path=status_path, search_path=search_path)
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            failed_ids = {check["id"] for check in report["checks"] if check["status"] == "fail"}
            self.assertIn("C_SEARCH_CANONICAL_BOUNDARY", failed_ids)

    def test_passes_search_boundary_when_search_results_are_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)
            status = self._base_status(vault)
            status["experimental"] = {"sessionMemory": False}

            status_path = root / "status.json"
            search_path = root / "search.json"
            self._write_json(status_path, self._status_payload(status))
            self._write_json(search_path, {"results": []})

            proc = self._run_verify(vault=vault, status_path=status_path, search_path=search_path)
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            boundary = next(check for check in report["checks"] if check["id"] == "C_SEARCH_CANONICAL_BOUNDARY")
            self.assertEqual(boundary["status"], "pass")
            self.assertEqual(boundary["details"]["result_count"], 0)

    def test_status_shape_drift_is_failed_check_not_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)

            status_path = root / "status.json"
            self._write_json(status_path, [{"unexpected": "shape"}])

            proc = self._run_verify(vault=vault, status_path=status_path)
            self.assertEqual(proc.returncode, 1, msg=f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
            report = json.loads(proc.stdout)
            shape = next(check for check in report["checks"] if check["id"] == "C_STATUS_SHAPE")
            self.assertEqual(shape["status"], "fail")

    def test_config_adapter_supports_entries_list_and_direct_agent_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            (vault / "Knowledge_Base").mkdir(parents=True)
            (vault / "Entities").mkdir(parents=True)
            status = self._base_status(vault)
            status_path = root / "status.json"
            self._write_json(status_path, self._status_payload(status, agent_id="main"))

            # list adapter
            config_list = root / "openclaw-list.json"
            self._write_json(
                config_list,
                {
                    "agents": {
                        "list": [{"id": "main", "memorySearch": {"experimental": {"sessionMemory": False}}}],
                        "defaults": {"memorySearch": {"experimental": {"sessionMemory": True}}},
                    }
                },
            )
            proc_list = self._run_verify(vault=vault, status_path=status_path, config_path=config_list)
            self.assertEqual(proc_list.returncode, 0, msg=f"stderr:\n{proc_list.stderr}\nstdout:\n{proc_list.stdout}")

            # entries adapter
            config_entries = root / "openclaw-entries.json"
            self._write_json(
                config_entries,
                {
                    "agents": {
                        "entries": {"main": {"memorySearch": {"experimental": {"sessionMemory": False}}}},
                        "defaults": {"memorySearch": {"experimental": {"sessionMemory": True}}},
                    }
                },
            )
            proc_entries = self._run_verify(vault=vault, status_path=status_path, config_path=config_entries)
            self.assertEqual(
                proc_entries.returncode,
                0,
                msg=f"stderr:\n{proc_entries.stderr}\nstdout:\n{proc_entries.stdout}",
            )

            # direct agent map adapter
            config_direct = root / "openclaw-direct.json"
            self._write_json(
                config_direct,
                {
                    "agents": {
                        "main": {"memorySearch": {"experimental": {"sessionMemory": False}}},
                        "defaults": {"memorySearch": {"experimental": {"sessionMemory": True}}},
                    }
                },
            )
            proc_direct = self._run_verify(vault=vault, status_path=status_path, config_path=config_direct)
            self.assertEqual(proc_direct.returncode, 0, msg=f"stderr:\n{proc_direct.stderr}\nstdout:\n{proc_direct.stdout}")


if __name__ == "__main__":
    unittest.main()
