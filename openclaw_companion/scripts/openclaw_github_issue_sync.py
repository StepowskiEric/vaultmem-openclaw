#!/usr/bin/env python3
"""Sync open GitHub issues into the OpenClaw task queue."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from openclaw_paths import default_repo_root, default_vault_root


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _extract_json(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    first_obj = raw.find("{")
    first_arr = raw.find("[")
    starts = [x for x in (first_obj, first_arr) if x >= 0]
    if not starts:
        raise json.JSONDecodeError("No JSON payload in output", raw, 0)
    start = min(starts)
    for end in range(len(raw), start, -1):
        snippet = raw[start:end].strip()
        if not snippet:
            continue
        try:
            return json.loads(snippet)
        except json.JSONDecodeError:
            continue
    raise json.JSONDecodeError("Could not parse JSON payload in output", raw, start)


def _run_json(cmd: list[str]) -> Any:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout[:500]}\n"
            f"stderr:\n{proc.stderr[:500]}"
        )
    try:
        return _extract_json(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON from command {' '.join(cmd)}: {exc}") from exc


def _normalize_text(text: str, *, max_chars: int) -> str:
    clean = text.strip().replace("\r\n", "\n")
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 1].rstrip() + "…"


def _labels(issue: dict[str, Any]) -> set[str]:
    values: set[str] = set()
    for item in issue.get("labels", []) or []:
        name = str(item.get("name", "")).strip().lower()
        if name:
            values.add(name)
    return values


def _priority_from_labels(labels: set[str]) -> str:
    if any(x in labels for x in {"p0", "priority:p0", "critical", "sev0", "sev:0"}):
        return "p0"
    if any(x in labels for x in {"p1", "priority:p1", "high", "sev1", "sev:1"}):
        return "p1"
    if any(x in labels for x in {"p3", "priority:p3", "low", "sev3", "sev:3"}):
        return "p3"
    return "p2"


def _work_type_from_labels(labels: set[str]) -> str:
    if any(x in labels for x in {"bug", "regression", "incident", "hotfix"}):
        return "bug"
    if any(x in labels for x in {"ops", "infrastructure", "infra"}):
        return "ops"
    if any(x in labels for x in {"research", "spike"}):
        return "research"
    if any(x in labels for x in {"chore", "maintenance"}):
        return "chore"
    return "feature"


def _impact_from_labels(labels: set[str], priority: str) -> int:
    for token in labels:
        for pattern in (r"^impact[:\- ]?([1-5])$", r"^([1-5])[- ]?impact$"):
            match = re.match(pattern, token)
            if match:
                return int(match.group(1))
    if priority == "p0":
        return 5
    if priority == "p1":
        return 4
    if priority == "p3":
        return 2
    return 3


def _due_at_from_issue(issue: dict[str, Any]) -> str:
    milestone = issue.get("milestone")
    if not isinstance(milestone, dict):
        return ""
    for field in ("dueOn", "due_on", "dueAt"):
        value = str(milestone.get(field, "") or "").strip()
        if value:
            return value
    return ""


def _issue_key(repo: str, issue: dict[str, Any]) -> str:
    number = int(issue.get("number", 0))
    return f"{repo}#{number}"


def _queue_init(queue_script: Path, vault_root: str) -> None:
    _run_json(["python3", str(queue_script), "--vault-root", vault_root, "--json", "init"])


def _queue_list(queue_script: Path, vault_root: str) -> list[dict[str, Any]]:
    payload = _run_json(["python3", str(queue_script), "--vault-root", vault_root, "--json", "list"])
    items = payload.get("items", [])
    if not isinstance(items, list):
        return []
    return [x for x in items if isinstance(x, dict)]


def _queue_add_task(
    queue_script: Path,
    vault_root: str,
    *,
    title: str,
    description: str,
    priority: str,
    owner: str,
    work_type: str,
    impact: int,
    due_at: str,
) -> str:
    cmd = [
        "python3",
        str(queue_script),
        "--vault-root",
        vault_root,
        "--json",
        "add",
        "--title",
        title,
        "--description",
        description,
        "--priority",
        priority,
        "--owner",
        owner,
        "--work-type",
        work_type,
        "--impact",
        str(impact),
    ]
    if due_at:
        cmd.extend(["--due-at", due_at])
    payload = _run_json(cmd)
    task = payload.get("task", {})
    task_id = str(task.get("id", ""))
    if not task_id:
        raise RuntimeError("Queue add returned empty task id")
    return task_id


def _queue_move(
    queue_script: Path,
    vault_root: str,
    *,
    task_id: str,
    to_status: str,
    work_type: str,
    impact: int,
    due_at: str,
    blocked_reason: str = "",
) -> None:
    cmd = [
        "python3",
        str(queue_script),
        "--vault-root",
        vault_root,
        "--json",
        "move",
        "--id",
        task_id,
        "--to-status",
        to_status,
        "--work-type",
        work_type,
        "--impact",
        str(impact),
    ]
    if due_at:
        cmd.extend(["--due-at", due_at])
    if blocked_reason:
        cmd.extend(["--blocked-reason", blocked_reason])
    _run_json(cmd)


def _load_map(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text())
    except Exception:
        return {}
    data = payload.get("issues")
    if not isinstance(data, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in data.items():
        key_s = str(key).strip()
        val_s = str(value).strip()
        if key_s and val_s:
            out[key_s] = val_s
    return out


def _save_map(path: Path, repo: str, mapping: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "repo": repo,
        "updated_at": _now_iso(),
        "issues": dict(sorted(mapping.items())),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n")


def _find_task_by_issue_url(tasks: list[dict[str, Any]], issue_url: str) -> str:
    issue_url_lc = issue_url.strip().lower()
    if not issue_url_lc:
        return ""
    for task in tasks:
        description = str(task.get("description", "")).lower()
        if issue_url_lc in description:
            task_id = str(task.get("id", "")).strip()
            if task_id:
                return task_id
    return ""


def _filter_issues_by_labels(issues: list[dict[str, Any]], required_labels: list[str]) -> list[dict[str, Any]]:
    if not required_labels:
        return issues
    required = {x.strip().lower() for x in required_labels if x.strip()}
    if not required:
        return issues
    selected: list[dict[str, Any]] = []
    for issue in issues:
        have = _labels(issue)
        if required.issubset(have):
            selected.append(issue)
    return selected


def _load_issues(args: argparse.Namespace) -> list[dict[str, Any]]:
    if args.issues_file:
        payload = json.loads(Path(args.issues_file).read_text())
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)]
        raise RuntimeError("--issues-file must contain a JSON array of issues")

    if not args.repo:
        raise RuntimeError("--repo is required when --issues-file is not provided")

    cmd = [
        "gh",
        "issue",
        "list",
        "--repo",
        args.repo,
        "--state",
        "open",
        "--limit",
        str(args.limit),
        "--json",
        "number,title,body,labels,assignees,url,updatedAt,milestone",
    ]
    payload = _run_json(cmd)
    if not isinstance(payload, list):
        raise RuntimeError("`gh issue list` returned non-list payload")
    return [x for x in payload if isinstance(x, dict)]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync GitHub issues into OpenClaw task queue")
    parser.add_argument("--repo", default="", help="GitHub repo slug owner/repo")
    parser.add_argument("--vault-root", default=default_vault_root())
    parser.add_argument("--repo-root", default=default_repo_root())
    parser.add_argument("--owner", default="main", help="Queue owner for created tasks")
    parser.add_argument("--limit", type=int, default=50, help="Max open issues to pull")
    parser.add_argument("--label", action="append", default=[], help="Require label (repeatable)")
    parser.add_argument("--issues-file", default="", help="Local issues JSON array (testing/offline)")
    parser.add_argument("--map-path", default="", help="Optional explicit issue->task map path")
    parser.add_argument("--no-auto-ready", action="store_true", help="Create as backlog only")
    parser.add_argument("--body-max-chars", type=int, default=2500)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    repo_root = Path(args.repo_root)
    queue_script = repo_root / "scripts" / "openclaw_task_queue.py"
    vault_root = Path(args.vault_root)
    map_path = Path(args.map_path) if args.map_path else (vault_root / "_System" / "github_issue_map.json")
    auto_ready = not bool(args.no_auto_ready)

    try:
        issues = _load_issues(args)
        issues = _filter_issues_by_labels(issues, args.label)
        _queue_init(queue_script, str(vault_root))
        tasks = _queue_list(queue_script, str(vault_root))
        tasks_by_id = {str(x.get("id", "")): x for x in tasks}
        mapping = _load_map(map_path)

        resolved_repo = args.repo.strip()
        if not resolved_repo:
            resolved_repo = str(json.loads(map_path.read_text()).get("repo", "")).strip() if map_path.exists() else ""
        if not resolved_repo:
            resolved_repo = "unknown/unknown"

        created = 0
        updated = 0
        moved_ready = 0
        linked_existing = 0
        created_task_ids: list[str] = []
        updated_task_ids: list[str] = []
        issue_keys_open: set[str] = set()

        for issue in issues:
            number = int(issue.get("number", 0))
            title_raw = str(issue.get("title", "")).strip()
            if number <= 0 or not title_raw:
                continue

            issue_url = str(issue.get("url", "")).strip()
            key = _issue_key(resolved_repo, issue)
            issue_keys_open.add(key)

            labels = _labels(issue)
            priority = _priority_from_labels(labels)
            work_type = _work_type_from_labels(labels)
            impact = _impact_from_labels(labels, priority)
            due_at = _due_at_from_issue(issue)

            assignees = issue.get("assignees") or []
            owner = args.owner
            if isinstance(assignees, list) and assignees:
                login = str(assignees[0].get("login", "")).strip()
                if login:
                    owner = login

            body = _normalize_text(str(issue.get("body", "") or ""), max_chars=args.body_max_chars)
            label_line = ", ".join(sorted(labels)) if labels else "none"
            description = (
                f"GitHub Issue: #{number}\n"
                f"Repo: {resolved_repo}\n"
                f"URL: {issue_url}\n"
                f"Labels: {label_line}\n\n"
                f"{body}"
            ).strip()
            task_title = f"[GH #{number}] {title_raw}"

            task_id = mapping.get(key, "")
            task = tasks_by_id.get(task_id) if task_id else None

            if not task and issue_url:
                matched = _find_task_by_issue_url(tasks, issue_url)
                if matched:
                    task_id = matched
                    task = tasks_by_id.get(task_id)
                    mapping[key] = task_id
                    linked_existing += 1

            if not task:
                task_id = _queue_add_task(
                    queue_script,
                    str(vault_root),
                    title=task_title,
                    description=description,
                    priority=priority,
                    owner=owner,
                    work_type=work_type,
                    impact=impact,
                    due_at=due_at,
                )
                mapping[key] = task_id
                created += 1
                created_task_ids.append(task_id)

                if auto_ready:
                    _queue_move(
                        queue_script,
                        str(vault_root),
                        task_id=task_id,
                        to_status="ready",
                        work_type=work_type,
                        impact=impact,
                        due_at=due_at,
                    )
                    moved_ready += 1
                continue

            status = str(task.get("status", "backlog"))
            if status in {"backlog", "ready", "in_progress", "blocked"}:
                _queue_move(
                    queue_script,
                    str(vault_root),
                    task_id=task_id,
                    to_status=status,
                    work_type=work_type,
                    impact=impact,
                    due_at=due_at,
                )
                updated += 1
                updated_task_ids.append(task_id)
                if auto_ready and status == "backlog":
                    _queue_move(
                        queue_script,
                        str(vault_root),
                        task_id=task_id,
                        to_status="ready",
                        work_type=work_type,
                        impact=impact,
                        due_at=due_at,
                    )
                    moved_ready += 1

        stale = [k for k in mapping if k not in issue_keys_open]
        for key in stale:
            mapping.pop(key, None)

        _save_map(map_path, resolved_repo, mapping)
        final_tasks = _queue_list(queue_script, str(vault_root))
        ready_count = sum(1 for t in final_tasks if str(t.get("status")) == "ready")

        payload = {
            "ok": True,
            "repo": resolved_repo,
            "issues_seen": len(issues),
            "created": created,
            "updated": updated,
            "linked_existing": linked_existing,
            "moved_ready": moved_ready,
            "map_pruned": len(stale),
            "map_path": str(map_path),
            "queue_path": str(vault_root / "_System" / "task_queue.json"),
            "ready_count": ready_count,
            "created_task_ids": created_task_ids,
            "updated_task_ids": updated_task_ids,
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(
                f"issues={payload['issues_seen']} created={created} updated={updated} "
                f"linked_existing={linked_existing} moved_ready={moved_ready} ready={ready_count}"
            )
        return 0
    except Exception as exc:
        payload = {"ok": False, "error": "E_GH_SYNC", "message": str(exc)}
        print(json.dumps(payload, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
