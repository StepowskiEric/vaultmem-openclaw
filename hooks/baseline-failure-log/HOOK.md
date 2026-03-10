---
name: baseline-failure-log
description: "Log command lifecycle signals for baseline reliability scoring."
homepage: https://docs.openclaw.ai/automation/hooks
metadata:
  openclaw:
    emoji: "📉"
    events:
      - command
---

# baseline-failure-log

Logs command lifecycle signals into a JSONL file for weekly reliability analysis.

## Why this hook exists

`openclaw_baseline_eval.py` scores daily efficiency and completion. This hook records extra failure signals from command events so regressions can be correlated to concrete runtime actions.

## Events

- `command`

## Output

JSONL file at:

- default: `~/.openclaw/workspace/memory/baseline_failure_events.jsonl`
- override with env var: `OPENCLAW_BASELINE_FAILURE_LOG`

Each line includes:

- `timestamp`
- `event`
- `action`
- `severity`
- `signal`
- `source`

## Failure signal policy

The hook marks `command:stop` and `command:reset` as severity `error` with signal `session_interruption`.
