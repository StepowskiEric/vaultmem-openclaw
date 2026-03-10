#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OPENCLAW_SKILLS_DIR="${OPENCLAW_SKILLS_DIR:-$HOME/.openclaw/skills}"
OPENCLAW_BIN="${OPENCLAW_BIN:-$HOME/.npm-global/bin/openclaw}"
if [[ ! -x "${OPENCLAW_BIN}" ]]; then
  OPENCLAW_BIN="$(command -v openclaw || true)"
fi
SKILLS=("debug-packet" "auto_pilot" "debugger" "flutter" "vaultmem")

mkdir -p "${OPENCLAW_SKILLS_DIR}"
for skill in "${SKILLS[@]}"; do
  SRC_DIR="${REPO_ROOT}/openclaw_skills/${skill}"
  DST_DIR="${OPENCLAW_SKILLS_DIR}/${skill}"
  if [[ ! -d "${SRC_DIR}" ]]; then
    echo "source skill folder missing: ${SRC_DIR}" >&2
    exit 2
  fi
  rm -rf "${DST_DIR}"
  cp -R "${SRC_DIR}" "${DST_DIR}"
  echo "Installed ${skill} skill to ${DST_DIR}"
done

if [[ -x "${OPENCLAW_BIN}" ]]; then
  echo ""
  echo "OpenClaw skill checks:"
  for skill in "${SKILLS[@]}"; do
    "${OPENCLAW_BIN}" skills info "${skill}" --json || true
  done
fi

echo ""
echo "Telegram/TUI usage:"
echo "/auto_pilot on"
echo "/auto_pilot on <owner/repo>"
echo "/auto_pilot off"
echo "/auto_pilot status"
echo "/flutter build a polished Flutter onboarding flow"
echo "/vaultmem use codex-sync start for this auth incident"
echo "/debugger login freeze after submit"
echo "/debug_packet cd ${REPO_ROOT} && python3 scripts/openclaw_debug_packet.py --platform both --agent openclaw --issue \"<issue>\" --retention-days 7 --json"
