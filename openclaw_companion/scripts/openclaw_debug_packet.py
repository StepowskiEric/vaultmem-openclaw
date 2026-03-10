#!/usr/bin/env python3
"""Build AI-readable debug packets for web and Android app incidents."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_OUT_DIR = Path("evals/reports/debug_packets_v1")
DEFAULT_RETENTION_DAYS = 7
TEXT_EXTENSIONS = {
    ".txt",
    ".log",
    ".json",
    ".md",
    ".yaml",
    ".yml",
    ".xml",
    ".html",
    ".csv",
    ".dart",
    ".gradle",
}
ERROR_LINE_RE = re.compile(r"(error|exception|fatal|stack\s*trace|fluttererror|assertion failed)", re.IGNORECASE)

_REDACTION_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)([^\s\"']+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(api[_-]?key\s*[:=]\s*)([^\s\"']+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(access[_-]?token\s*[:=]\s*)([^\s\"']+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(refresh[_-]?token\s*[:=]\s*)([^\s\"']+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(password\s*[:=]\s*)([^\s\"']+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(secret\s*[:=]\s*)([^\s\"']+)"), r"\1[REDACTED]"),
]


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _safe_slug(value: str) -> str:
    compact = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip())
    compact = compact.strip("-._")
    return compact or "debug-packet"


def _redact(text: str) -> str:
    if not text:
        return text
    out = text
    for rule, replacement in _REDACTION_RULES:
        out = rule.sub(replacement, out)
    return out


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _is_text_file(path: Path) -> bool:
    if path.suffix.lower() in TEXT_EXTENSIONS:
        return True
    try:
        sample = path.read_bytes()[:2048]
    except OSError:
        return False
    if b"\0" in sample:
        return False
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _copy_path(src: Path, dst: Path) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "source": str(src),
        "dest": str(dst),
        "status": "copied",
        "type": "file" if src.is_file() else "directory",
    }
    if not src.exists():
        entry["status"] = "missing"
        return entry

    if src.is_dir():
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        return entry

    dst.parent.mkdir(parents=True, exist_ok=True)
    if _is_text_file(src):
        text = src.read_text(encoding="utf-8", errors="replace")
        _write_text(dst, _redact(text))
    else:
        shutil.copy2(src, dst)
    return entry


def _run_shell_command(command: str, *, cwd: Path, timeout_sec: int, command_idx: int, command_dir: Path) -> dict[str, Any]:
    started = time.perf_counter()
    proc = subprocess.run(
        ["/bin/bash", "-lc", command],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        timeout=timeout_sec,
    )
    duration_ms = int((time.perf_counter() - started) * 1000)

    stdout_clean = _redact(proc.stdout)
    stderr_clean = _redact(proc.stderr)

    stdout_path = command_dir / f"cmd-{command_idx:02d}.stdout.log"
    stderr_path = command_dir / f"cmd-{command_idx:02d}.stderr.log"
    _write_text(stdout_path, stdout_clean)
    _write_text(stderr_path, stderr_clean)

    return {
        "id": command_idx,
        "command": command,
        "exit_code": proc.returncode,
        "duration_ms": duration_ms,
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
        "stdout_preview": stdout_clean.strip()[:1500],
        "stderr_preview": stderr_clean.strip()[:1500],
        "success": proc.returncode == 0,
    }


def _run_adb_text(args: list[str], *, timeout_sec: int) -> dict[str, Any]:
    started = time.perf_counter()
    proc = subprocess.run(args, text=True, capture_output=True, timeout=timeout_sec)
    duration_ms = int((time.perf_counter() - started) * 1000)
    return {
        "command": " ".join(args),
        "exit_code": proc.returncode,
        "duration_ms": duration_ms,
        "stdout": _redact(proc.stdout),
        "stderr": _redact(proc.stderr),
        "success": proc.returncode == 0,
    }


def _collect_web_artifacts(web_dir: Path, artifact_dir: Path) -> dict[str, Any]:
    expected = [
        "screenshot.png",
        "snapshot.json",
        "errors.json",
        "console.log",
        "network.json",
        "dom.html",
    ]
    copied: list[dict[str, Any]] = []
    warnings: list[str] = []

    if not web_dir.exists() or not web_dir.is_dir():
        return {
            "web_artifact_dir": str(web_dir),
            "status": "missing",
            "copied": copied,
            "warnings": [f"web artifact directory not found: {web_dir}"],
        }

    web_dst = artifact_dir / "web"
    web_dst.mkdir(parents=True, exist_ok=True)
    for name in expected:
        src = web_dir / name
        dst = web_dst / name
        entry = _copy_path(src, dst)
        if entry["status"] == "missing":
            warnings.append(f"missing web artifact: {name}")
        copied.append(entry)

    return {
        "web_artifact_dir": str(web_dir),
        "status": "ok",
        "copied": copied,
        "warnings": warnings,
    }


def _collect_android_artifacts(
    *,
    artifact_dir: Path,
    android_logcat_file: Path | None,
    adb_serial: str | None,
    logcat_lines: int,
    skip_adb_capture: bool,
    timeout_sec: int,
) -> dict[str, Any]:
    copied: list[dict[str, Any]] = []
    warnings: list[str] = []
    commands: list[dict[str, Any]] = []

    android_dst = artifact_dir / "android"
    android_dst.mkdir(parents=True, exist_ok=True)

    if android_logcat_file is not None:
        copied.append(_copy_path(android_logcat_file, android_dst / "provided-logcat.log"))

    adb_path = shutil.which("adb")
    if skip_adb_capture:
        warnings.append("adb capture skipped by flag")
        return {
            "status": "partial",
            "copied": copied,
            "commands": commands,
            "warnings": warnings,
            "adb_detected": bool(adb_path),
        }

    if not adb_path:
        warnings.append("adb not found in PATH; skipped live Android capture")
        return {
            "status": "partial",
            "copied": copied,
            "commands": commands,
            "warnings": warnings,
            "adb_detected": False,
        }

    base = [adb_path]
    if adb_serial:
        base += ["-s", adb_serial]

    logcat_cmd = base + ["logcat", "-d", "-t", str(logcat_lines)]
    logcat_result = _run_adb_text(logcat_cmd, timeout_sec=timeout_sec)
    commands.append({k: v for k, v in logcat_result.items() if k not in {"stdout", "stderr"}})
    _write_text(android_dst / "logcat-live.log", (logcat_result["stdout"] + "\n" + logcat_result["stderr"]).strip() + "\n")

    top_cmd = base + ["shell", "dumpsys", "activity", "top"]
    top_result = _run_adb_text(top_cmd, timeout_sec=timeout_sec)
    commands.append({k: v for k, v in top_result.items() if k not in {"stdout", "stderr"}})
    _write_text(android_dst / "activity-top.txt", (top_result["stdout"] + "\n" + top_result["stderr"]).strip() + "\n")

    screenshot_path = android_dst / "screenshot.png"
    screenshot_cmd = base + ["exec-out", "screencap", "-p"]
    started = time.perf_counter()
    with screenshot_path.open("wb") as handle:
        shot_proc = subprocess.run(screenshot_cmd, stdout=handle, stderr=subprocess.PIPE, timeout=timeout_sec)
    shot_duration = int((time.perf_counter() - started) * 1000)
    commands.append(
        {
            "command": " ".join(screenshot_cmd),
            "exit_code": shot_proc.returncode,
            "duration_ms": shot_duration,
            "stderr_preview": _redact((shot_proc.stderr or b"").decode("utf-8", errors="replace")[:800]),
            "success": shot_proc.returncode == 0,
        }
    )
    if shot_proc.returncode != 0:
        warnings.append("failed to capture Android screenshot via adb")

    status = "ok"
    if any(not c.get("success", False) for c in commands):
        status = "partial"

    return {
        "status": status,
        "copied": copied,
        "commands": commands,
        "warnings": warnings,
        "adb_detected": True,
    }


def _extract_error_lines(paths: list[Path], *, max_lines: int) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for path in paths:
        if not path.exists() or not path.is_file() or not _is_text_file(path):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            clean = line.strip()
            if not clean:
                continue
            if ERROR_LINE_RE.search(clean) is None:
                continue
            norm = clean[:1000]
            if norm in seen:
                continue
            seen.add(norm)
            output.append(norm)
            if len(output) >= max_lines:
                return output
    return output


def _write_markdown(report: dict[str, Any], md_path: Path) -> None:
    req = report.get("request", {})
    env = report.get("environment", {})
    artifacts = report.get("artifacts", {})
    diagnostics = report.get("diagnostics", {})
    commands = report.get("commands", [])

    lines: list[str] = [
        "# Debug Packet v1",
        "",
        "## Request",
        f"- run_id: `{report.get('run_id')}`",
        f"- generated_at: `{report.get('generated_at')}`",
        f"- agent: `{req.get('agent')}`",
        f"- platform: `{req.get('platform')}`",
        f"- issue: `{req.get('issue')}`",
        "",
        "## Environment",
        f"- hostname: `{env.get('hostname')}`",
        f"- os: `{env.get('os')}`",
        f"- python: `{env.get('python')}`",
        f"- repo_root: `{env.get('repo_root')}`",
        f"- git_commit: `{env.get('git_commit')}`",
        "",
        "## Commands",
    ]

    if not commands:
        lines.append("- none")
    else:
        for item in commands:
            lines.extend(
                [
                    f"- `[{item.get('id')}]` `{item.get('command')}` -> exit `{item.get('exit_code')}` ({item.get('duration_ms')} ms)",
                    f"  - stdout: `{item.get('stdout_path')}`",
                    f"  - stderr: `{item.get('stderr_path')}`",
                ]
            )

    lines.extend(
        [
            "",
            "## Diagnostics",
            f"- warning_count: `{len(diagnostics.get('warnings', []))}`",
            f"- error_line_count: `{len(diagnostics.get('key_error_lines', []))}`",
        ]
    )

    for warning in diagnostics.get("warnings", []):
        lines.append(f"- warning: `{warning}`")

    if diagnostics.get("key_error_lines"):
        lines.append("")
        lines.append("### Key Error Lines")
        for line in diagnostics["key_error_lines"]:
            lines.append(f"- `{line}`")

    lines.extend(
        [
            "",
            "## Artifacts",
            f"- packet_dir: `{artifacts.get('packet_dir')}`",
            f"- json: `{artifacts.get('json_path')}`",
            f"- latest_json: `{artifacts.get('latest_json_path')}`",
            f"- latest_md: `{artifacts.get('latest_md_path')}`",
        ]
    )

    _write_text(md_path, "\n".join(lines).rstrip() + "\n")


def _git_commit(repo_root: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            text=True,
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    value = proc.stdout.strip()
    return value if value else None


def _prune_old_runs(out_dir: Path, *, retention_days: int, keep_dir: Path) -> list[str]:
    cutoff = _utc_now() - dt.timedelta(days=max(retention_days, 0))
    deleted: list[str] = []
    for child in out_dir.iterdir():
        if child == keep_dir:
            continue
        if not child.is_dir() or not child.name.startswith("run-"):
            continue
        mtime = dt.datetime.fromtimestamp(child.stat().st_mtime, tz=dt.timezone.utc)
        if mtime >= cutoff:
            continue
        shutil.rmtree(child)
        deleted.append(str(child))
    return deleted


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Collect a debug packet for web and/or Android incidents.")
    parser.add_argument("--issue", default="unspecified issue", help="Short incident description.")
    parser.add_argument("--agent", default="unknown", help="Agent identity (openclaw/codex/claude/etc).")
    parser.add_argument("--platform", choices=["web", "android", "both"], default="both")
    parser.add_argument("--repo-root", default=".", help="Repository root used for command execution context.")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="Output directory for packet artifacts.")
    parser.add_argument("--retention-days", type=int, default=DEFAULT_RETENTION_DAYS)
    parser.add_argument("--command", action="append", default=[], help="Command to run and capture (repeatable).")
    parser.add_argument("--command-timeout-sec", type=int, default=240)
    parser.add_argument("--artifact", action="append", default=[], help="Extra artifact path to include (repeatable).")
    parser.add_argument("--web-artifact-dir", help="Directory that already contains web debug artifacts.")
    parser.add_argument("--android-logcat-file", help="Optional path to pre-captured logcat output.")
    parser.add_argument("--adb-serial", help="Optional adb serial for Android capture.")
    parser.add_argument("--android-logcat-lines", type=int, default=400)
    parser.add_argument("--skip-adb-capture", action="store_true")
    parser.add_argument("--max-error-lines", type=int, default=40)
    parser.add_argument("--json", action="store_true", help="Emit full JSON report to stdout.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    ns = parser.parse_args(argv)

    repo_root = Path(ns.repo_root).expanduser().resolve()
    out_dir = Path(ns.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    now = _utc_now()
    run_id = f"run-{now.strftime('%Y%m%dT%H%M%SZ')}-{_safe_slug(ns.agent)}"
    packet_dir = out_dir / run_id
    command_dir = packet_dir / "commands"
    artifact_dir = packet_dir / "artifacts"
    command_dir.mkdir(parents=True, exist_ok=True)
    artifact_dir.mkdir(parents=True, exist_ok=True)

    warnings: list[str] = []
    command_results: list[dict[str, Any]] = []
    for idx, command in enumerate(ns.command, start=1):
        try:
            result = _run_shell_command(
                command,
                cwd=repo_root,
                timeout_sec=max(ns.command_timeout_sec, 5),
                command_idx=idx,
                command_dir=command_dir,
            )
        except subprocess.TimeoutExpired:
            timeout_stdout = command_dir / f"cmd-{idx:02d}.stdout.log"
            timeout_stderr = command_dir / f"cmd-{idx:02d}.stderr.log"
            _write_text(timeout_stdout, "")
            _write_text(timeout_stderr, "command timed out\n")
            result = {
                "id": idx,
                "command": command,
                "exit_code": 124,
                "duration_ms": ns.command_timeout_sec * 1000,
                "stdout_path": str(timeout_stdout),
                "stderr_path": str(timeout_stderr),
                "stdout_preview": "",
                "stderr_preview": "command timed out",
                "success": False,
            }
            warnings.append(f"command timeout: {command}")
        except OSError as exc:
            failure_stdout = command_dir / f"cmd-{idx:02d}.stdout.log"
            failure_stderr = command_dir / f"cmd-{idx:02d}.stderr.log"
            _write_text(failure_stdout, "")
            _write_text(failure_stderr, _redact(str(exc)) + "\n")
            result = {
                "id": idx,
                "command": command,
                "exit_code": 127,
                "duration_ms": 0,
                "stdout_path": str(failure_stdout),
                "stderr_path": str(failure_stderr),
                "stdout_preview": "",
                "stderr_preview": _redact(str(exc)),
                "success": False,
            }
            warnings.append(f"command failed to start: {command}")
        command_results.append(result)

    copied_artifacts: list[dict[str, Any]] = []
    for idx, raw in enumerate(ns.artifact, start=1):
        src = Path(raw).expanduser().resolve()
        dst = artifact_dir / f"extra-{idx:02d}-{src.name}"
        copied_artifacts.append(_copy_path(src, dst))

    web_summary: dict[str, Any] | None = None
    android_summary: dict[str, Any] | None = None

    if ns.platform in {"web", "both"} and ns.web_artifact_dir:
        web_summary = _collect_web_artifacts(Path(ns.web_artifact_dir).expanduser().resolve(), artifact_dir)
        warnings.extend(web_summary.get("warnings", []))

    if ns.platform in {"android", "both"}:
        android_summary = _collect_android_artifacts(
            artifact_dir=artifact_dir,
            android_logcat_file=Path(ns.android_logcat_file).expanduser().resolve() if ns.android_logcat_file else None,
            adb_serial=ns.adb_serial,
            logcat_lines=max(ns.android_logcat_lines, 50),
            skip_adb_capture=bool(ns.skip_adb_capture),
            timeout_sec=max(ns.command_timeout_sec, 10),
        )
        warnings.extend(android_summary.get("warnings", []))

    text_paths_for_errors: list[Path] = []
    for cmd in command_results:
        text_paths_for_errors.append(Path(cmd["stdout_path"]))
        text_paths_for_errors.append(Path(cmd["stderr_path"]))

    def _collect_paths(entries: list[dict[str, Any]]) -> None:
        for row in entries:
            if row.get("status") != "copied":
                continue
            path = Path(str(row.get("dest")))
            if path.is_dir():
                for sub in path.rglob("*"):
                    if sub.is_file():
                        text_paths_for_errors.append(sub)
            elif path.is_file():
                text_paths_for_errors.append(path)

    _collect_paths(copied_artifacts)
    if web_summary:
        _collect_paths(web_summary.get("copied", []))
    if android_summary:
        _collect_paths(android_summary.get("copied", []))
        android_dir = artifact_dir / "android"
        if android_dir.exists():
            for sub in android_dir.rglob("*"):
                if sub.is_file():
                    text_paths_for_errors.append(sub)

    key_error_lines = _extract_error_lines(text_paths_for_errors, max_lines=max(ns.max_error_lines, 1))

    latest_json = out_dir / "latest.json"
    latest_md = out_dir / "latest.md"
    packet_json = packet_dir / "packet.json"
    packet_md = packet_dir / "packet.md"

    report: dict[str, Any] = {
        "version": 1,
        "generated_at": now.isoformat(),
        "run_id": run_id,
        "request": {
            "issue": ns.issue,
            "agent": ns.agent,
            "platform": ns.platform,
            "repo_root": str(repo_root),
            "commands_requested": list(ns.command),
            "artifacts_requested": list(ns.artifact),
            "web_artifact_dir": ns.web_artifact_dir,
            "android_logcat_file": ns.android_logcat_file,
        },
        "environment": {
            "hostname": socket.gethostname(),
            "os": platform.platform(),
            "python": sys.version.split()[0],
            "repo_root": str(repo_root),
            "cwd": str(Path.cwd()),
            "git_commit": _git_commit(repo_root),
        },
        "commands": command_results,
        "collectors": {
            "web": web_summary,
            "android": android_summary,
        },
        "artifacts": {
            "packet_dir": str(packet_dir),
            "command_dir": str(command_dir),
            "artifact_dir": str(artifact_dir),
            "json_path": str(packet_json),
            "md_path": str(packet_md),
            "latest_json_path": str(latest_json),
            "latest_md_path": str(latest_md),
            "extra_artifacts": copied_artifacts,
        },
        "diagnostics": {
            "warnings": sorted(set(warnings)),
            "key_error_lines": key_error_lines,
            "command_failure_count": sum(1 for c in command_results if not c.get("success", False)),
        },
    }

    _write_text(packet_json, json.dumps(report, indent=2) + "\n")
    _write_markdown(report, packet_md)
    _write_text(latest_json, json.dumps(report, indent=2) + "\n")
    _write_text(latest_md, packet_md.read_text(encoding="utf-8"))

    deleted = _prune_old_runs(out_dir, retention_days=max(ns.retention_days, 0), keep_dir=packet_dir)
    report["artifacts"]["retention_deleted"] = deleted

    # Re-write after retention metadata update.
    _write_text(packet_json, json.dumps(report, indent=2) + "\n")
    _write_text(latest_json, json.dumps(report, indent=2) + "\n")

    if ns.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            "\n".join(
                [
                    f"status: ok",
                    f"run_id: {run_id}",
                    f"packet_json: {packet_json}",
                    f"packet_md: {packet_md}",
                    f"warnings: {len(report['diagnostics']['warnings'])}",
                    f"command_failures: {report['diagnostics']['command_failure_count']}",
                ]
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
