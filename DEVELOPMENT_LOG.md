# Development log

Concise record of completed tasks: what shipped, significant decisions, validation, material issues. No learning essays.

---

### Task 0.1 — Repository skeleton

Date: 2026-11-22 | Commit: phase-0/task-0.1

- Implemented: installable `src/agentproof` package (`__version__ = "0.0.0"`); Hatchling `pyproject.toml`; pytest import smoke test; Ruff; `.gitignore`; `.python-version` (3.11); minimal README; local Git repo. Feature packages (`domain`, `evidence`, …) not created.
- Decision: Python 3.11 venv via `py -3.11` (matches LLM Gateway and PATH `python`; Cursor user default is 3.14). Runtime deps empty until later tasks. `DEVELOPMENT_LOG.md` is tracked (unlike the gateway repo).
- Validation: venv reports `3.11.6`; `pip install -e ".[dev]"` succeeded; `pytest` 1 passed; `ruff check src tests` clean; `import agentproof` prints `0.0.0`. Git author ident: `AseelHerzallah1 <herzalla001@gmail.com>`.
- Issues: none. Default branch after `git init` is `master` (global Git config not changed).

---

### Task 0.2 — Domain types

Date: 2026-11-23 | Commit: phase-0/task-0.2

- Implemented: `agentproof.domain` with UUID4 IDs, `CampaignKind`, `WorkloadClass`, `AttemptState`, `PrimaryOutcome`, and frozen Pydantic `Campaign` / `Trial` / `Attempt`. Attempt validator enforces in-flight vs terminal outcome rules.
- Decision: Pydantic v2 value objects now; SQLAlchemy tables wait for 0.3/0.4. Primary outcome is one enum value; injected faults are not a second primary. `finalized` cannot use branch outcomes. `cleaned` is teardown lifecycle and may retain any primary outcome (cancelled / infrastructure_error / invalid_config included).
- Validation: `pytest` 43 passed; `ruff check src tests` clean.
- Issues: none.

---

### Task 0.3 — Database migrations (version registry)

Date: 2026-11-23 | Commit: phase-0/task-0.3

- Implemented: Alembic + SQLAlchemy 2.0 registry tables `verifier_versions`, `task_versions`, `agent_versions`, `environment_versions`, `runtime_profile_revisions`. ORM rows in `agentproof.db`; Pydantic domain types unchanged.
- Decision: Sync Alembic (no async yet). Portable `Uuid` so tests run on empty SQLite; production URL remains `AGENTPROOF_DATABASE_URL`. No `updated_at`; environment identity is `image_digest` only. Campaign/trial/attempt tables deferred to 0.4.
- Validation: `pytest` 49 passed; `ruff check src tests migrations` clean.
- Issues: none. Live PostgreSQL not required for this task’s acceptance tests.

---

### Task 0.4 — Campaign / trial / attempt / sandbox tables

Date: 2026-12-01 | Commit: phase-0/task-0.4

- Implemented: Alembic `0002` plus ORM rows for `campaigns`, `trials`, `attempts`, and `sandbox_resources`. Attempt IDs are primary keys; `(trial_id, attempt_number)` and `(attempt_id, role)` are unique. Attempt FKs use `ON DELETE RESTRICT` (no delete API).
- Decision: Put `event_seq_counter` on `attempts` now so 0.5 does not need an extra migration. Sandbox rows store `runtime_profile_revision_id` (architecture identity/role/profile/lifecycle). SQLite tests enable foreign keys.
- Validation: execution-table tests cover unique IDs, unique attempt numbers, RESTRICT deletes, and sandbox role uniqueness. `ruff check src tests migrations` clean.
- Issues: none.

---

### Task 0.5 — Store-owned evidence sequence assignment

Date: 2026-12-01 | Commit: phase-0/task-0.5

- Implemented: `EvidenceEventDraft` / `EvidenceEvent`, `EvidenceWriter.append`, and Alembic `0003` `evidence_events` with unique `(attempt_id, seq)`. `append` increments `attempts.event_seq_counter` with `UPDATE … RETURNING` in the same transaction as the insert; callers cannot supply `seq`.
- Decision: SQLite concurrency tests use WAL, busy timeout, and one session per thread. `seq` is per-attempt append order, not causality. Missing attempts raise `AttemptNotFound`.
- Validation: `pytest` 65 passed, including 20 concurrent appends with unique monotonic `seq`; `ruff check src tests migrations` clean.
- Issues: none.

---

### Task 0.6 — Local filesystem artifact store

Date: 2026-12-01 | Commit: phase-0/task-0.6

- Implemented: `LocalFilesystemArtifactStore.put/get` with SHA-256 content addressing under `{root}/sha256/{ab}/{digest}`. `EvidenceWriter.put_artifact` delegates to the store.
- Decision: Kind is metadata only; identical bytes share digest and file URI. Writes use a temp file plus replace. Malformed digests are treated as missing, not path traversal.
- Validation: put/get round-trip; identical bytes → same digest; missing digest raises; `ruff` clean.
- Issues: none.

---

