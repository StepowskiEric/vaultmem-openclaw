#!/usr/bin/env bash
set -euo pipefail

OPENCLAW_BIN="${OPENCLAW_BIN:-$HOME/.npm-global/bin/openclaw}"
if [[ ! -x "${OPENCLAW_BIN}" ]]; then
  OPENCLAW_BIN="$(command -v openclaw || true)"
fi
if [[ -z "${OPENCLAW_BIN}" ]]; then
  echo "OpenClaw CLI not found. Set OPENCLAW_BIN or add openclaw to PATH." >&2
  exit 2
fi
TARGET_AGENT="${ORCH_TARGET_AGENT:-main}"
TIMEOUT_SECONDS="${ORCH_AGENT_TIMEOUT_SECONDS:-1800}"

: "${ORCH_PROMPT_PATH:?ORCH_PROMPT_PATH is required}"
: "${ORCH_TASK_ID:?ORCH_TASK_ID is required}"

if [[ ! -r "${ORCH_PROMPT_PATH}" ]]; then
  echo "prompt path is not readable: ${ORCH_PROMPT_PATH}" >&2
  exit 2
fi

MESSAGE_CONTENT="$(cat "${ORCH_PROMPT_PATH}")"
if [[ -z "${MESSAGE_CONTENT}" ]]; then
  echo "prompt is empty for task ${ORCH_TASK_ID}" >&2
  exit 2
fi

exec "${OPENCLAW_BIN}" agent \
  --agent "${TARGET_AGENT}" \
  --message "${MESSAGE_CONTENT}" \
  --timeout "${TIMEOUT_SECONDS}" \
  --json
