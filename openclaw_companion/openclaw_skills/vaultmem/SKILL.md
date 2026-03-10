---
name: vaultmem
description: "Use vaultmem as the canonical memory interface (start/end sync, preflight, safe writes, and verification)."
user-invocable: true
metadata:
  version: "1.0"
  owner: openclaw_companion
---

# Vaultmem Memory Workflow

Use this skill whenever work touches canonical memory.

## Required Principles

- Use `vaultmem` as the primary memory command surface.
- Treat canonical memory as `Knowledge_Base/` + `Entities/` only.
- Never edit canonical notes directly when write tools are available.
- After meaningful writes, verify with both retrieval and audit evidence.

## Standard Command Flow

1. Start of task (preflight + canonical retrieval):
```bash
vaultmem codex-sync --vault-root "${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}" --mode start --query "<task>" --pretty
```

2. End of task (stage, no write):
```bash
vaultmem codex-sync --vault-root "${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}" --mode end --note "Knowledge_Base/Lessons_Learned.md" --query "<task>" --pretty
```

3. End of task (durable write):
```bash
vaultmem codex-sync --vault-root "${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}" --mode end --note "Knowledge_Base/Lessons_Learned.md" --query "<task>" --message "- YYYY-MM-DD: mistake -> fix -> prevention rule" --apply --pretty
```

## Recovery Rules

- If write fails with `E_MAP_STALE`, retry with auto-rebuild enabled (default behavior).
- If write fails with `E_TARGET_MODIFIED`, re-read state and retry with fresh metadata.
- If policy blocks section replacement (`E_SECTION_WRITE_POLICY`), change operation/header instead of re-sending the same write.

## Verification Rules

After durable memory updates, confirm:

1. Retrieval sees the update:
```bash
python3 "${OPENCLAW_CORE_REPO_ROOT:-/path/to/vaultmem-repo}/vault_tool_router.py" <<'JSON'
{"id":"verify-1","tool":"search_index","args":{"vault_root":"/path/to/VAULT","query":"<expected phrase>","top_k":5}}
JSON
```

2. Audit contains the operation:
```bash
tail -n 20 "${OPENCLAW_VAULT_ROOT:-$HOME/.openclaw/memory}/_System/audit.jsonl"
```

## Notes

- `vaultmem codex-sync --mode start` includes preflight checks (integrity with auto-repair, write-lock, telemetry write).
- `vaultmem codex-sync --mode end --apply` performs scheduled compaction checks for `Knowledge_Base/Lessons_Learned.md`.
- End-mode verification first uses `--query`; if no hits are found, it retries with a normalized phrase from `--message` and records both attempts.
