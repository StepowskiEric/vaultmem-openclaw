# OpenClaw Operations Runbook (Example Deployment)

This document is deployment-specific operator guidance. It is not required to use the core memory system in this repository.

This is the single source of truth for your day-to-day OpenClaw workflow.

## 1) What We Decided

### Runtime model
- Keep OpenClaw gateway always-on as a user service.
- Use `openclaw-dev` (`tmux`) for active work:
  - pane 1: `openclaw tui`
  - pane 2: health/logs
  - pane 3: Flutter commands

### Browser automation mode
- Use managed browser profile `openclaw` only.
- Do not rely on `chrome` extension fallback for Flutter automation.

### Telegram approval policy
Current behavior is destructive-only deny; routine commands run without prompts.

Live policy snapshot (from `~/.openclaw/exec-approvals.json`):
- `defaults.ask = "off"`
- `agents.main.ask = "off"`
- destructive patterns are denied (e.g. `/usr/bin/rm *`, `/usr/bin/systemctl *`, `git reset --hard*`)

## 2) Daily Startup

```bash
source ~/.bashrc
openclaw-dev --check
openclaw-dev
```

If command not found:
```bash
source ~/.bashrc
hash -r
command -v openclaw-dev
```

## 3) Flutter UI Check (Login-safe)

### Start app (if needed)
```bash
cd "${APP_REPO_ROOT:-/path/to/app}"
flutter build web --web-renderer canvaskit
npx serve -s build/web -l 5000
```

### Run UI review with deterministic auth
```bash
cd "${APP_REPO_ROOT:-/path/to/app}"
scripts/openclaw_ui_review.sh \
  --url http://localhost:5000/#/pvp \
  --auth-email test+ui@example.com \
  --auth-password TestPass123!
```

Artifacts are written to:
- `test-results/openclaw-ui/<timestamp>/`

Required files:
- `screenshot.png`
- `snapshot.json`
- `errors.json`

## 4) Prompt Templates For OpenClaw

### A) Check app UI
Use this exact prompt in TUI/Telegram:

`Use browser profile openclaw only. Run scripts/dev-setup.sh, then run scripts/openclaw_ui_review.sh --url http://localhost:5000/#/pvp --auth-email test+ui@example.com --auth-password TestPass123! from $APP_REPO_ROOT. The review script auto-dismisses accessibility overlays if detected. Return: 1) test commands + pass/fail, 2) latest artifact directory, 3) screenshot.png path, 4) errors.json summary, 5) concrete UI fixes needed.`

### B) After fixes, re-check UI
`Re-run the same flutter-ui-review command and compare with previous screenshot. Report what changed and whether any required elements are still missing.`

## 5) Browser Failure Recovery

If you see:
- `Can't reach the OpenClaw browser control service`
- or stale click errors like `Cannot read properties of null (reading 'click')`

Run:
```bash
openclaw browser --browser-profile openclaw start
openclaw browser --browser-profile openclaw status --json
```

Expected:
- `"running": true`
- `"cdpReady": true`

Then rerun `openclaw_ui_review.sh`.

## 6) tmux Commands You Actually Need

- detach: `Ctrl+b d`
- reattach: `tmux attach -t openclaw-dev`
- list sessions: `tmux ls`
- switch panes: `Ctrl+b` then arrow keys
- zoom pane: `Ctrl+b z`

## 7) Quick Verification Checklist

```bash
openclaw gateway status --json
openclaw browser --browser-profile openclaw status --json
~/bin/check-agent-stack
```

All three should be healthy before major UI debugging passes.

## 8) Notes

- `Unknown subagent id: ...` in TUI is a UI parsing artifact; not a Flutter app failure.
- Keep OpenClaw prompts explicit: require artifact paths and error summaries every run.

## 9) Usage Report Contract (PM + Coder Capacity Tracking)

Use this to decide when to add a QA role.

### Command (last 24h)

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_usage_report.py --window-minutes 1440 --agent main
```

### MiniMax quota check (300 prompts / 5h)

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_usage_report.py \
  --window-minutes 300 \
  --agent main \
  --prompt-limit 300 \
  --prompt-window-minutes 300
```

