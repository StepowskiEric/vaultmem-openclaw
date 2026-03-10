# vaultmem-openclaw

OpenClaw and claw-runtime integration companion for `vaultmem`.

Use this repo when you want:
- OpenClaw memory configuration and verification
- OpenClaw task queue and orchestrator helpers
- OpenClaw debug-packet workflows
- OpenClaw skills and operator runbooks

## Start Here

1. Install and verify the core repo first:

```bash
pipx install git+https://github.com/StepowskiEric/vaultmem.git
vaultmem init --vault-root ~/agent-memory-vault --profile generic --apply --pretty
vaultmem eval-memory --vault-root ~/agent-memory-vault --pretty
```

2. Then install this companion:

```bash
pipx install .
openclaw-companion --help
python3 -m openclaw_companion --help
```

3. Configure OpenClaw against the same vault:

```bash
openclaw-companion configure-openclaw --vault-root ~/agent-memory-vault --apply --pretty
openclaw-companion verify-openclaw --vault-root ~/agent-memory-vault --agent main --query "test" --pretty
```

## Repo Layout

- `openclaw_companion/`: package and CLI
- `openclaw_companion/scripts/`: OpenClaw automation scripts
- `openclaw_companion/openclaw_skills/`: OpenClaw skills
- `openclaw_companion/docs/`: operator docs
- `hooks/baseline-failure-log/`: hook pack
- `evals/`: baseline benchmark fixtures used by companion scripts/tests

## Dependency Boundary

This repo depends on the core `vaultmem` package for:
- canonical memory tooling
- health-check internals
- the reusable memory contract documented in the main repo

It does not own the core memory engine.
