#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OPENCLAW_SKILLS_DIR="${OPENCLAW_SKILLS_DIR:-$HOME/.openclaw/skills}"
OPENCLAW_BIN="${OPENCLAW_BIN:-$HOME/.npm-global/bin/openclaw}"
if [[ ! -x "${OPENCLAW_BIN}" ]]; then
  OPENCLAW_BIN="$(command -v openclaw || true)"
fi
SKILL="vaultmem"

SRC_DIR="${REPO_ROOT}/openclaw_skills/${SKILL}"
DST_DIR="${OPENCLAW_SKILLS_DIR}/${SKILL}"

if [[ ! -d "${SRC_DIR}" ]]; then
  echo "source skill folder missing: ${SRC_DIR}" >&2
  exit 2
fi

mkdir -p "${OPENCLAW_SKILLS_DIR}"
rm -rf "${DST_DIR}"
cp -R "${SRC_DIR}" "${DST_DIR}"

echo "Installed ${SKILL} skill to ${DST_DIR}"

if [[ -x "${OPENCLAW_BIN}" ]]; then
  echo ""
  echo "OpenClaw skill check:"
  "${OPENCLAW_BIN}" skills info "${SKILL}" --json || true
fi

echo ""
echo "Telegram/TUI usage:"
echo "/vaultmem use codex-sync start for this auth incident"
