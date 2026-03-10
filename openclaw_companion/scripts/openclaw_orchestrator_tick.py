#!/usr/bin/env python3
"""Single-cycle autopilot orchestrator tick.

This runner is intentionally deterministic:
- reads autopilot mode from openclaw_autopilot.py
- claims at most one ready task from openclaw_task_queue.py
- writes a prompt + packet artifact under <vault>/_System/orchestrator_packets/
- optionally dispatches the prompt via a user-provided command hook
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from openclaw_paths import default_repo_root, default_vault_root


def _now_tag() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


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
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON from command {' '.join(cmd)}: {exc}") from exc


def _run_text(cmd: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)


def _run_optional_github_sync(args: argparse.Namespace, repo_root: Path, vault_root: Path) -> dict[str, Any] | None:
    if not args.github_repo and not args.github_issues_file:
        return None
    sync_script = repo_root / "scripts" / "openclaw_github_issue_sync.py"
    cmd = [
        "python3",
        str(sync_script),
        "--vault-root",
        str(vault_root),
        "--repo-root",
        str(repo_root),
        "--owner",
        args.owner,
        "--limit",
        str(args.github_sync_limit),
        "--json",
    ]
    if args.github_repo:
        cmd.extend(["--repo", args.github_repo])
    if args.github_issues_file:
        cmd.extend(["--issues-file", args.github_issues_file])
    for label in args.github_label:
        if label.strip():
            cmd.extend(["--label", label.strip()])
    return _run_json(cmd)


def _build_prompt(task: dict[str, Any], owner: str, *, repo_root: Path, vault_root: Path) -> str:
    task_id = str(task.get("id", ""))
    title = str(task.get("title", "")).strip()
    description = str(task.get("description", "")).strip()
    priority = str(task.get("priority", "p2"))
    work_type = str(task.get("work_type", "feature")).strip().lower() or "feature"
    debug_line = ""
    if work_type == "bug":
        debug_line = (
            "Bug-task requirement: run `scripts/openclaw_debug_packet.py` and include the "
            "`packet.json` artifact path before moving to review/done.\n"
        )
    memory_write_example = (
        "python3 vault_tool_router.py <<'JSON'\n"
        '{"id":"mem-write","tool":"append_to_section","args":{"vault_root":"'
        f"{vault_root}"
        '","path":"Knowledge_Base/Lessons_Learned.md","header":"## Recent Updates","text":"- YYYY-MM-DD: durable change -> verification artifact path(s) -> prevention rule"}}\n'
        "JSON"
    )
    memory_verify_example = (
        "python3 vault_tool_router.py <<'JSON'\n"
        '{"id":"mem-verify","tool":"search_index","args":{"vault_root":"'
        f"{vault_root}"
        '","query":"<key phrase from update>","top_k":3}}\n'
        "JSON"
    )

    return (
        "AUTOPILOT TASK EXECUTION PACKET\n"
        "Stage gates are mandatory: Plan -> Build -> Verify -> Report -> Memory.\n"
        "If verification fails, stop and report blocker.\n"
        "Do not mark complete without artifact paths.\n\n"
        f"Task ID: {task_id}\n"
        f"Owner: {owner}\n"
        f"Priority: {priority}\n"
        f"Work Type: {work_type}\n"
        f"Title: {title}\n"
        f"Description: {description}\n\n"
        f"{debug_line}"
        "Completion output requirements:\n"
        "1) Commands run + pass/fail summary\n"
        "2) Changed files\n"
        "3) Artifact paths (tests/screenshots/logs)\n"
        "4) Queue update: move to review/done with evidence\n"
        "5) Distilled memory update if durable knowledge changed\n\n"
        "Memory stage rules (required):\n"
        "- Canonical notes are only under Knowledge_Base/ and Entities/.\n"
        "- Do NOT use raw file Edit/replace on canonical notes.\n"
        "- Use Exec from repo root and call router memory tools only.\n"
        f"- Repo root: {repo_root}\n"
        f"- Canonical vault root: {vault_root}\n\n"
        "Canonical write example:\n"
        f"{memory_write_example}\n\n"
        "Canonical verification example:\n"
        f"{memory_verify_example}\n\n"
        f"Audit evidence path to report after write: {vault_root / '_System' / 'audit.jsonl'}\n"
    )


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one autonomous orchestrator tick.")
    parser.add_argument("--repo-root", default=default_repo_root())
    parser.add_argument("--vault-root", default=default_vault_root())
    parser.add_argument("--state-path", default=str(Path.home() / ".openclaw" / "autopilot_mode.json"))
    parser.add_argument("--owner", default="main")
    parser.add_argument("--github-repo", default="", help="Optional GitHub repo owner/repo for issue sync")
    parser.add_argument("--github-label", action="append", default=[], help="Required issue label filter (repeatable)")
    parser.add_argument("--github-sync-limit", type=int, default=50, help="Max open issues fetched from GitHub")
    parser.add_argument("--github-issues-file", default="", help="Local issues JSON array path (testing/offline)")
    parser.add_argument(
        "--github-sync-required",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="If true, fail tick when GitHub sync fails.",
    )
    parser.add_argument("--allow-parallel", action="store_true")
    parser.add_argument(
        "--packet-dir",
        help="Override packet output directory (default: <vault>/_System/orchestrator_packets)",
    )
    parser.add_argument(
        "--execute-cmd",
        help=(
            "Optional dispatch command executed via `bash -lc` with env vars: "
            "ORCH_PROMPT_PATH, ORCH_PACKET_PATH, ORCH_TASK_ID, ORCH_TASK_TITLE."
        ),
    )
    parser.add_argument(
        "--requeue-on-dispatch-failure",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Move claimed task back to ready if execute-cmd fails.",
    )
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    repo_root = Path(args.repo_root)
    vault_root = Path(args.vault_root)
    packet_dir = Path(args.packet_dir) if args.packet_dir else (vault_root / "_System" / "orchestrator_packets")

    autopilot_script = repo_root / "scripts" / "openclaw_autopilot.py"
    queue_script = repo_root / "scripts" / "openclaw_task_queue.py"

    get_mode_cmd = [
        "python3",
        str(autopilot_script),
        "--state-path",
        args.state_path,
        "get",
        "--json",
    ]
    list_in_progress_cmd = [
        "python3",
        str(queue_script),
        "--vault-root",
        str(vault_root),
        "--json",
        "list",
        "--status",
        "in_progress",
    ]
    next_claim_cmd = [
        "python3",
        str(queue_script),
        "--vault-root",
        str(vault_root),
        "--json",
        "next",
        "--claim",
        "--owner",
        args.owner,
    ]

    try:
        mode_payload = _run_json(get_mode_cmd)
        mode = str(mode_payload.get("state", {}).get("mode", "supervised"))
    except Exception as exc:
        payload = {"ok": False, "error": "E_ORCH_MODE_READ", "message": str(exc)}
        print(json.dumps(payload, indent=2))
        return 2

    if mode != "autonomous":
        payload = {
            "ok": True,
            "action": "no_op",
            "reason": "mode_not_autonomous",
            "mode": mode,
        }
        print(json.dumps(payload, indent=2) if args.json else "mode is not autonomous; no-op")
        return 0

    try:
        if not args.allow_parallel:
            in_progress = _run_json(list_in_progress_cmd)
            active_count = int(in_progress.get("count", 0))
            if active_count > 0:
                payload = {
                    "ok": True,
                    "action": "no_op",
                    "reason": "in_progress_task_exists",
                    "mode": mode,
                    "in_progress_count": active_count,
                }
                print(json.dumps(payload, indent=2) if args.json else "in-progress task exists; no-op")
                return 0

        github_sync: dict[str, Any] | None = None
        try:
            github_sync = _run_optional_github_sync(args, repo_root, vault_root)
        except Exception as exc:
            if args.github_sync_required:
                raise RuntimeError(f"GitHub sync failed and is required: {exc}") from exc
            github_sync = {"ok": False, "error": str(exc), "required": False}

        claimed = _run_json(next_claim_cmd)
        task = claimed.get("task")
        if not isinstance(task, dict):
            payload = {
                "ok": True,
                "action": "no_op",
                "reason": "no_ready_tasks",
                "mode": mode,
            }
            print(json.dumps(payload, indent=2) if args.json else "no ready tasks; no-op")
            return 0

        packet_dir.mkdir(parents=True, exist_ok=True)
        task_id = str(task.get("id", "unknown"))
        tag = _now_tag()
        base = f"{tag}-{task_id}"
        packet_path = packet_dir / f"{base}.json"
        prompt_path = packet_dir / f"{base}.md"
        latest_packet_path = packet_dir / "latest.json"
        latest_prompt_path = packet_dir / "latest.md"

        prompt_text = _build_prompt(task, owner=args.owner, repo_root=repo_root, vault_root=vault_root)
        prompt_path.write_text(prompt_text, encoding="utf-8")

        packet = {
            "version": 1,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "mode": mode,
            "task": {
                "id": task_id,
                "title": task.get("title", ""),
                "description": task.get("description", ""),
                "priority": task.get("priority", "p2"),
                "work_type": task.get("work_type", "feature"),
                "status": task.get("status", "in_progress"),
                "owner": task.get("owner", args.owner),
            },
            "prompt_path": str(prompt_path),
            "instructions": {
                "stage_gates": ["plan", "build", "verify", "report", "memory"],
                "artifact_required": True,
            },
        }
        packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
        latest_prompt_path.write_text(prompt_text, encoding="utf-8")
        latest_packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

        result = {
            "ok": True,
            "action": "packet_created",
            "mode": mode,
            "task_id": task_id,
            "task_title": task.get("title", ""),
            "packet_path": str(packet_path),
            "prompt_path": str(prompt_path),
            "latest_packet_path": str(latest_packet_path),
            "latest_prompt_path": str(latest_prompt_path),
        }
        if github_sync is not None:
            result["github_sync"] = github_sync

        if args.execute_cmd:
            env = os.environ.copy()
            env.update(
                {
                    "ORCH_PROMPT_PATH": str(prompt_path),
                    "ORCH_PACKET_PATH": str(packet_path),
                    "ORCH_TASK_ID": task_id,
                    "ORCH_TASK_TITLE": str(task.get("title", "")),
                }
            )
            proc = _run_text(["/bin/bash", "-lc", args.execute_cmd], env=env)
            result["dispatch"] = {
                "command": args.execute_cmd,
                "exit_code": proc.returncode,
                "stdout_tail": proc.stdout[-1500:],
                "stderr_tail": proc.stderr[-1500:],
            }
            if proc.returncode == 0:
                result["action"] = "dispatched"
            else:
                result["action"] = "dispatch_failed"
                if args.requeue_on_dispatch_failure:
                    requeue_cmd = [
                        "python3",
                        str(queue_script),
                        "--vault-root",
                        str(vault_root),
                        "--json",
                        "move",
                        "--id",
                        task_id,
                        "--to-status",
                        "ready",
                        "--blocked-reason",
                        f"[orchestrator] dispatch failed ({proc.returncode})",
                    ]
                    requeue_result = _run_json(requeue_cmd)
                    result["action"] = "dispatch_failed_requeued"
                    result["requeue"] = requeue_result

        print(json.dumps(result, indent=2) if args.json else f"action={result['action']} task_id={task_id}")
        return 0
    except Exception as exc:
        payload = {"ok": False, "error": "E_ORCH_TICK", "message": str(exc)}
        print(json.dumps(payload, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
