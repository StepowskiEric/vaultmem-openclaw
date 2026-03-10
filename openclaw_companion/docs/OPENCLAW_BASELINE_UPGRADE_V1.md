# OpenClaw Baseline Upgrade v1

This package gives you a repeatable baseline quality loop:

1. score daily objective-completion efficiency,
2. track failure signals from hooks,
3. produce a weekly leaderboard trend.

## What it accomplishes

- Turns "agent feels better/worse" into numeric gates.
- Gives nightly PASS/FAIL signals before quality drifts too far.
- Surfaces weekly hotspots (which metrics fail most often).
- Keeps artifacts (`.json` + `.md`) for regression history.

## Files

- Benchmark schema: `evals/datasets/openclaw_baseline_benchmark_v1.json`
- Baseline snapshot: `evals/baselines/openclaw_baseline_v1.json`
- Nightly scorer/runner: `scripts/openclaw_baseline_eval.py`
- Weekly leaderboard: `scripts/openclaw_weekly_leaderboard.py`
- Hook pack: `hooks/baseline-failure-log/`
- Hook installer: `scripts/install_baseline_failure_hook.sh`

## 1) Install the hook

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
bash scripts/install_baseline_failure_hook.sh
```

Validate:

```bash
openclaw hooks list --json
```

Trigger a few command events (`/new`, `/stop`) and confirm:

```bash
tail -n 20 ~/.openclaw/workspace/memory/baseline_failure_events.jsonl
```

## 2) Run baseline eval once

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_baseline_eval.py \
  --window-minutes 1440 \
  --agent main \
  --out-dir evals/reports/baseline_v1
```

Artifacts:

- `evals/reports/baseline_v1/latest.json`
- `evals/reports/baseline_v1/latest.md`

## 3) Set or refresh baseline snapshot

Run this after a known-good day:

```bash
cd "${OPENCLAW_REPO_ROOT:-/path/to/vaultmem-openclaw}"
python3 scripts/openclaw_baseline_eval.py \
  --window-minutes 1440 \
  --agent main \
  --out-dir evals/reports/baseline_v1 \
  --update-baseline
```

## 4) Add nightly cron regression (with Telegram summary)

```bash
openclaw cron add \
  --name baseline-nightly-regression \
  --description "Daily baseline quality and efficiency regression gate" \
  --cron "0 2 * * *" \
  --tz "America/New_York" \
  --session isolated \
  --announce \
  --channel telegram \
  --to 7697501492 \
  --message "In \$OPENCLAW_REPO_ROOT run python3 scripts/openclaw_baseline_eval.py --window-minutes 1440 --agent main --out-dir evals/reports/baseline_v1 --fail-on-regression and then report status, score_pct, completion_rate, failure_rate, hook_failure_signals_24h, latest_json path, latest_md path."
```

## 5) Add weekly leaderboard cron

```bash
openclaw cron add \
  --name baseline-weekly-leaderboard \
  --description "Weekly baseline leaderboard and failure hotspots" \
  --cron "15 9 * * 1" \
  --tz "America/New_York" \
  --session isolated \
  --announce \
  --channel telegram \
  --to 7697501492 \
  --message "In \$OPENCLAW_REPO_ROOT run python3 scripts/openclaw_weekly_leaderboard.py --reports-dir evals/reports/baseline_v1 --days 7 --json-out evals/reports/baseline_v1/weekly-leaderboard.json --md-out evals/reports/baseline_v1/weekly-leaderboard.md and then report run_count, pass_rate, avg_score_pct, top 3 runs, top failure hotspot metrics."
```

## 6) Validate cron and recent runs

```bash
openclaw cron list --json
```

For each job id:

```bash
openclaw cron run <JOB_ID> --expect-final --timeout 240000
openclaw cron runs --id <JOB_ID> --limit 3
```

## Benchmark schema tuning

Edit `evals/datasets/openclaw_baseline_benchmark_v1.json`:

- `target`: best-in-class value.
- `pass`: minimum acceptable value.
- `fail`: hard-fail cutoff.
- `weight`: importance in final weighted score.
- `gates.minimum_runs_started`: minimum completed prompt cycles required before judging regression.

Direction rules:

- `higher`: target >= pass >= fail
- `lower`: target <= pass <= fail