### Task 0.7 — FastAPI health and API-key auth

Date: 2026-12-01 | Commit: phase-0/task-0.7

- Implemented: `python -m agentproof.api` with `GET /health` (unauthenticated) and `GET /v1/status` plus version routes behind `X-API-Key` / Bearer. Missing or wrong key returns 401. Empty configured key fails closed.
- Decision: Single shared key from `AGENTPROOF_API_KEY` (AD-016). Health stays public for process liveness. Sync FastAPI + SQLAlchemy; no async yet.
- Validation: missing/wrong key → 401; valid key → 200.
- Issues: none.

---

### Task 0.8 — Immutable version registry API

Date: 2026-12-01 | Commit: phase-0/task-0.7

- Implemented: POST/GET for verifier, task, agent, and environment versions. Server assigns IDs. PUT/PATCH are not registered (405). Task create requires an existing verifier.
- Decision: Verifier endpoints are included because `task_versions.verifier_version_id` is required. Two identical POSTs create two versions, never mutate.
- Validation: create/get round-trip; mutate rejected; missing id → 404; unknown verifier → 400; unauthenticated → 401.
- Issues: none.

---

### Task 0.9 — Worker and exclusive attempt claim

Date: 2026-12-01 | Commit: phase-0/task-0.9

- Implemented: `WorkflowCoordinator` protocol, `PostgresCoordinator.claim_attempt` (`created` → `admitted` via `UPDATE … RETURNING`), `python -m agentproof.worker [--once]`. After claim the worker no-ops (no harness yet).
- Decision: Exclusive claim is the row update on `state='created'`. `submit` / `signal_cancel` / `recover` are not faked; they wait for later phases.
- Validation: eight concurrent claims, exactly one winner; API and worker processes start; worker `--once` admits a seeded attempt.
- Issues: none.

---

### Task 0.10 — README run instructions

Date: 2026-12-01 | Commit: phase-0/task-0.10

- Implemented: README covers tests, Ruff, Alembic, API, and worker. `DEVELOPMENT_LOG.md` header already existed and is kept. Phase 0 exit-gate integration test covers API register, exclusive admit, concurrent `seq`, and artifact digest.
- Decision: Document env vars actually used (`AGENTPROOF_API_KEY`, `AGENTPROOF_DATABASE_URL`, artifact root, bind host/port).
- Validation: full `pytest` suite; `ruff check src tests migrations` clean.
- Issues: none. Live PostgreSQL is still not required for Phase 0 acceptance (SQLite tests). PV-001 remains a Phase 1 host concern.

---

### Phase 1 — Fixture verification path (tasks 1.1–1.11)

Date: 2026-12-01 | Commit: phase-1/fixture-verification

- Implemented: HTTP echo fixtures (starter / known-correct / known-incorrect / hung); agent vs verifier images; `SandboxManager` fake + `local-docker-dev` adapter; export allowlist/size cap; trusted HTTP verifier on an internal Docker network; `AttemptExecutor` fixture path with evidence `seq` and cleanup.
- Decision: PV-001 confirmed for **trusted fixtures only** via Docker Desktop’s Linux engine (WSL2 `docker-desktop`). Isolation class remains `non-conforming`. Hidden checks stay on the host and are copied only into the verifier container. `untrusted_agent` is rejected before `containers.create`.
- Validation: unit tests for fake adapter/allowlist/executor; real Docker tests for digest identity, hidden-check absence, idempotent create, double destroy, no candidate egress, known-correct success, known-incorrect `agent_failure`, untrusted reject, hung candidate killed with empty `docker ps`.
- Issues: none for fixture execution. Residual: Docker internal networks are not GKE NetworkPolicy (PV-003). Windows Docker Desktop is not an approved isolation profile.

---

### Phase 2 — Mediated harness, broker, first fault (tasks 2.1–2.11)

Date: 2026-12-01 | Commit: phase-2/mediated-harness-first-fault

- Implemented: `ModelAccess.fake` with scripted plans; evaluation-safe model telemetry (`usage_missing`, no cache/fallback); tool state machine; Tool Broker authorize/deny/dispatch; mediated runner with step/tool budgets; `FaultDefinition` pre-dispatch error; `unknown` without retry; `direct` blocked on `local-docker-dev`.
- Decision: Fake repair writes the known-correct fixture via `write` then `submit`. Pre-dispatch fault skips sandbox exec and still independently verifies the starter (primary outcome `agent_failure`, fault is an event). Lost results after dispatch become `unknown_ambiguous` and do not retry that tool.
- Validation: unit tests for states, policy, usage, budgets, fault, unknown, direct-block. Docker gate: fake repair verifies success; identical plan with pre-dispatch fault fails verify with no `tool.dispatched`; direct config creates no agent container.
- Issues: none beyond Phase 1 residual (non-conforming local Docker; not GKE NetworkPolicy).

---

### Phase 3 — Evaluation and reliability campaigns (tasks 3.1–3.8)

Date: 2026-12-01 | Commit: phase-3-4/campaigns-and-ops

