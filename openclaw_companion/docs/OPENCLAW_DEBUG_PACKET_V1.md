# OpenClaw Debug Packet v1 (Web + Android)

Purpose:
- Produce a deterministic, AI-readable debug bundle for incident triage.
- Make the same workflow callable by OpenClaw, Codex, and Claude.

## What it writes

Default output root:
- `evals/reports/debug_packets_v1/`

Per run:
- `run-<timestamp>-<agent>/packet.json`
- `run-<timestamp>-<agent>/packet.md`
- `run-<timestamp>-<agent>/commands/*.stdout.log`
- `run-<timestamp>-<agent>/commands/*.stderr.log`
- `run-<timestamp>-<agent>/artifacts/`

Latest pointers:
- `evals/reports/debug_packets_v1/latest.json`
- `evals/reports/debug_packets_v1/latest.md`

Retention:
- Old run folders older than `--retention-days` are pruned (default: `7`).

## Install shared wrappers (all agents)

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
bash scripts/install_debug_packet_wrappers.sh
```

Wrappers created in `~/bin`:
- `debug-packet`
- `debug-packet-openclaw`
- `debug-packet-codex`
- `debug-packet-claude`

All wrappers call the same collector:
- `python3 scripts/openclaw_debug_packet.py`

## Common usage

### 1) Web + Android packet in one run

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
debug-packet \
  --platform both \
  --agent openclaw \
  --issue "Login fails after submit and app freezes" \
  --repo-root "$APP_REPO_ROOT" \
  --command "flutter test" \
  --command "flutter analyze" \
  --web-artifact-dir "$APP_REPO_ROOT/test-results/openclaw-ui/latest" \
  --android-logcat-file /tmp/latest-logcat.txt \
  --retention-days 7 \
  --json
```

### 2) Android-only (live adb capture disabled)

```bash
debug-packet-claude \
  --platform android \
  --agent claude \
  --issue "Crash on startup" \
  --repo-root "$APP_REPO_ROOT" \
  --android-logcat-file /tmp/crash.log \
  --skip-adb-capture \
  --json
```

### 3) Web-only from Codex

```bash
debug-packet-codex \
  --platform web \
  --agent codex \
  --issue "UI mismatch on PVP page" \
  --repo-root "$APP_REPO_ROOT" \
  --web-artifact-dir "$APP_REPO_ROOT/test-results/openclaw-ui/latest" \
  --json
```

## Notes

- Command output and copied text artifacts are redacted for common secret/token patterns.
- `diagnostics.key_error_lines` is extracted from command/output logs to speed up model triage.
- If `adb` is unavailable, Android live capture is skipped with a warning and packet generation still succeeds.

## Enforcement Mode (OpenClaw + Codex)

### 1) Install OpenClaw `/debug_packet` skill

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
bash scripts/install_openclaw_debug_packet_skill.sh
```

This installs:
- `openclaw_skills/debug-packet/SKILL.md` -> `~/.openclaw/skills/debug-packet/SKILL.md`
- `openclaw_skills/auto_pilot/SKILL.md` -> `~/.openclaw/skills/auto_pilot/SKILL.md`
- `openclaw_skills/debugger/SKILL.md` -> `~/.openclaw/skills/debugger/SKILL.md`

Then invoke from Telegram/TUI:

```text
/auto_pilot on
/auto_pilot off
/auto_pilot status
/debugger Login freeze report
/debug_packet cd "${OPENCLAW_REPO_ROOT:-$PWD}" && debug-packet-openclaw --platform both --agent openclaw --issue "Login freeze report" --repo-root "$APP_REPO_ROOT" --retention-days 7 --json
```

Note:
- Telegram command names use letters/numbers/underscores. Use `/auto_pilot`, not `/auto-pilot`.

### 2) Queue hard gate for bug tasks

`scripts/openclaw_task_queue.py` now enforces:
- `review/done` for bug tasks requires debug packet artifact path:
  - `.../debug_packets_v1/.../packet.json` (or `latest.json`)

If missing, transition fails with:
- `E_DEBUG_PACKET_REQUIRED`

### 3) Hourly audit reminder (Telegram)

Run script manually:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_debug_packet_audit.py \
  --window-minutes 60 \
  --agent main \
  --failure-threshold 1 \
  --error-lines-threshold 10 \
  --max-packet-age-minutes 180 \
  --expected-packet-agent openclaw \
  --notify-telegram \
  --telegram-target 7697501492 \
  --json
```

Behavior:
- If autopilot mode is not `autonomous`, this audit returns a no-op result and exits cleanly.
- If mode is `autonomous` and failures spike without a fresh packet, it sends an enforcement reminder.
