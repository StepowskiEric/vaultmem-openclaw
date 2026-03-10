---
name: flutter
description: "Route work to the dedicated flutter agent. Usage: /flutter <task>"
user-invocable: true
metadata:
  version: "1.0"
  owner: openclaw_companion
---

# Flutter Alias Command

Use this command to forward a task to the dedicated `flutter` agent.

Rules:
- Treat all input text after `/flutter` as the task message.
- If input is empty, return: `Usage: /flutter <task>`.
- Run exactly:
  `cd "${OPENCLAW_REPO_ROOT:-$PWD}" && "${OPENCLAW_BIN:-openclaw}" agent --agent flutter --message "<TASK_MESSAGE>" --json`
- Return:
  1) one fenced json block with the raw command output
  2) one short summary line with the agent text result when present
- If the command fails, return one short error line and suggest:
  `/agent flutter`
