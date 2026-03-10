---
name: auto_pilot
description: "Toggle or inspect autopilot mode. Usage: /auto_pilot on|on <owner/repo>|off|status"
user-invocable: true
metadata:
  version: "2.2"
  owner: openclaw_companion
---

# Auto Pilot Command

Interpret user input as:
- `on`
- `on <owner/repo>`
- `off`
- `status`

Rules:
- If input is missing, default to `status`.
- If input is `on`:
  1) run `cd "${OPENCLAW_REPO_ROOT:-$PWD}" && python3 scripts/openclaw_autopilot_ctl.py set --mode autonomous --updated-by telegram-auto-pilot --json`
  2) return one fenced json block and one short summary line.
- If input is `on <owner/repo>`:
  1) run `cd "${OPENCLAW_REPO_ROOT:-$PWD}" && python3 scripts/openclaw_autopilot_ctl.py set --mode autonomous --updated-by telegram-auto-pilot --github-repo "<owner/repo>" --json`
  2) return one fenced json block and one short summary line.
- If input is `off`:
  1) run `cd "${OPENCLAW_REPO_ROOT:-$PWD}" && python3 scripts/openclaw_autopilot_ctl.py set --mode supervised --updated-by telegram-auto-pilot --json`
  2) return one fenced json block and one short summary line.
- If input is `status`:
  1) run `cd "${OPENCLAW_REPO_ROOT:-$PWD}" && python3 scripts/openclaw_autopilot_ctl.py status --json`
  2) return one fenced json block and one short summary line.
- If input is anything else:
  1) return: `Usage: /auto_pilot on|on <owner/repo>|off|status`.
