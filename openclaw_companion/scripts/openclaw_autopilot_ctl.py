#!/usr/bin/env python3
"""Autopilot mode controller with orchestrator tick cron synchronization."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

from openclaw_paths import default_openclaw_bin, default_repo_root, default_vault_root

DEFAULT_REPO_ROOT = default_repo_root()
DEFAULT_VAULT_ROOT = default_vault_root()
DEFAULT_STATE_PATH = str(Path.home() / ".openclaw" / "autopilot_mode.json")
DEFAULT_OPENCLAW_BIN = default_openclaw_bin()
DEFAULT_CRON_STATE_PATH = str(Path.home() / ".openclaw" / "cron" / "jobs.json")
DEFAULT_JOB_NAME = "autopilot-orchestrator-tick"
DEFAULT_OWNER = "main"
DEFAULT_AGENT_ID = "main"
DEFAULT_EVERY = "8h"
DEFAULT_MODEL = "openrouter/openrouter/free"
DEFAULT_UPDATED_BY = "autopilot-ctl"
DEFAULT_GITHUB_SYNC_LIMIT = 50


def _run_json(cmd: list[str]) -> dict[str, Any]:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout[:500]}\n"
            f"stderr:\n{proc.stderr[:500]}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        pass
    extracted = _extract_first_json_object(proc.stdout)
    if extracted is not None:
        return extracted
    raise RuntimeError(f"Invalid JSON from command {' '.join(cmd)}")


def _run_text(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def _extract_first_json_object(raw: str) -> dict[str, Any] | None:
    start = raw.find("{")
    if start < 0:
        return None
    for end in range(len(raw), start, -1):
        snippet = raw[start:end].strip()
        if not snippet:
            continue
        try:
            parsed = json.loads(snippet)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _load_jobs_from_state(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text())
    except Exception:
        return []
    jobs = payload.get("jobs")
    if not isinstance(jobs, list):
        return []
    return [j for j in jobs if isinstance(j, dict)]


def _list_jobs(openclaw_bin: str, cron_state_path: Path) -> list[dict[str, Any]]:
    cmd = [openclaw_bin, "cron", "list", "--all", "--json"]
    proc = _run_text(cmd)
    if proc.returncode == 0:
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            payload = {}
        jobs = payload.get("jobs")
        if isinstance(jobs, list):
            return [j for j in jobs if isinstance(j, dict)]
    return _load_jobs_from_state(cron_state_path)


def _find_job(jobs: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    for job in jobs:
        if str(job.get("name", "")).strip() == name:
            return job
    return None


def _build_tick_message(args: argparse.Namespace) -> str:
    dispatch_cmd = args.dispatch_cmd or f"{args.repo_root}/scripts/openclaw_orchestrator_dispatch.sh"
    tick_cmd = (
        f"cd {shlex.quote(args.repo_root)} && "
        f"python3 scripts/openclaw_orchestrator_tick.py "
        f"--repo-root {shlex.quote(args.repo_root)} "
        f"--vault-root {shlex.quote(args.vault_root)} "
        f"--owner {shlex.quote(args.owner)} "
        f"--execute-cmd {shlex.quote(dispatch_cmd)} "
        f"--json "
    )
    if args.github_repo.strip():
        tick_cmd += f"--github-repo {shlex.quote(args.github_repo.strip())} "
        tick_cmd += f"--github-sync-limit {int(args.github_sync_limit)} "
        for label in args.github_label:
            if label.strip():
                tick_cmd += f"--github-label {shlex.quote(label.strip())} "

    return (
        "You are running the autonomous orchestrator tick.\n\n"
        "Execute exactly:\n"
        f"{tick_cmd.strip()}\n\n"
        "Then return one fenced json block containing only the raw JSON output.\n"
        "Do not add commentary."
    )


def _get_mode(args: argparse.Namespace) -> dict[str, Any]:
    cmd = [
        "python3",
        f"{args.repo_root}/scripts/openclaw_autopilot.py",
        "--state-path",
        args.state_path,
        "get",
        "--json",
    ]
    return _run_json(cmd)


def _set_mode(args: argparse.Namespace, mode: str) -> dict[str, Any]:
    cmd = [
        "python3",
        f"{args.repo_root}/scripts/openclaw_autopilot.py",
        "--state-path",
        args.state_path,
        "set",
        "--mode",
        mode,
        "--updated-by",
        args.updated_by,
        "--json",
    ]
    return _run_json(cmd)


def _add_tick_job(args: argparse.Namespace) -> dict[str, Any]:
    cmd = [
        args.openclaw_bin,
        "cron",
        "add",
        "--agent",
        args.agent_id,
        "--name",
        args.job_name,
        "--description",
        "Autonomous orchestrator tick runner",
        "--every",
        args.every,
        "--session",
        "isolated",
        "--model",
        args.model,
        "--message",
        _build_tick_message(args),
        "--no-deliver",
        "--json",
    ]
    return _run_json(cmd)


def _set_job_enabled(args: argparse.Namespace, job_id: str, *, enabled: bool) -> None:
    cmd = [args.openclaw_bin, "cron", "enable" if enabled else "disable", job_id]
    proc = _run_text(cmd)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Failed to {'enable' if enabled else 'disable'} cron job {job_id} ({proc.returncode}):\n"
            f"stdout:\n{proc.stdout[:500]}\n"
            f"stderr:\n{proc.stderr[:500]}"
        )


def _edit_job_message(args: argparse.Namespace, job_id: str) -> None:
    cmd = [
        args.openclaw_bin,
        "cron",
        "edit",
        job_id,
        "--message",
        _build_tick_message(args),
        "--description",
        "Autonomous orchestrator tick runner",
    ]
    proc = _run_text(cmd)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Failed to edit cron job {job_id} ({proc.returncode}):\n"
            f"stdout:\n{proc.stdout[:500]}\n"
            f"stderr:\n{proc.stderr[:500]}"
        )


def _extract_added_job_id(payload: dict[str, Any]) -> str | None:
    candidates = [payload.get("id"), payload.get("jobId")]
    job_payload = payload.get("job")
    if isinstance(job_payload, dict):
        candidates.append(job_payload.get("id"))
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    return None


def _sync_job(
    args: argparse.Namespace,
    *,
    desired_enabled: bool,
    create_if_missing: bool,
    update_job_message: bool,
) -> dict[str, Any]:
    cron_state_path = Path(args.cron_state_path)
    jobs = _list_jobs(args.openclaw_bin, cron_state_path)
    job = _find_job(jobs, args.job_name)

    result: dict[str, Any] = {
        "job_name": args.job_name,
        "desired_enabled": desired_enabled,
        "found": bool(job),
        "created": False,
        "actions": [],
    }

    if not job and create_if_missing:
        add_payload = _add_tick_job(args)
        result["created"] = True
        result["actions"].append("created")
        job_id = _extract_added_job_id(add_payload)
        if job_id:
            result["job_id"] = job_id
        jobs = _list_jobs(args.openclaw_bin, cron_state_path)
        job = _find_job(jobs, args.job_name)

    if not job:
        result["enabled_after"] = None
        return result

    job_id = str(job.get("id", ""))
    enabled_before = bool(job.get("enabled", False))
    result["job_id"] = job_id
    result["enabled_before"] = enabled_before

    if update_job_message:
        _edit_job_message(args, job_id)
        result["actions"].append("updated_message")

    if desired_enabled and not enabled_before:
        _set_job_enabled(args, job_id, enabled=True)
        result["actions"].append("enabled")
    if (not desired_enabled) and enabled_before:
        _set_job_enabled(args, job_id, enabled=False)
        result["actions"].append("disabled")

    jobs_after = _list_jobs(args.openclaw_bin, cron_state_path)
    job_after = _find_job(jobs_after, args.job_name)
    result["enabled_after"] = bool(job_after.get("enabled", False)) if isinstance(job_after, dict) else None
    return result


def cmd_status(args: argparse.Namespace) -> dict[str, Any]:
    mode_payload = _get_mode(args)
    mode = str(mode_payload.get("state", {}).get("mode", "supervised"))
    sync = _sync_job(
        args,
        desired_enabled=(mode == "autonomous"),
        create_if_missing=False,
        update_job_message=False,
    )
    return {"ok": True, "state": mode_payload.get("state", {}), "mode": mode, "orchestrator_tick": sync}


def cmd_set(args: argparse.Namespace) -> dict[str, Any]:
    mode_payload = _set_mode(args, args.mode)
    mode = str(mode_payload.get("state", {}).get("mode", args.mode))
    desired_enabled = mode == "autonomous"
    create_if_missing = bool(args.create_job) and desired_enabled
    sync = _sync_job(
        args,
        desired_enabled=desired_enabled,
        create_if_missing=create_if_missing,
        update_job_message=bool(args.update_job),
    )
    return {"ok": True, "state": mode_payload.get("state", {}), "mode": mode, "orchestrator_tick": sync}


def cmd_sync(args: argparse.Namespace) -> dict[str, Any]:
    mode_payload = _get_mode(args)
    mode = str(mode_payload.get("state", {}).get("mode", "supervised"))
    desired_enabled = mode == "autonomous"
    sync = _sync_job(
        args,
        desired_enabled=desired_enabled,
        create_if_missing=args.create_job,
        update_job_message=bool(args.update_job),
    )
    return {"ok": True, "state": mode_payload.get("state", {}), "mode": mode, "orchestrator_tick": sync}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OpenClaw autopilot controller with cron sync")
    parser.add_argument("--repo-root", default=DEFAULT_REPO_ROOT)
    parser.add_argument("--vault-root", default=DEFAULT_VAULT_ROOT)
    parser.add_argument("--state-path", default=DEFAULT_STATE_PATH)
    parser.add_argument("--openclaw-bin", default=DEFAULT_OPENCLAW_BIN)
    parser.add_argument("--cron-state-path", default=DEFAULT_CRON_STATE_PATH)
    parser.add_argument("--job-name", default=DEFAULT_JOB_NAME)
    parser.add_argument("--agent-id", default=DEFAULT_AGENT_ID)
    parser.add_argument("--owner", default=DEFAULT_OWNER)
    parser.add_argument("--every", default=DEFAULT_EVERY)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--dispatch-cmd", default="")
    sub = parser.add_subparsers(dest="cmd", required=True)

    s_status = sub.add_parser("status", help="Show autopilot mode + orchestrator tick job status")
    s_status.add_argument("--json", action="store_true")
    s_status.set_defaults(func=cmd_status)

    s_set = sub.add_parser("set", help="Set mode and sync orchestrator tick job")
    s_set.add_argument("--mode", choices=["supervised", "autonomous"], required=True)
    s_set.add_argument("--create-job", action=argparse.BooleanOptionalAction, default=True)
    s_set.add_argument("--update-job", action=argparse.BooleanOptionalAction, default=True)
    s_set.add_argument("--github-repo", default="", help="Optional owner/repo synced into queue each tick")
    s_set.add_argument("--github-label", action="append", default=[], help="Optional required issue label (repeat)")
    s_set.add_argument("--github-sync-limit", type=int, default=DEFAULT_GITHUB_SYNC_LIMIT)
    s_set.add_argument("--updated-by", default=DEFAULT_UPDATED_BY)
    s_set.add_argument("--json", action="store_true")
    s_set.set_defaults(func=cmd_set)

    s_sync = sub.add_parser("sync", help="Align orchestrator tick job with current mode")
    s_sync.add_argument("--create-job", action=argparse.BooleanOptionalAction, default=True)
    s_sync.add_argument("--update-job", action=argparse.BooleanOptionalAction, default=True)
    s_sync.add_argument("--github-repo", default="", help="Optional owner/repo synced into queue each tick")
    s_sync.add_argument("--github-label", action="append", default=[], help="Optional required issue label (repeat)")
    s_sync.add_argument("--github-sync-limit", type=int, default=DEFAULT_GITHUB_SYNC_LIMIT)
    s_sync.add_argument("--json", action="store_true")
    s_sync.set_defaults(func=cmd_sync)
    return parser


def main(argv: list[str]) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        payload = args.func(args)
    except Exception as exc:
        payload = {"ok": False, "error": str(exc)}
        print(json.dumps(payload, indent=2))
        return 2

    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    mode = payload.get("mode")
    tick = payload.get("orchestrator_tick", {})
    print(f"mode={mode} job={tick.get('job_name')} enabled={tick.get('enabled_after')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
