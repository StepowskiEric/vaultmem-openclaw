---
name: debugger
description: "Capture a debug packet quickly. Usage: /debugger <issue summary>"
user-invocable: true
metadata:
  version: "1.1"
  owner: openclaw_companion
---

# Debugger Command

Use this command to create a debug packet without requiring a long shell command.

Rules:
- Treat the input text as issue summary.
- If input is empty, use issue summary `telegram-debugger-request`.
- Run exactly:
  `cd "${OPENCLAW_REPO_ROOT:-$PWD}" && python3 scripts/openclaw_debug_packet.py --platform both --agent openclaw --issue "<ISSUE_SUMMARY>" --retention-days 7 --json`
- Do not ask follow-up questions before running the command.
- Return:
  1) one fenced json block with command output
  2) `packet.json` path
  3) `packet.md` path
  4) top warnings and key error lines
