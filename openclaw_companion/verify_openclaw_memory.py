#!/usr/bin/env python3
"""Verify OpenClaw memory status/search outputs against canonical-only contract."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MISSING = object()


def _find_values(payload: Any, key: str) -> list[Any]:
    matches: list[Any] = []
    if isinstance(payload, dict):
        for k, value in payload.items():
            if k == key:
                matches.append(value)
            matches.extend(_find_values(value, key))
    elif isinstance(payload, list):
        for item in payload:
            matches.extend(_find_values(item, key))
    return matches


def _collect_paths(payload: Any) -> list[str]:
    keys = {"path", "source_path", "sourcePath", "file_path", "filePath", "note_path", "notePath"}
    matches: list[str] = []
    if isinstance(payload, dict):
        for k, value in payload.items():
            if k in keys and isinstance(value, str):
                matches.append(value)
            matches.extend(_collect_paths(value))
    elif isinstance(payload, list):
        for item in payload:
            matches.extend(_collect_paths(item))
    return matches


def _normalize_path(path: str) -> str:
    return path.replace("\\", "/").strip()


def _is_canonical_path(path: str) -> bool:
    normalized = _normalize_path(path)
    return (
        normalized.startswith("Knowledge_Base/")
        or normalized.startswith("Entities/")
        or "/Knowledge_Base/" in normalized
        or "/Entities/" in normalized
    )


def _is_blocked_path(path: str) -> bool:
    normalized = _normalize_path(path)
    blocked_markers = [
        "Archives/",
        "Workspace/",
        "Templates/",
        "_System/",
        "sessions/",
    ]
    for marker in blocked_markers:
        if normalized.startswith(marker) or f"/{marker}" in normalized:
            return True
    return normalized.endswith(".jsonl")


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_get(payload: Any, path: list[str]) -> Any:
    cursor = payload
    for key in path:
        if not isinstance(cursor, dict):
            return MISSING
        if key not in cursor:
            return MISSING
        cursor = cursor[key]
    return cursor


def _add_check(
    checks: list[dict[str, Any]],
    *,
    check_id: str,
    status: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> None:
    entry: dict[str, Any] = {"id": check_id, "status": status, "message": message}
    if details is not None:
        entry["details"] = details
    checks.append(entry)


def _looks_like_status_object(payload: dict[str, Any]) -> bool:
    expected_keys = {"sources", "extraPaths", "sourceCounts", "backend", "workspaceDir", "dbPath", "files", "chunks"}
    return any(key in payload for key in expected_keys)


def _iter_status_agents(payload: Any) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []

    if isinstance(payload, list):
        for idx, item in enumerate(payload):
            if not isinstance(item, dict):
                continue
            agent_id = item.get("agentId")
            if not isinstance(agent_id, str) or not agent_id.strip():
                agent_id = f"unknown-{idx + 1}"
            status_obj = item.get("status") if isinstance(item.get("status"), dict) else None
            if status_obj is None and _looks_like_status_object(item):
                status_obj = item
            if isinstance(status_obj, dict):
                records.append({"agent_id": agent_id, "status": status_obj})
    elif isinstance(payload, dict):
        agent_id = payload.get("agentId")
        if not isinstance(agent_id, str) or not agent_id.strip():
            agent_id = "unknown-1"
        status_obj = payload.get("status") if isinstance(payload.get("status"), dict) else None
        if status_obj is None and _looks_like_status_object(payload):
            status_obj = payload
        if isinstance(status_obj, dict):
            records.append({"agent_id": agent_id, "status": status_obj})

    return records


def _extract_sources(status_obj: dict[str, Any]) -> list[str] | None:
    candidates = [
        _safe_get(status_obj, ["sources"]),
        _safe_get(status_obj, ["memorySearch", "sources"]),
    ]
    for candidate in candidates:
        if isinstance(candidate, list) and all(isinstance(v, str) for v in candidate):
            return candidate
    return None


def _extract_extra_paths(status_obj: dict[str, Any]) -> list[str] | None:
    candidates = [
        _safe_get(status_obj, ["extraPaths"]),
        _safe_get(status_obj, ["memorySearch", "extraPaths"]),
    ]
    for candidate in candidates:
        if isinstance(candidate, list) and all(isinstance(v, str) for v in candidate):
            return candidate
    return None


def _extract_qmd_paths(config_payload: Any) -> list[str] | None:
    if not isinstance(config_payload, dict):
        return None
    memory_cfg = config_payload.get("memory")
    if not isinstance(memory_cfg, dict):
        return None
    qmd_cfg = memory_cfg.get("qmd")
    if not isinstance(qmd_cfg, dict):
        return None
    raw_paths = qmd_cfg.get("paths")
    if not isinstance(raw_paths, list):
        return None

    out: list[str] = []
    for item in raw_paths:
        if isinstance(item, str):
            out.append(item)
            continue
        if isinstance(item, dict):
            path_value = item.get("path")
            if isinstance(path_value, str):
                out.append(path_value)
    return out if out else None


def _has_session_source_counts(status_obj: dict[str, Any]) -> bool:
    candidate = _safe_get(status_obj, ["sourceCounts"])
    if not isinstance(candidate, list):
        candidate = _safe_get(status_obj, ["memorySearch", "sourceCounts"])
    if not isinstance(candidate, list):
        return False

    for entry in candidate:
        if not isinstance(entry, dict):
            continue
        if entry.get("source") != "sessions":
            continue
        files = entry.get("files", 0)
        chunks = entry.get("chunks", 0)
        if isinstance(files, (int, float)) and files > 0:
            return True
        if isinstance(chunks, (int, float)) and chunks > 0:
            return True
    return False


def _find_key_paths(payload: Any, target_key: str, *, max_depth: int = 8) -> list[tuple[str, Any]]:
    matches: list[tuple[str, Any]] = []

    def walk(node: Any, path: list[str], depth: int) -> None:
        if depth > max_depth:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                next_path = path + [key]
                if key == target_key:
                    matches.append((".".join(next_path), value))
                walk(value, next_path, depth + 1)
        elif isinstance(node, list):
            for idx, value in enumerate(node):
                walk(value, path + [f"[{idx}]"], depth + 1)

    walk(payload, ["status"], 0)
    return matches


def _extract_runtime_session_memory(status_obj: dict[str, Any]) -> dict[str, Any]:
    expected_paths = [
        ["memorySearch", "experimental", "sessionMemory"],
        ["experimental", "sessionMemory"],
        ["sessionMemory"],
    ]
    expected_matches: list[tuple[str, bool]] = []

    for path in expected_paths:
        value = _safe_get(status_obj, path)
        if value is MISSING:
            continue
        dotted = "status." + ".".join(path)
        if isinstance(value, bool):
            expected_matches.append((dotted, value))
        else:
            return {
                "found": True,
                "state": "invalid_type",
                "paths": [dotted],
                "message": f"found non-boolean sessionMemory at {dotted}",
            }

    if expected_matches:
        unique_values = {value for _, value in expected_matches}
        if len(unique_values) > 1:
            return {
                "found": True,
                "state": "ambiguous",
                "paths": [path for path, _ in expected_matches],
                "message": "conflicting runtime sessionMemory values found in expected status paths",
            }
        return {
            "found": True,
            "state": "ok",
            "value": expected_matches[0][1],
            "paths": [path for path, _ in expected_matches],
            "heuristic": False,
        }

    recursive_matches = _find_key_paths(status_obj, "sessionMemory")
    bool_matches = [(path, value) for path, value in recursive_matches if isinstance(value, bool)]
    if bool_matches:
        unique_values = {value for _, value in bool_matches}
        if len(unique_values) > 1:
            return {
                "found": True,
                "state": "ambiguous",
                "paths": [path for path, _ in bool_matches],
                "message": "conflicting runtime sessionMemory values found via heuristic search",
            }
        return {
            "found": True,
            "state": "ok",
            "value": bool_matches[0][1],
            "paths": [path for path, _ in bool_matches],
            "heuristic": True,
        }

    non_bool_paths = [path for path, value in recursive_matches if not isinstance(value, bool)]
    if non_bool_paths:
        return {
            "found": True,
            "state": "invalid_type",
            "paths": non_bool_paths,
            "message": "found sessionMemory key(s) without boolean value",
        }

    return {"found": False, "state": "missing", "paths": []}


def _find_agent_entry(agents: Any, agent_id: str) -> dict[str, Any] | None:
    if not isinstance(agents, dict):
        return None

    entries = agents.get("entries")
    if isinstance(entries, dict):
        entry = entries.get(agent_id)
        if isinstance(entry, dict):
            return entry

    listed = agents.get("list")
    if isinstance(listed, list):
        for item in listed:
            if not isinstance(item, dict):
                continue
            candidate = item.get("id") or item.get("agentId") or item.get("name")
            if isinstance(candidate, str) and candidate == agent_id:
                return item

    direct = agents.get(agent_id)
    if isinstance(direct, dict):
        return direct

    return None


def _resolve_config_session_memory(config_payload: Any, agent_id: str) -> dict[str, Any]:
    if not isinstance(config_payload, dict):
        return {"resolved": False, "reason": "config payload is not an object"}

    agents = config_payload.get("agents")
    if not isinstance(agents, dict):
        return {"resolved": False, "reason": "config missing agents object"}

    defaults_value = _safe_get(agents, ["defaults", "memorySearch", "experimental", "sessionMemory"])
    agent_entry = _find_agent_entry(agents, agent_id)
    agent_value = MISSING
    if isinstance(agent_entry, dict):
        agent_value = _safe_get(agent_entry, ["memorySearch", "experimental", "sessionMemory"])

    if isinstance(agent_value, bool):
        return {
            "resolved": True,
            "value": agent_value,
            "path": f"agents.<{agent_id}>.memorySearch.experimental.sessionMemory",
            "source": "agent_override",
        }
    if agent_value is not MISSING:
        return {
            "resolved": False,
            "reason": "agent override sessionMemory is not boolean",
            "path": f"agents.<{agent_id}>.memorySearch.experimental.sessionMemory",
        }

    if isinstance(defaults_value, bool):
        return {
            "resolved": True,
            "value": defaults_value,
            "path": "agents.defaults.memorySearch.experimental.sessionMemory",
            "source": "defaults",
        }
    if defaults_value is not MISSING:
        return {
            "resolved": False,
            "reason": "defaults sessionMemory is not boolean",
            "path": "agents.defaults.memorySearch.experimental.sessionMemory",
        }

    return {
        "resolved": False,
        "reason": "sessionMemory not defined in agent override or defaults",
    }


def _verify_status(
    payload: Any,
    expected_extra_paths: list[str],
    checks: list[dict[str, Any]],
    *,
    openclaw_config_path: Path,
    session_check_mode: str,
    suppress_missing_session_warning: bool,
) -> None:
    agents = _iter_status_agents(payload)
    if not agents:
        _add_check(
            checks,
            check_id="C_STATUS_SHAPE",
            status="fail",
            message="Unable to parse status payload into agent status records.",
        )
        _add_check(
            checks,
            check_id="C_STATUS_SOURCES",
            status="fail",
            message="Could not find per-agent sources in status JSON.",
        )
        _add_check(
            checks,
            check_id="C_STATUS_EXTRA_PATHS",
            status="fail",
            message="Could not find per-agent extraPaths in status JSON.",
        )
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="fail",
            message="Could not evaluate session memory policy because status payload shape is unsupported.",
        )
        return

    # Verify canonical runtime sources.
    bad_sources: dict[str, Any] = {}
    missing_sources: list[str] = []
    for record in agents:
        agent_id = str(record["agent_id"])
        sources = _extract_sources(record["status"])
        if sources is None:
            missing_sources.append(agent_id)
            continue
        if sources != ["memory"]:
            bad_sources[agent_id] = sources

    if missing_sources:
        _add_check(
            checks,
            check_id="C_STATUS_SOURCES",
            status="fail",
            message="One or more status agents did not expose a valid sources list.",
            details={"missing_agents": missing_sources},
        )
    elif bad_sources:
        _add_check(
            checks,
            check_id="C_STATUS_SOURCES",
            status="fail",
            message="Status sources are not canonical-only for all agents.",
            details={"observed_sources": bad_sources},
        )
    else:
        _add_check(
            checks,
            check_id="C_STATUS_SOURCES",
            status="pass",
            message="Status confirms canonical-only source list: [\"memory\"].",
            details={"agents_checked": [str(record["agent_id"]) for record in agents]},
        )

    # Verify canonical extraPaths.
    expected_norm = sorted(_normalize_path(p) for p in expected_extra_paths)
    bad_extra_paths: dict[str, Any] = {}
    missing_extra_paths: list[str] = []
    for record in agents:
        agent_id = str(record["agent_id"])
        extra_paths = _extract_extra_paths(record["status"])
        if extra_paths is None:
            missing_extra_paths.append(agent_id)
            continue
        observed_norm = sorted(_normalize_path(path) for path in extra_paths)
        if observed_norm != expected_norm:
            bad_extra_paths[agent_id] = observed_norm

    if missing_extra_paths:
        config_payload: Any = None
        try:
            config_payload = _load_json(openclaw_config_path)
        except (FileNotFoundError, json.JSONDecodeError):
            config_payload = None

        fallback_paths = _extract_qmd_paths(config_payload)
        fallback_norm = sorted(_normalize_path(path) for path in (fallback_paths or []))
        if fallback_norm == expected_norm and not bad_extra_paths:
            _add_check(
                checks,
                check_id="C_STATUS_EXTRA_PATHS",
                status="pass",
                message=(
                    "Runtime status omitted extraPaths; config fallback paths match expected canonical directories."
                ),
                details={
                    "source": "config_fallback_qmd_paths",
                    "missing_agents": missing_extra_paths,
                    "expected": expected_norm,
                    "observed": fallback_norm,
                    "openclaw_config": str(openclaw_config_path),
                },
            )
        else:
            _add_check(
                checks,
                check_id="C_STATUS_EXTRA_PATHS",
                status="fail",
                message="One or more status agents did not expose a valid extraPaths list.",
                details={
                    "missing_agents": missing_extra_paths,
                    "expected": expected_norm,
                    "config_fallback_qmd_paths": fallback_norm if fallback_paths is not None else None,
                    "openclaw_config": str(openclaw_config_path),
                },
            )
    elif bad_extra_paths:
        _add_check(
            checks,
            check_id="C_STATUS_EXTRA_PATHS",
            status="fail",
            message="Status extraPaths do not match expected canonical directories.",
            details={"expected": expected_norm, "observed": bad_extra_paths},
        )
    else:
        _add_check(
            checks,
            check_id="C_STATUS_EXTRA_PATHS",
            status="pass",
            message="Status extraPaths match expected canonical directories.",
            details={"expected": expected_norm},
        )

    if session_check_mode == "disabled":
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="warn",
            message="Session memory enforcement is disabled by --session-check-mode=disabled.",
        )
        return

    # Runtime-first risk precedence: sessions source/sessions corpus are immediate failure.
    risky_sources: dict[str, Any] = {}
    risky_source_counts: list[str] = []
    for record in agents:
        agent_id = str(record["agent_id"])
        sources = _extract_sources(record["status"]) or []
        if any(source == "sessions" for source in sources):
            risky_sources[agent_id] = sources
        if _has_session_source_counts(record["status"]):
            risky_source_counts.append(agent_id)

    if risky_sources or risky_source_counts:
        details: dict[str, Any] = {}
        if risky_sources:
            details["sessions_sources"] = risky_sources
        if risky_source_counts:
            details["sessions_source_counts_agents"] = risky_source_counts
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="fail",
            message="Runtime status indicates session corpus is active (sources/sourceCounts).",
            details=details,
        )
        return

    runtime_true_agents: list[str] = []
    runtime_false_agents: list[dict[str, Any]] = []
    runtime_missing_agents: list[str] = []
    runtime_errors: list[dict[str, Any]] = []

    for record in agents:
        agent_id = str(record["agent_id"])
        runtime_eval = _extract_runtime_session_memory(record["status"])
        state = runtime_eval.get("state")
        if state == "ok":
            value = bool(runtime_eval["value"])
            details = {
                "agent_id": agent_id,
                "path_found": runtime_eval.get("paths", []),
                "source": "status",
            }
            if runtime_eval.get("heuristic"):
                details["heuristic"] = True
            if value:
                runtime_true_agents.append(agent_id)
            else:
                runtime_false_agents.append(details)
        elif state == "missing":
            runtime_missing_agents.append(agent_id)
        else:
            runtime_errors.append(
                {
                    "agent_id": agent_id,
                    "state": state,
                    "message": runtime_eval.get("message", "runtime sessionMemory evaluation failed"),
                    "path_found": runtime_eval.get("paths", []),
                }
            )

    if runtime_errors:
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="fail",
            message="Runtime sessionMemory evaluation produced unsafe/ambiguous results.",
            details={"errors": runtime_errors},
        )
        return

    if runtime_true_agents:
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="fail",
            message="Runtime status indicates sessionMemory=true for one or more agents.",
            details={"agents": runtime_true_agents, "source": "status"},
        )
        return

    if not runtime_missing_agents:
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="pass",
            message="Session indexing is disabled (`sessionMemory=false`) in runtime status.",
            details={"source": "status", "agents": runtime_false_agents},
        )
        return

    if session_check_mode == "strict_status":
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="fail",
            message="Runtime status did not expose boolean sessionMemory for all agents (strict mode).",
            details={"missing_agents": runtime_missing_agents},
        )
        return

    try:
        config_payload = _load_json(openclaw_config_path)
    except FileNotFoundError:
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="fail",
            message="Runtime sessionMemory missing and fallback config file was not found.",
            details={"openclaw_config": str(openclaw_config_path), "missing_agents": runtime_missing_agents},
        )
        return
    except json.JSONDecodeError as exc:
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="fail",
            message="Runtime sessionMemory missing and fallback config is invalid JSON.",
            details={
                "openclaw_config": str(openclaw_config_path),
                "parse_error": str(exc),
                "missing_agents": runtime_missing_agents,
            },
        )
        return

    fallback_failures: list[dict[str, Any]] = []
    fallback_passes: list[dict[str, Any]] = []
    for agent_id in runtime_missing_agents:
        resolved = _resolve_config_session_memory(config_payload, agent_id)
        if not resolved.get("resolved"):
            fallback_failures.append(
                {
                    "agent_id": agent_id,
                    "reason": resolved.get("reason", "unresolved config fallback"),
                    "path_found": resolved.get("path"),
                }
            )
            continue

        value = bool(resolved["value"])
        entry = {
            "agent_id": agent_id,
            "source": "config_fallback",
            "path_found": resolved.get("path"),
        }
        if value:
            fallback_failures.append(
                {
                    "agent_id": agent_id,
                    "reason": "config fallback resolved sessionMemory=true",
                    "path_found": resolved.get("path"),
                }
            )
        else:
            fallback_passes.append(entry)

    if fallback_failures:
        _add_check(
            checks,
            check_id="C_STATUS_SESSION_MEMORY",
            status="fail",
            message="Runtime sessionMemory missing and config fallback did not prove a safe false value.",
            details={
                "source": "config_fallback",
                "failures": fallback_failures,
                "runtime_false_agents": runtime_false_agents,
                "openclaw_config": str(openclaw_config_path),
            },
        )
        return

    omission_info = {
        "missing_agents": runtime_missing_agents,
        "openclaw_config": str(openclaw_config_path),
        "note": "runtime omitted sessionMemory field; config fallback used",
    }
    session_details = {
        "source": "mixed" if runtime_false_agents else "config_fallback",
        "runtime_agents": runtime_false_agents,
        "config_fallback_agents": fallback_passes,
        "openclaw_config": str(openclaw_config_path),
    }
    if suppress_missing_session_warning:
        session_details["runtime_field_omission_info"] = omission_info

    _add_check(
        checks,
        check_id="C_STATUS_SESSION_MEMORY",
        status="pass",
        message=(
            "Session indexing is disabled: runtime status provided false where available and config fallback proved false "
            "for missing agents."
        ),
        details=session_details,
    )
    if not suppress_missing_session_warning:
        _add_check(
            checks,
            check_id="W_STATUS_SESSION_MEMORY_MISSING",
            status="warn",
            message=(
                "Runtime status omitted sessionMemory for one or more agents; used openclaw.json fallback. "
                "Runtime debug/CLI overrides may not appear in config. If you suspect overrides, run "
                "`openclaw memory status --agent <id> --json` on the live host and inspect sources/session indicators."
            ),
            details=omission_info,
        )


def _verify_search(payload: Any, checks: list[dict[str, Any]]) -> None:
    paths = _collect_paths(payload)
    if isinstance(payload, dict):
        raw_results = payload.get("results")
        if isinstance(raw_results, list) and len(raw_results) == 0:
            _add_check(
                checks,
                check_id="C_SEARCH_CANONICAL_BOUNDARY",
                status="pass",
                message="Search returned no results; no boundary violations observed.",
                details={"checked_path_count": 0, "result_count": 0},
            )
            return
    if not paths:
        _add_check(
            checks,
            check_id="C_SEARCH_CANONICAL_BOUNDARY",
            status="warn",
            message="No searchable path fields found in search JSON; cannot enforce boundary check.",
        )
        return

    blocked = [path for path in paths if _is_blocked_path(path)]
    noncanonical = [path for path in paths if not _is_canonical_path(path)]
    if blocked:
        _add_check(
            checks,
            check_id="C_SEARCH_CANONICAL_BOUNDARY",
            status="fail",
            message="Search results include blocked non-canonical paths.",
            details={"blocked_examples": blocked[:10]},
        )
    elif noncanonical:
        _add_check(
            checks,
            check_id="C_SEARCH_CANONICAL_BOUNDARY",
            status="fail",
            message="Search results include paths outside canonical folders.",
            details={"noncanonical_examples": noncanonical[:10]},
        )
    else:
        _add_check(
            checks,
            check_id="C_SEARCH_CANONICAL_BOUNDARY",
            status="pass",
            message="Search result paths stay within canonical folders.",
            details={"checked_path_count": len(paths)},
        )


def _summary(checks: list[dict[str, Any]]) -> dict[str, int]:
    passed = sum(1 for check in checks if check["status"] == "pass")
    failed = sum(1 for check in checks if check["status"] == "fail")
    warnings = sum(1 for check in checks if check["status"] == "warn")
    return {"passed": passed, "failed": failed, "warnings": warnings}


def verify_payloads(
    *,
    vault_root: Path,
    status_payload: Any,
    search_payload: Any | None,
    openclaw_config_path: Path,
    session_check_mode: str = "fallback_warn",
    canonical_subdirs: list[str] | None = None,
    suppress_missing_session_warning: bool = False,
) -> dict[str, Any]:
    canonical = canonical_subdirs or ["Knowledge_Base", "Entities"]
    expected_extra_paths = [str((vault_root / subdir).resolve()) for subdir in canonical]
    checks: list[dict[str, Any]] = []
    _verify_status(
        status_payload,
        expected_extra_paths,
        checks,
        openclaw_config_path=openclaw_config_path,
        session_check_mode=session_check_mode,
        suppress_missing_session_warning=bool(suppress_missing_session_warning),
    )
    if search_payload is not None:
        _verify_search(search_payload, checks)
    else:
        _add_check(
            checks,
            check_id="C_SEARCH_CANONICAL_BOUNDARY",
            status="warn",
            message="Search JSON not provided; skipped search boundary verification.",
        )
    return {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "vault_root": str(vault_root.resolve()),
        "openclaw_config": str(openclaw_config_path),
        "session_check_mode": session_check_mode,
        "suppress_missing_session_warning": bool(suppress_missing_session_warning),
        "checks": checks,
        "summary": _summary(checks),
    }


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify OpenClaw memory contract from status/search JSON.")
    parser.add_argument("--vault-root", required=True, help="Canonical vault root path")
    parser.add_argument("--status-json", required=True, help="Path to `openclaw memory status --json` output")
    parser.add_argument("--search-json", help="Optional path to `openclaw memory search --json` output")
    parser.add_argument("--openclaw-config", default="~/.openclaw/openclaw.json", help="Path to OpenClaw config JSON")
    parser.add_argument(
        "--session-check-mode",
        choices=["fallback_warn", "strict_status", "disabled"],
        default="fallback_warn",
        help="How to evaluate sessionMemory when runtime status omits it",
    )
    parser.add_argument(
        "--canonical-subdir",
        action="append",
        dest="canonical_subdirs",
        help="Canonical subdirectory names (default: Knowledge_Base, Entities)",
    )
    parser.add_argument(
        "--suppress-missing-session-warning",
        action="store_true",
        help="Suppress W_STATUS_SESSION_MEMORY_MISSING and attach omission info to pass details instead.",
    )
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON output")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    vault_root = Path(args.vault_root).expanduser()
    status_path = Path(args.status_json).expanduser()
    search_path = Path(args.search_json).expanduser() if args.search_json else None
    openclaw_config_path = Path(args.openclaw_config).expanduser()
    canonical_subdirs = args.canonical_subdirs or ["Knowledge_Base", "Entities"]

    if not vault_root.exists() or not vault_root.is_dir():
        print(json.dumps({"error": f"vault root is not a directory: {vault_root}"}), file=sys.stderr)
        return 2
    if not status_path.exists():
        print(json.dumps({"error": f"status JSON file does not exist: {status_path}"}), file=sys.stderr)
        return 2
    if search_path is not None and not search_path.exists():
        print(json.dumps({"error": f"search JSON file does not exist: {search_path}"}), file=sys.stderr)
        return 2

    try:
        status_payload = _load_json(status_path)
        search_payload = _load_json(search_path) if search_path else None
    except json.JSONDecodeError as exc:
        print(json.dumps({"error": f"invalid JSON input: {exc}"}), file=sys.stderr)
        return 2

    report = verify_payloads(
        vault_root=vault_root,
        status_payload=status_payload,
        search_payload=search_payload,
        openclaw_config_path=openclaw_config_path,
        session_check_mode=args.session_check_mode,
        canonical_subdirs=canonical_subdirs,
        suppress_missing_session_warning=bool(args.suppress_missing_session_warning),
    )
    report["status_json"] = str(status_path)
    report["search_json"] = str(search_path) if search_path else None
    print(json.dumps(report, indent=2 if args.pretty else None))
    return 1 if report["summary"]["failed"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
