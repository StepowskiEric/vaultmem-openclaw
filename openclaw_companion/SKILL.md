# OpenClaw Companion Skill

## Purpose

Use this repo only for OpenClaw-specific integration on top of the core `vaultmem` memory system.

This companion is responsible for:
- OpenClaw automation scripts
- OpenClaw slash-command skills
- task queue and orchestrator flows
- debug packet enforcement
- operator runbooks

It is **not** the source of truth for the core memory engine. For core memory behavior, refer to:
- https://github.com/StepowskiEric/vaultmem
- https://github.com/StepowskiEric/vaultmem/blob/main/docs/AGENT_MEMORY_CONTRACT.md

## First-Time Workflow

1. Confirm the core memory repo is installed and working.
2. Treat this repo root as the OpenClaw integration root.
3. Run companion scripts from this repo root or use `openclaw-companion`.
4. Prefer environment-driven paths:
   - `OPENCLAW_REPO_ROOT` for this companion repo root
   - `OPENCLAW_VAULT_ROOT` for the canonical vault
   - `OPENCLAW_BIN` for the OpenClaw CLI
   - `OPENCLAW_CORE_REPO_ROOT` for the core vaultmem repo when direct router access is needed
   - `APP_REPO_ROOT` for the target application repo when needed

## What To Read First

- `README.md`
- `openclaw_companion/docs/OPENCLAW_DEBUG_PACKET_V1.md`
- `openclaw_companion/docs/OPENCLAW_BASELINE_UPGRADE_V1.md`
- `openclaw_companion/docs/OPENCLAW_OPERATIONS_RUNBOOK.md`

## Guardrails

- Keep OpenClaw-specific logic here, not in the core memory repo.
- Do not reintroduce hard-coded user paths.
- If a change affects both core memory and OpenClaw integration, keep the core API generic and put only the adapter logic here.
