# AgentProof

Reliability and execution intelligence platform for AI agents.

Planning documents live in `docs/`. Phase 0 is the control-plane foundation: domain types, PostgreSQL/SQLite schema, store-owned evidence `seq`, a local artifact store, an authenticated API, and a worker that can claim attempts.

## Requirements

- Python **3.11** (pinned in `.python-version`)

## Setup

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -c "import sys; print(sys.version)"   # expect 3.11.x
pip install -e ".[dev]"
```

## Tests

```powershell
pytest
ruff check src tests migrations
```

## Database

Default URL is SQLite (`sqlite:///./agentproof.db`). Override with `AGENTPROOF_DATABASE_URL` for PostgreSQL.

```powershell
alembic upgrade head
```

## Campaign CLI (fixture engine-validation)

Reports always include `evidence_class=fixture_deterministic`. These runs use fake agents on fixtures and are **not** real-agent benchmarks.

```powershell
$env:AGENTPROOF_DATABASE_URL = "sqlite:///./agentproof.db"
alembic upgrade head
python -m agentproof.cli run --sandbox fake --kind reliability
python -m agentproof.cli timeline --attempt <attempt-id>
python -m agentproof.cli report --campaign <campaign-id>
```

Investigation (fixture-deterministic, not live-model evidence):

```powershell
python -m agentproof.cli investigate-demo --sandbox fake
python -m agentproof.cli timeline --attempt <attempt-id>
python -m agentproof.cli diff --left <attempt-id> --right <attempt-id>
```

`--sandbox docker` uses the local Docker fixture profile. Worker `--once` now executes a claimed attempt when the campaign has a frozen plan.

## Run API and worker

```powershell
$env:AGENTPROOF_API_KEY = "dev-key"
$env:AGENTPROOF_DATABASE_URL = "sqlite:///./agentproof.db"
alembic upgrade head
python -m agentproof.api
```

In a second terminal:

```powershell
$env:AGENTPROOF_API_KEY = "dev-key"
$env:AGENTPROOF_DATABASE_URL = "sqlite:///./agentproof.db"
python -m agentproof.worker --once    # claim at most one attempt and exit
python -m agentproof.worker           # poll created attempts
```

- `GET /health` — liveness, no auth
- Authenticated routes require header `X-API-Key` (or `Authorization: Bearer …`)
- Optional: `AGENTPROOF_API_HOST`, `AGENTPROOF_API_PORT`, `AGENTPROOF_ARTIFACT_ROOT`

## GKE + gVisor (not provisioned)

`infra/gke` is a throwaway zonal cluster module. **Do not `terraform apply` without explicit approval.** The worker never opens a live cluster; `AGENTPROOF_SANDBOX=gke` fails closed unless a kube client is injected. Unit tests use FakeKube and are **not** a gVisor isolation claim.

See `infra/gke/README.md` for prerequisites, estimated cost, and destroy steps.
