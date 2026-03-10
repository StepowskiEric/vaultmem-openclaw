#!/usr/bin/env python3
"""Vault-backed task queue with strict status transitions.

Single source of truth:
- <vault_root>/_System/task_queue.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import uuid
from pathlib import Path
from typing import Any

from openclaw_paths import default_vault_root

PRIORITY_ORDER = {"p0": 0, "p1": 1, "p2": 2, "p3": 3}
WORK_TYPES = {"feature", "bug", "ops", "research", "chore"}
STATUSES = {"backlog", "ready", "in_progress", "blocked", "review", "done", "archived"}
TRANSITIONS: dict[str, set[str]] = {
    "backlog": {"ready", "archived"},
    "ready": {"in_progress", "blocked", "archived"},
    "in_progress": {"review", "blocked", "ready"},
    "blocked": {"ready", "archived"},
    "review": {"done", "in_progress", "blocked"},
    "done": {"archived"},
    "archived": set(),
}
BUG_KEYWORDS = (
    "bug",
    "issue",
    "regression",
    "crash",
    "error",
    "broken",
    "fail",
    "failing",
)
MIN_IMPACT = 1
MAX_IMPACT = 5
DEFAULT_IMPACT = 3


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _parse_iso(ts: str) -> dt.datetime:
    # Accept both "...Z" and explicit offsets.
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(ts)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


def _default_queue() -> dict[str, Any]:
    return {
        "version": 1,
        "source": "vault_backlog",
        "updated_at": _now_iso(),
        "items": [],
    }


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _default_queue()
    data = json.loads(path.read_text())
    if "items" not in data or not isinstance(data["items"], list):
        data["items"] = []
    if "version" not in data:
        data["version"] = 1
    if "source" not in data:
        data["source"] = "vault_backlog"
    return data


def _save(path: Path, q: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    q["updated_at"] = _now_iso()
    path.write_text(json.dumps(q, indent=2) + "\n")


def _queue_path(vault_root: str) -> Path:
    return Path(vault_root) / "_System" / "task_queue.json"


def _find_item(q: dict[str, Any], task_id: str) -> dict[str, Any]:
    for item in q["items"]:
        if item.get("id") == task_id:
            return item
    raise ValueError(f"E_TASK_NOT_FOUND: {task_id}")


def _move(item: dict[str, Any], new_status: str) -> None:
    old = item.get("status", "backlog")
    if new_status not in STATUSES:
        raise ValueError(f"E_STATUS_INVALID: {new_status}")
    if old == new_status:
        return
    allowed = TRANSITIONS.get(old, set())
    if new_status not in allowed:
        raise ValueError(f"E_INVALID_TRANSITION: {old} -> {new_status}")
    item["status"] = new_status
    item["updated_at"] = _now_iso()


def _append_unique(seq: list[str], value: str) -> None:
    if value and value not in seq:
        seq.append(value)


def _infer_work_type(*, title: str, description: str, explicit: str | None) -> str:
    if explicit:
        normalized = explicit.strip().lower()
        if normalized in WORK_TYPES:
            return normalized
        raise ValueError(f"E_WORK_TYPE_INVALID: {explicit}")
    probe = f"{title} {description}".lower()
    if any(keyword in probe for keyword in BUG_KEYWORDS):
        return "bug"
    return "feature"


def _coerce_impact(value: Any, *, default: int = DEFAULT_IMPACT) -> int:
    try:
        parsed = int(value)
    except Exception:
        parsed = default
    return max(MIN_IMPACT, min(MAX_IMPACT, parsed))


def _normalize_due_at(raw: str | None) -> str:
    if raw is None:
        return ""
    candidate = raw.strip()
    if not candidate:
        return ""
    return _parse_iso(candidate).isoformat()


def _parse_due_at(item: dict[str, Any]) -> dt.datetime | None:
    raw = str(item.get("due_at") or "").strip()
    if not raw:
        return None
    try:
        return _parse_iso(raw)
    except Exception:
        return None


def _task_score(item: dict[str, Any], *, now: dt.datetime) -> dict[str, Any]:
    priority = str(item.get("priority", "p2"))
    priority_points = (4 - PRIORITY_ORDER.get(priority, 2)) * 100

    impact = _coerce_impact(item.get("impact"))
    impact_points = (impact - DEFAULT_IMPACT) * 15

    due_points = 0
    due_status = "none"
    due_at = _parse_due_at(item)
    if due_at is not None:
        delta_minutes = int((due_at - now).total_seconds() // 60)
        if delta_minutes <= 0:
            due_status = "overdue"
            due_points = 120
        elif delta_minutes <= 24 * 60:
            due_status = "due_24h"
            due_points = 80
        elif delta_minutes <= 72 * 60:
            due_status = "due_72h"
            due_points = 40
        else:
            due_status = "scheduled"
    attempts = max(0, int(item.get("attempt_count") or 0))
    retry_penalty = attempts * 10

    total = priority_points + impact_points + due_points - retry_penalty
    return {
        "total": total,
        "priority_points": priority_points,
        "impact_points": impact_points,
        "due_points": due_points,
        "retry_penalty": retry_penalty,
        "priority": priority,
        "impact": impact,
        "attempt_count": attempts,
        "due_status": due_status,
        "due_at": due_at.isoformat() if due_at is not None else "",
    }


def _task_sort_key(item: dict[str, Any], *, now: dt.datetime) -> tuple[Any, ...]:
    score = _task_score(item, now=now)
    return (
        -score["total"],
        PRIORITY_ORDER.get(score["priority"], 2),
        item.get("created_at", ""),
        item.get("id", ""),
    )


def _requires_debug_packet(item: dict[str, Any]) -> bool:
    work_type = str(item.get("work_type", "")).strip().lower()
    if work_type == "bug":
        return True
    title = str(item.get("title", "")).lower()
    description = str(item.get("description", "")).lower()
    probe = f"{title} {description}"
    return any(keyword in probe for keyword in BUG_KEYWORDS)


def _has_debug_packet_artifact(artifact_paths: list[str]) -> bool:
    for raw in artifact_paths:
        path = str(raw).strip().lower().replace("\\", "/")
        if not path:
            continue
        if path.endswith("/packet.json") and ("debug_packets_v1" in path or "debug-packet" in path):
            return True
        if path.endswith("/latest.json") and ("debug_packets_v1" in path or "debug-packet" in path):
            return True
    return False


def _enforce_completion_evidence(item: dict[str, Any], target_status: str) -> None:
    """Require artifact-first completion fields on review/done transitions."""
    if target_status not in {"review", "done"}:
        return
    artifacts = item.get("artifact_paths") or []
    if not artifacts:
        raise ValueError("E_COMPLETION_ARTIFACT_REQUIRED: provide at least one --artifact path")
    if _requires_debug_packet(item) and not _has_debug_packet_artifact([str(x) for x in artifacts]):
        raise ValueError(
            "E_DEBUG_PACKET_REQUIRED: bug tasks require debug packet artifact "
            "(packet.json or latest.json under debug_packets_v1)"
        )
    if target_status == "done":
        summary = (item.get("pass_fail_summary") or "").strip()
        changed = item.get("changed_files") or []
        if not summary:
            raise ValueError("E_COMPLETION_SUMMARY_REQUIRED: provide --pass-fail-summary before done")
        if not changed:
            raise ValueError("E_COMPLETION_CHANGED_FILES_REQUIRED: provide --changed-file before done")


def _list_sorted(q: dict[str, Any]) -> list[dict[str, Any]]:
    now = dt.datetime.now(dt.timezone.utc)
    return sorted(
        q["items"],
        key=lambda x: _task_sort_key(x, now=now),
    )


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    path = _queue_path(args.vault_root)
    if path.exists() and not args.force:
        q = _load(path)
        return {"ok": True, "path": str(path), "created": False, "items": len(q["items"])}
    q = _default_queue()
    _save(path, q)
    return {"ok": True, "path": str(path), "created": True, "items": 0}


def cmd_add(args: argparse.Namespace) -> dict[str, Any]:
    path = _queue_path(args.vault_root)
    q = _load(path)
    if args.priority not in PRIORITY_ORDER:
        raise ValueError(f"E_PRIORITY_INVALID: {args.priority}")
    task = {
        "id": str(uuid.uuid4()),
        "title": args.title.strip(),
        "description": args.description.strip(),
        "status": "backlog",
        "priority": args.priority,
        "owner": args.owner or "main",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "blocked_reason": "",
        "artifact_paths": [],
        "commands_run": [],
        "pass_fail_summary": "",
        "changed_files": [],
        "impact": _coerce_impact(args.impact),
        "due_at": _normalize_due_at(args.due_at),
        "attempt_count": 0,
        "last_claimed_at": "",
        "work_type": _infer_work_type(
            title=args.title.strip(),
            description=args.description.strip(),
            explicit=args.work_type,
        ),
    }
    q["items"].append(task)
    _save(path, q)
    return {"ok": True, "path": str(path), "task": task}


def cmd_list(args: argparse.Namespace) -> dict[str, Any]:
    path = _queue_path(args.vault_root)
    q = _load(path)
    items = _list_sorted(q)
    if args.status:
        items = [i for i in items if i.get("status") == args.status]
    if args.include_score:
        now = dt.datetime.now(dt.timezone.utc)
        enriched: list[dict[str, Any]] = []
        for item in items:
            copy_item = dict(item)
            copy_item["_selection"] = _task_score(item, now=now)
            enriched.append(copy_item)
        items = enriched
    return {"ok": True, "path": str(path), "count": len(items), "items": items}


def cmd_next(args: argparse.Namespace) -> dict[str, Any]:
    path = _queue_path(args.vault_root)
    q = _load(path)
    items = [i for i in _list_sorted(q) if i.get("status") == "ready"]
    if not items:
        return {"ok": True, "path": str(path), "task": None, "message": "No ready tasks"}
    task = items[0]
    selection = _task_score(task, now=dt.datetime.now(dt.timezone.utc))
    if args.claim:
        _move(task, "in_progress")
        task["owner"] = args.owner or task.get("owner", "main")
        task["attempt_count"] = max(0, int(task.get("attempt_count") or 0)) + 1
        task["last_claimed_at"] = _now_iso()
        _save(path, q)
    return {
        "ok": True,
        "path": str(path),
        "task": task,
        "claimed": bool(args.claim),
        "selection": selection,
    }


def cmd_move(args: argparse.Namespace) -> dict[str, Any]:
    path = _queue_path(args.vault_root)
    q = _load(path)
    task = _find_item(q, args.id)
    if args.command:
        for c in args.command:
            _append_unique(task.setdefault("commands_run", []), c.strip())
    if args.changed_file:
        for f in args.changed_file:
            _append_unique(task.setdefault("changed_files", []), f.strip())
    if args.pass_fail_summary is not None:
        task["pass_fail_summary"] = args.pass_fail_summary.strip()
    if args.blocked_reason is not None:
        task["blocked_reason"] = args.blocked_reason.strip()
    if args.artifact:
        for a in args.artifact:
            _append_unique(task.setdefault("artifact_paths", []), a.strip())
    if args.work_type is not None:
        task["work_type"] = _infer_work_type(
            title=str(task.get("title", "")),
            description=str(task.get("description", "")),
            explicit=args.work_type,
        )
    if args.impact is not None:
        task["impact"] = _coerce_impact(args.impact)
    if args.due_at is not None:
        task["due_at"] = _normalize_due_at(args.due_at)
    _enforce_completion_evidence(task, args.to_status)
    _move(task, args.to_status)
    _save(path, q)
    return {"ok": True, "path": str(path), "task": task}


def cmd_stats(args: argparse.Namespace) -> dict[str, Any]:
    path = _queue_path(args.vault_root)
    q = _load(path)
    counts = {s: 0 for s in STATUSES}
    for item in q["items"]:
        s = item.get("status")
        if s in counts:
            counts[s] += 1
    return {"ok": True, "path": str(path), "total": len(q["items"]), "counts": counts}


def cmd_watchdog(args: argparse.Namespace) -> dict[str, Any]:
    path = _queue_path(args.vault_root)
    q = _load(path)
    now = dt.datetime.now(dt.timezone.utc)

    thresholds = {
        "in_progress": int(args.max_in_progress_minutes),
        "review": int(args.max_review_minutes),
        "blocked": int(args.max_blocked_minutes),
    }

    stale: list[dict[str, Any]] = []
    auto_blocked_ids: list[str] = []
    changed = False

    for item in q["items"]:
        status = item.get("status")
        threshold = thresholds.get(status)
        if threshold is None:
            continue

        updated_at = item.get("updated_at") or item.get("created_at")
        if not updated_at:
            continue
        try:
            updated = _parse_iso(str(updated_at))
        except Exception:
            continue

        age_minutes = int((now - updated).total_seconds() // 60)
        if age_minutes < threshold:
            continue

        record = {
            "id": item.get("id"),
            "title": item.get("title", ""),
            "status": status,
            "age_minutes": age_minutes,
            "threshold_minutes": threshold,
            "updated_at": updated.isoformat(),
        }
        stale.append(record)

        if args.auto_block and status in {"in_progress", "review"}:
            reason = f"[watchdog] stale {status} task (age={age_minutes}m threshold={threshold}m)"
            existing_reason = (item.get("blocked_reason") or "").strip()
            if existing_reason:
                if reason not in existing_reason:
                    item["blocked_reason"] = f"{existing_reason}; {reason}"
            else:
                item["blocked_reason"] = reason
            _move(item, "blocked")
            auto_blocked_ids.append(str(item.get("id", "")))
            changed = True

    if changed:
        _save(path, q)

    return {
        "ok": True,
        "path": str(path),
        "checked": len(q["items"]),
        "stale_count": len(stale),
        "auto_blocked_count": len(auto_blocked_ids),
        "stale": stale,
        "auto_blocked_ids": auto_blocked_ids,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="OpenClaw task queue manager")
    p.add_argument("--vault-root", default=default_vault_root())
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_init = sub.add_parser("init")
    s_init.add_argument("--force", action="store_true")
    s_init.set_defaults(func=cmd_init)

    s_add = sub.add_parser("add")
    s_add.add_argument("--title", required=True)
    s_add.add_argument("--description", default="")
    s_add.add_argument("--priority", default="p2", choices=sorted(PRIORITY_ORDER.keys()))
    s_add.add_argument("--owner", default="main")
    s_add.add_argument("--work-type", choices=sorted(WORK_TYPES))
    s_add.add_argument("--impact", type=int, default=DEFAULT_IMPACT, choices=range(MIN_IMPACT, MAX_IMPACT + 1))
    s_add.add_argument("--due-at", default="")
    s_add.set_defaults(func=cmd_add)

    s_list = sub.add_parser("list")
    s_list.add_argument("--status", choices=sorted(STATUSES))
    s_list.add_argument("--include-score", action="store_true")
    s_list.set_defaults(func=cmd_list)

    s_next = sub.add_parser("next")
    s_next.add_argument("--claim", action="store_true")
    s_next.add_argument("--owner", default="main")
    s_next.set_defaults(func=cmd_next)

    s_move = sub.add_parser("move")
    s_move.add_argument("--id", required=True)
    s_move.add_argument("--to-status", required=True, choices=sorted(STATUSES))
    s_move.add_argument("--blocked-reason")
    s_move.add_argument("--artifact", action="append", default=[])
    s_move.add_argument("--command", action="append", default=[])
    s_move.add_argument("--pass-fail-summary")
    s_move.add_argument("--changed-file", action="append", default=[])
    s_move.add_argument("--work-type", choices=sorted(WORK_TYPES))
    s_move.add_argument("--impact", type=int, choices=range(MIN_IMPACT, MAX_IMPACT + 1))
    s_move.add_argument("--due-at")
    s_move.set_defaults(func=cmd_move)

    s_stats = sub.add_parser("stats")
    s_stats.set_defaults(func=cmd_stats)

    s_watch = sub.add_parser("watchdog")
    s_watch.add_argument("--max-in-progress-minutes", type=int, default=180)
    s_watch.add_argument("--max-review-minutes", type=int, default=120)
    s_watch.add_argument("--max-blocked-minutes", type=int, default=1440)
    s_watch.add_argument("--auto-block", action="store_true")
    s_watch.set_defaults(func=cmd_watchdog)
    return p


def main(argv: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
    except Exception as exc:
        payload = {"ok": False, "error": str(exc)}
        print(json.dumps(payload, indent=2))
        return 2

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    if args.cmd == "stats":
        print(f"total={result['total']} counts={result['counts']}")
    elif args.cmd == "list":
        print(f"count={result['count']}")
        for item in result["items"]:
            print(f"- {item['id']} [{item['status']}/{item.get('priority','p2')}] {item['title']}")
    elif args.cmd == "next":
        t = result.get("task")
        if not t:
            print("no ready tasks")
        else:
            print(f"next={t['id']} [{t['status']}] {t['title']}")
    else:
        print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