- Implemented: immutable `campaign_plans` snapshots; 5 HTTP fixtures (pos/neg each); fake naive vs retry-aware policies; 5×2×2×3 = 60-trial expansion with stable IDs; CLI `register`/`run`/`timeline`/`report`; worker executes claimed attempts through `AttemptExecutor` when a frozen plan exists. Reports always set `evidence_class=fixture_deterministic`.
- Decision: 60-trial engine-validation uses the same executor/worker path with a bytes verifier on the fake sandbox (newline-preserving fixture bytes). Real Docker validates all 5 pos/neg pairs plus a 4-trial reliability slice (`http_ping` × 2 agents × 2 conditions). Fake-agent results are not ranked and are not live-model benchmarks. Runner continues after `faulted_pre_dispatch` so retry-aware plans can write again.
- Validation: unit/integration 123 passed including 60/60 terminal (normal 30 success; fault 15 retry success / 15 naive `agent_failure`). Docker 5/5 pos, 5/5 neg, reliability slice matches those cells. `ruff` clean.
- Issues: full 60-trial Docker campaign not run (sequential container cost). Residual: local Docker remains non-conforming.

---

### Phase 4 — Operational reliability (tasks 4.1–4.9)

Date: 2026-12-01 | Commit: phase-3-4/campaigns-and-ops

- Implemented: persist `cancel_requested`; broker cancels before dispatch and records `tool.unknown` after dispatch; exclusive `finalize_attempt` (`UPDATE … RETURNING`); `recover()` marks dispatched tools `unknown`, does not success, creates a new attempt; sweeper removes orphan `agentproof=1` containers; wall/tool/fake-token budgets; `max_inflight` default 1; `recover()` on worker start.
- Decision: recover in-flight states from `sandbox_allocated` onward (not `admitted` without a plan, so claim-only P0 attempts stay queued). Postgres coordinator remains v1; no Temporal.
- Validation: concurrent finalize one winner; recover new attempt + `tool.unknown`; cancel before dispatch skips exec; Docker cancel leaves no containers; sweeper removes an injected orphan; recover destroys a leftover agent container. Docker suite 19 passed.
- Issues: none beyond Phase 1 residual isolation class.

---

### Phase 5 — Failure provenance and counterfactual investigation (tasks 5.1–5.7)

Date: 2026-12-01 | Commit: phase-5/investigation

- Implemented: `Hypothesis` / `Intervention` / parent attempt links / `Finding` with required label enum; investigation campaigns reuse the same worker/executor; CLI `investigate`, `investigate-demo`, `diff`, `finding`; `GET /v1/attempts/{id}/timeline` and findings API; first-divergence view using event-type order and `causal_event_ids`.
- Decision: Child frozen plans list `changed`, `held_constant`, and `unavoidable_diffs`. Follow-up is controlled re-execution, not recorded-effect replay. Suggested labels: `experimentally_supported` when naive+fault fails and retry+fault/normal succeed; otherwise `inconclusive`/`correlated`. Reports stay `evidence_class=fixture_deterministic` and never emit a unique-root-cause sentence.
- Validation: 129 unit/integration passed including CLI investigate-demo (parent naive/fault `agent_failure` → 2×2×2 follow-up → `experimentally_supported`). Missing finding label → 422. `ruff` clean.
- Issues: fake plans may skip steps, so diffs align by event type, not shared `seq`. Not live-model investigation (P6.16).

---

### Phase 6 — Approved untrusted execution adapters (tasks 6.1–6.11, 6.13; 6.12 blocked)

Date: 2026-12-01 | Commit: phase-6/gke-gvisor-adapters

- Implemented: `infra/gke` Terraform (zonal 1-node GKE Sandbox, Dataplane V2, destroy scripts, optional billing budget) — **not applied**. `GkeGvisorSandbox` + FakeKube; fail-closed RuntimeClass `gvisor` / isolation `gvisor-untrusted`; digest pin; unprivileged pod spec; candidate NetworkPolicy (no egress, verifier ingress :8000); GCS `ArtifactRef` adapter + FakeGcs; SpendGuard kill-switch + 4h lifetime; GKE orphan sweeper; `DirectModelAccess` with pin/timeout/usage-or-missing on recorded HTTP; Alembic `0006` `runtime_class` on `runtime_profile_revisions`; AD-018 (env/ADC, OP-009 closed); PV-010 placeholder (unmeasured).
- Decision: Kubernetes/GCS clients stay injected. `AGENTPROOF_SANDBOX=gke` refuses implicit cluster access. FakeKube/FakeGcs/recorded HTTP are adapter contracts, **not** gVisor isolation or live-provider proof. Untrusted still rejected on `local-docker-dev`. Direct still blocked on that profile. No live model, no GKE apply, no Phase 7.
- Validation: unit/integration pytest; `ruff check src tests migrations`. Docker suite unchanged and not required for these contracts.
- Issues: **6.12 blocked** pending approval to provision GKE and run one live mediated attempt. Live PostgreSQL still unvalidated. PV-002/PV-003/PV-010 remain unmeasured.

