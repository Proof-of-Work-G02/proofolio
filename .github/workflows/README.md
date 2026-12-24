# CI workflows (KAN-9)

One workflow per check. The job named like the workflow (`contracts`, `backend-ci`, ...) is the
status check to require on `main`.

| Check | Runs its real work when these change | What it does today |
| --- | --- | --- |
| `branch-name` | every PR | `<frontend\|backend\|ai>/feature/<name>` (AGENTS.md) |
| `pr-title` | every PR, also when the title is edited | `type(scope): text (KAN-9)`, keys `FE-` `BE-` `AI-` `KAN-` (AGENTS.md) |
| `security` | every PR and push to `main` | gitleaks on the new commits, `npm audit` and `pip-audit` on every lockfile / requirements / constraints file |
| `contracts` | `contracts/**`, `scripts/dev.py`, `Makefile` | `make contracts-setup contracts-check contracts-breaking` |
| `compose-smoke` | `infra/compose/**`, `scripts/dev.py`, `Makefile`, `.env.example`, migrations | `make up smoke` |
| `frontend-ci` | `apps/frontend/**`, `packages/**`, `services/render-worker/**`, `contracts/**` | `apps/frontend`: `npm ci`, lint + Prettier, Vitest, strict type check and Vite build |
| `backend-ci` | Core and Website services, shared Python, contracts, Compose PostgreSQL configuration, `scripts/dev.py`, `Makefile`, `.env.example` | Backend lint, type checks and unit tests plus migration and constraint tests against PostgreSQL 17 |
| `ai-ci` | AI services, Website Service, shared Python, contracts, fixtures, evaluator and Makefile | AI lint, type checks, unit and integration tests; `make eval` (AI-17) with the fake model, enforced quality gate, and JSON artifact |
| `renderer-parity` | `packages/**`, `services/render-worker/**`, `services/website-service/**` | Render worker (FE-33): lint, type check, golden files, HMAC vectors and the preview/publish parity test, then the image in Compose and the Lambda emulator against the Python contract test |
| `terraform` | `infra/terraform/**`, shared slug rules | Terraform formatting and validation, CloudFront Function tests |
| `nightly` | 02:00 UTC and on demand | placeholder for KAN-11; AI-17 real-model evaluation only on explicit manual opt-in |

Each workflow also re-runs its real work when its own `.yml` file changes.

## How the path filter works

```
changes  ->  <name> (run)  ->  <name>
(which paths    (the real work,   (always runs: passes when the work
 changed?)       or skipped)       passed or was skipped, fails otherwise)
```

GitHub's own `on: pull_request: paths:` filter is not used on purpose: a workflow skipped that way
never reports, so a required check would wait forever. Here the last job always reports.

## Replacing a placeholder

Edit the `run` job of your workflow (keep the `changes` job and the final job as they are), and
add the same commands to `python scripts/dev.py test` so they also run locally.

## Run it locally

```sh
python scripts/dev.py contracts-setup   # once
python scripts/dev.py test              # contracts, backend, worker and AI eval (install all dependencies first)
python scripts/dev.py up                # then
python scripts/dev.py smoke             # the compose-smoke check
python scripts/dev.py migration-test    # requires a PostgreSQL TEST_DATABASE_URL with CREATEDB access
```

### AI evaluation (AI-17)

See [the evaluation guide](../../scripts/evaluation/README.md) for installing dependencies, running `make eval`, the quality thresholds, and running the paid manual workflow with repository secrets.