### JSON command (automation/cron friendly)

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_usage_report.py --window-minutes 1440 --agent main --json
```

### Required fields to watch

- `token_usage.input_tokens`
- `token_usage.output_tokens`
- `runtime.tasks_completed`
- `runtime.failures`
- `runtime.duration_ms_sum`
- `quota_estimate.prompts_estimated_in_window`
- `quota_estimate.utilization_pct_of_limit`
- `quota_estimate.projected_over_limit`
- `log_coverage.window_fully_covered`

If `window_fully_covered=false`, raise `--log-limit` (for example `--log-limit 10000`) before making staffing decisions.

## 10) Daily Telegram Usage Automation

Configured cron job:
- `name`: `daily-minimax-usage-report`
- `id`: `b8254969-f32c-4c73-bc81-2f68bd35c318`
- schedule: `0 9 * * *` (daily, local gateway timezone)
- delivery: Telegram `7697501492`

### Verify job config

```bash
openclaw cron list --json
```

### Run once now (manual validation)

```bash
openclaw cron run b8254969-f32c-4c73-bc81-2f68bd35c318 --expect-final --timeout 240000
openclaw cron runs --id b8254969-f32c-4c73-bc81-2f68bd35c318 --limit 3
```

### Pause/resume

```bash
openclaw cron disable b8254969-f32c-4c73-bc81-2f68bd35c318
openclaw cron enable b8254969-f32c-4c73-bc81-2f68bd35c318
```

## 11) Orchestrator Modes (Supervised vs Autonomous)

Autopilot state file:
- `~/.openclaw/autopilot_mode.json`

Slash commands available from Telegram/TUI:
- `/auto_pilot on` -> autonomous mode + enable orchestrator tick cron
- `/auto_pilot off` -> supervised mode + disable orchestrator tick cron
- `/auto_pilot status` -> show mode + orchestrator tick job state

Manual CLI equivalents:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_autopilot_ctl.py set --mode autonomous --json
python3 scripts/openclaw_autopilot_ctl.py set --mode supervised --json
python3 scripts/openclaw_autopilot_ctl.py status --json
python3 scripts/openclaw_autopilot_ctl.py sync --json
```

Stage-gate policy (required):
- Plan -> Build -> Verify -> Report -> Memory
- If `Verify` fails: stop and report blocker
- No completion claim without artifact paths

## 12) Failure Budget Auto-Pause (Item 3)

Guard script:
- `scripts/openclaw_failure_guard.py`
- Policy: if failure budget is exceeded while mode is `autonomous`, switch mode to `supervised` and alert Telegram.

Configured cron job:
- `name`: `autopilot-failure-guard`
- `id`: `8bed101f-0731-4c08-850d-f002b36ed6f1`
- schedule: `every 30m`

Manual check:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_failure_guard.py \
  --window-minutes 180 \
  --agent main \
  --failure-threshold 3 \
  --error-lines-threshold 20 \
  --notify-telegram \
  --telegram-target 7697501492 \
  --json
```

Cron verification:

```bash
openclaw cron runs --id 8bed101f-0731-4c08-850d-f002b36ed6f1 --limit 5
```

Notes:
- If mode is already `supervised`, guard reports `action_taken: none`.
- `deliveryStatus: not-delivered` on cron runs is expected when no explicit announce payload is delivered; rely on JSON `summary` + mode state for guard outcome.

## 13) Task Queue Source of Truth (Item 4)

Chosen source of truth:
- `${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}/_System/task_queue.json`
- managed only by: `scripts/openclaw_task_queue.py`

Do not split live task state across multiple systems.

### Status flow (strict)

- `backlog -> ready -> in_progress -> review -> done -> archived`
- allowed side paths:
  - `ready -> blocked`
  - `in_progress -> blocked`
  - `review -> blocked`
  - `blocked -> ready`
  - `in_progress -> ready` (re-queue)

### Core commands

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_task_queue.py --json init
python3 scripts/openclaw_task_queue.py --json add --title "Build X" --description "..." --priority p1
python3 scripts/openclaw_task_queue.py --json move --id <task_id> --to-status ready
python3 scripts/openclaw_task_queue.py --json next --claim --owner main
python3 scripts/openclaw_task_queue.py --json move --id <task_id> --to-status review --artifact /path/to/test-report.txt
python3 scripts/openclaw_task_queue.py --json move --id <task_id> --to-status done
python3 scripts/openclaw_task_queue.py --json stats
```

### OpenClaw slash flow

- `/queue_add`
- `/queue_next`
- `/queue_done`
- `/queue_update`

Each task execution must still follow:
- Plan -> Build -> Verify -> Report -> Memory

## 14) Artifact-First Completion Policy (Item 5)

Rule:
- A task is not complete unless evidence is attached.
- `done` requires: test/log/screenshot artifact path(s) + pass/fail summary + changed files.

Enforced in queue engine:
- `review` transition fails without `--artifact`
- `done` transition fails without:
  - `--artifact` (at least one)
  - `--pass-fail-summary`
  - `--changed-file` (at least one)

Recommended completion command:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_task_queue.py --json move \
  --id <task_id> \
  --to-status done \
  --artifact /path/to/test-report.txt \
  --artifact /path/to/screenshot.png \
  --pass-fail-summary "all tests passed; UI checks passed" \
  --changed-file lib/feature/widget.dart \
  --changed-file test/feature/widget_test.dart \
  --command "flutter test" \
  --command "scripts/openclaw_ui_review.sh --url http://localhost:5000/#/pvp"
