#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SRC_DIR="${REPO_ROOT}/hooks/baseline-failure-log"
HOOKS_DIR="${OPENCLAW_HOOKS_DIR:-$HOME/.openclaw/hooks}"
DST_DIR="${HOOKS_DIR}/baseline-failure-log"

if [[ ! -d "${SRC_DIR}" ]]; then
  echo "Source hook directory not found: ${SRC_DIR}" >&2
  exit 2
fi

OPENCLAW_BIN="${OPENCLAW_BIN:-$HOME/.npm-global/bin/openclaw}"
if [[ ! -x "${OPENCLAW_BIN}" ]]; then
  OPENCLAW_BIN="$(command -v openclaw || true)"
fi
if [[ -z "${OPENCLAW_BIN}" ]]; then
  echo "OpenClaw CLI not found. Set OPENCLAW_BIN or install OpenClaw CLI first." >&2
  exit 2
fi

mkdir -p "${HOOKS_DIR}"
rm -rf "${DST_DIR}"
cp -R "${SRC_DIR}" "${DST_DIR}"
echo "Installed hook files into ${DST_DIR}"

"${OPENCLAW_BIN}" hooks enable baseline-failure-log || true
echo "Hook enable requested for baseline-failure-log"

cat <<'EOF'
Next steps:
1) Restart OpenClaw gateway.
2) Validate hook load:
   openclaw hooks list --json
3) Trigger command events (`/new`, `/stop`) and verify:
   tail -n 20 ~/.openclaw/workspace/memory/baseline_failure_events.jsonl
EOF
