# OpenClaw Companion Package

This package lives inside the `vaultmem-openclaw` repo and provides OpenClaw-specific integration on top of the core `vaultmem` memory system.

Use it for:
- OpenClaw memory configuration and verification
- OpenClaw automation scripts
- OpenClaw slash-command skills
- OpenClaw operator docs

The core memory engine and reusable memory contract live in the main repo:
- https://github.com/StepowskiEric/vaultmem
- https://github.com/StepowskiEric/vaultmem/blob/main/docs/AGENT_MEMORY_CONTRACT.md

## First-Time Setup

1. Install and verify the core memory repo first.
2. Install this companion repo.
3. Run companion commands from the repo root or via the installed `openclaw-companion` CLI.
4. If a script needs the core router directly, set `OPENCLAW_CORE_REPO_ROOT=/path/to/vaultmem`.

Example:

```bash
cd /path/to/vaultmem-openclaw
pipx install .
openclaw-companion configure-openclaw --vault-root ~/agent-memory-vault --apply --pretty
openclaw-companion verify-openclaw --vault-root ~/agent-memory-vault --agent main --query "test" --pretty
python3 openclaw_companion/scripts/openclaw_autopilot_ctl.py status --json
```