```

## 15) Autonomous Tick Runner (Item 6)

Purpose:
- run one deterministic orchestrator cycle
- respect autopilot mode (`autonomous` only)
- claim one ready task
- write packet + prompt artifacts
- optional dispatch command hook

Command:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_orchestrator_tick.py \
  --repo-root "${OPENCLAW_REPO_ROOT:-$(pwd)}" \
  --vault-root "${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}" \
  --json
```

Behavior:
- mode `supervised` -> no-op
- mode `autonomous` + no ready tasks -> no-op
- mode `autonomous` + ready task -> writes:
  - `${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}/_System/orchestrator_packets/<timestamp>-<task_id>.json`
  - `${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}/_System/orchestrator_packets/<timestamp>-<task_id>.md`
  - `${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}/_System/orchestrator_packets/latest.json`
  - `${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}/_System/orchestrator_packets/latest.md`

Optional dispatch hook:

```bash
python3 scripts/openclaw_orchestrator_tick.py \
  --repo-root "${OPENCLAW_REPO_ROOT:-$(pwd)}" \
  --vault-root "${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}" \
  --execute-cmd 'echo "Dispatch task $ORCH_TASK_ID with prompt $ORCH_PROMPT_PATH"' \
  --json
```

If dispatch fails and `--requeue-on-dispatch-failure` is enabled (default), task is moved back to `ready`.

Default dispatch wrapper used by autopilot cron:
- `scripts/openclaw_orchestrator_dispatch.sh`
- Reads `ORCH_PROMPT_PATH` and executes:
  - `openclaw agent --agent main --message "<packet prompt>" --json`

### GitHub Issues as Queue Source

Use this to populate queue work from GitHub issues instead of manual JSON edits.

Manual sync:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_github_issue_sync.py \
  --repo <owner/repo> \
  --vault-root "${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}" \
  --owner main \
  --json
```

Behavior:
- creates missing queue tasks from open issues
- links existing tasks by map file or issue URL
- refreshes task metadata (priority/work_type/impact/due_at) for active statuses
- moves newly created tasks to `ready` by default

Autopilot integration:
- `/auto_pilot on <owner/repo>` updates the orchestrator tick cron payload to run GitHub sync before claiming next task.
- `/auto_pilot on` keeps current queue-only behavior (no GitHub sync).

## 16) Unified Debug Packet (Web + Android)

Use this when an agent needs an AI-readable debug bundle with logs, command output, screenshots, and key error lines.

Primary doc:
- `docs/OPENCLAW_DEBUG_PACKET_V1.md`

Install shared wrappers once:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
bash scripts/install_debug_packet_wrappers.sh
```

Run packet capture:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
debug-packet \
  --platform both \
  --agent openclaw \
  --issue "describe user report here" \
  --repo-root "${APP_REPO_ROOT:-/path/to/app}" \
  --web-artifact-dir "${APP_REPO_ROOT:-/path/to/app}/test-results/openclaw-ui/latest" \
  --retention-days 7 \
  --json
```

Artifacts are written under:
- `evals/reports/debug_packets_v1/`

## 17) Debug Packet Enforcement (Mandatory)

Goal:
- bug/regression/crash tasks cannot close without debug packet evidence.

Enforcement points:
- Queue gate: `scripts/openclaw_task_queue.py` blocks bug-task `review/done` without debug packet `packet.json` artifact.
- Audit script: `scripts/openclaw_debug_packet_audit.py` checks failure spikes and alerts Telegram if packet is stale/missing.
- OpenClaw skills:
  - `/auto_pilot on|off|status`
  - `/debugger <issue>`
  - `/debug_packet <full advanced command>`

Install `/debug_packet` skill:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
bash scripts/install_openclaw_debug_packet_skill.sh
```

Add hourly audit cron:

```bash
openclaw cron add \
  --name debug-packet-enforcement-audit \
  --description "Alert if failures occur without fresh debug packet" \
  --every \"1h\" \
  --session isolated \
  --announce \
  --channel telegram \
  --to 7697501492 \
  --model openrouter/openrouter/free \
  --message \"In \$OPENCLAW_REPO_ROOT run: python3 scripts/openclaw_debug_packet_audit.py --window-minutes 60 --agent main --failure-threshold 1 --error-lines-threshold 10 --max-packet-age-minutes 180 --expected-packet-agent openclaw --notify-telegram --telegram-target 7697501492 --json. Return one fenced json block only.\"
```

No-op behavior:
- If autopilot mode is not `autonomous`, the audit exits as no-op (`reason=mode_not_autonomous`).
