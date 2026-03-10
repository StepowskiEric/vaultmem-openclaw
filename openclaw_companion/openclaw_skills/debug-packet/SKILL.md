---
name: debug-packet
description: "Run the unified debug packet collector via the exec tool. Pass a full shell command."
user-invocable: true
disable-model-invocation: true
command-dispatch: tool
command-tool: exec
command-arg-mode: raw
metadata:
  version: "1.1"
  owner: openclaw_companion
---

# Debug Packet Command

This slash command dispatches directly to the `exec` tool.

Usage pattern:
- Provide the **full shell command** after `/debug_packet`.
- Prefer this canonical collector command for consistency:
  `cd "${OPENCLAW_REPO_ROOT:-$PWD}" && python3 scripts/openclaw_debug_packet.py --platform both --agent openclaw --issue "<issue>" --retention-days 7 --json`

Example:

```text
/debug_packet cd "${OPENCLAW_REPO_ROOT:-$PWD}" && python3 scripts/openclaw_debug_packet.py --platform both --agent openclaw --issue "Login freeze report" --repo-root "$APP_REPO_ROOT" --web-artifact-dir "$APP_REPO_ROOT/test-results/openclaw-ui/latest" --retention-days 7 --json
```

Required output for incident handling:
1. `packet.json` path
2. `packet.md` path
3. top `key_error_lines`
4. warning summary
