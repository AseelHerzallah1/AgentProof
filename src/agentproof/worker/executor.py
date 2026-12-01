"""P1 fixture verification path: known export → candidate → verify → cleanup."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session

from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import (
    AttemptState,
    FactProvenance,
    ModelBackend,
    PrimaryOutcome,
    SandboxRole,
)
from agentproof.evidence.models import EvidenceEvent, EvidenceEventDraft
from agentproof.evidence.writer import EvidenceWriter
from agentproof.harness.broker import ToolBroker
from agentproof.harness.faults import FaultDefinition
from agentproof.harness.model import bind_model_access
from agentproof.harness.runner import MediatedRunner
from agentproof.paths import FIXTURE_HTTP_ECHO
from agentproof.sandbox.archive import tar_to_files
from agentproof.sandbox.port import SandboxManager
from agentproof.sandbox.profiles import GVISOR_RUNTIME_CLASS, isolation_for
from agentproof.sandbox.types import (
    GKE_GVISOR,
    LOCAL_DOCKER_DEV,
    InvalidWorkload,
    ReadyTimeout,
    SandboxHandle,
    SandboxSpec,
)
from agentproof.verify.http import VerificationResult, Verifier
from agentproof.worker.records import finalize_attempt, persist_sandbox, set_attempt

EXPORT_ALLOWLIST = ["workspace/app.py", "app.py"]
EXPORT_MAX_BYTES = 256_000


class AttemptExecutor:
    def __init__(
        self,
        sandbox: SandboxManager,
        writer: EvidenceWriter,
        *,
        verifier: Verifier | None = None,
        fixture_dir: Path = FIXTURE_HTTP_ECHO,
        profile_name: str = LOCAL_DOCKER_DEV,
    ) -> None:
        self.sandbox = sandbox
        self.writer = writer
        self.verifier = verifier
        self.fixture_dir = fixture_dir
        self.profile_name = profile_name

    def run_fixture(
        self,
        session: Session,
        *,
        campaign_id: UUID,
        trial_id: UUID,
        attempt_id: UUID,
        profile_id: UUID,
        image_digest: str,
        tree: str,
        workload_class,
        wait_timeout_s: float = 20,
        verify_timeout_s: float = 20,
        fixture_dir: Path | None = None,
    ) -> PrimaryOutcome:
        fixture = fixture_dir or self.fixture_dir
        ids = _Ids(campaign_id, trial_id, attempt_id)
        agent: SandboxHandle | None = None
        candidate: SandboxHandle | None = None
        outcome = PrimaryOutcome.INFRASTRUCTURE_ERROR
        try:
            set_attempt(session, attempt_id, state=AttemptState.SANDBOX_ALLOCATED)
            agent = self._create_role(
                session, ids, profile_id, image_digest, SandboxRole.AGENT, workload_class
            )
            candidate = self._create_role(
                session,
                ids,
                profile_id,
                image_digest,
                SandboxRole.CANDIDATE,
                workload_class,
            )
            files = {"app.py": (fixture / tree / "app.py").read_bytes()}
            self.sandbox.copy_in(candidate, "/workspace", files)
            set_attempt(session, attempt_id, state=AttemptState.VERIFYING)
            self.sandbox.wait_ready(candidate, timeout_s=wait_timeout_s)
            request_event = self._event(
                session,
                ids,
                type="verify.request",
                provenance=FactProvenance.OBSERVED,
                payload={"tree": tree, "target": candidate.container_name},
            )
            result = self._verify(attempt_id, candidate, timeout_s=verify_timeout_s)
            self._event(
                session,
                ids,
                type="verify.result",
                provenance=FactProvenance.VERIFIED,
                payload={
                    "ok": result.ok,
                    "failures": result.failures,
                    "timed_out": result.timed_out,
                },
                causal=[request_event.event_id],
            )
            if result.timed_out:
                outcome = PrimaryOutcome.INFRASTRUCTURE_ERROR
            elif result.ok:
                outcome = PrimaryOutcome.SUCCESS
            else:
                outcome = PrimaryOutcome.AGENT_FAILURE
            finalize_attempt(session, attempt_id, outcome)
        except InvalidWorkload:
            outcome = PrimaryOutcome.INVALID_CONFIG
            finalize_attempt(session, attempt_id, outcome)
            self._event(
                session,
                ids,
                type="sandbox.rejected",
                provenance=FactProvenance.OBSERVED,
                payload={"reason": "untrusted_agent_on_local_docker_dev"},
            )
        except ReadyTimeout:
            outcome = PrimaryOutcome.INFRASTRUCTURE_ERROR
            finalize_attempt(session, attempt_id, outcome)
            self._event(
                session,
                ids,
                type="sandbox.ready_timeout",
                provenance=FactProvenance.OBSERVED,
                payload={"tree": tree},
            )
        finally:
            self._cleanup(session, ids, profile_id, agent, candidate)
        return outcome

    def run_mediated(
        self,
        session: Session,
        *,
        campaign_id: UUID,
        trial_id: UUID,
        attempt_id: UUID,
        profile_id: UUID,
        image_digest: str,
        workload_class,
        plan: list[dict],
        backend: ModelBackend = ModelBackend.FAKE,
        fault: FaultDefinition | None = None,
        lose_result: bool = False,
        wait_timeout_s: float = 20,
        verify_timeout_s: float = 20,
        max_tools: int = 8,
        max_wall_s: float = 60,
        max_fake_tokens: int = 1000,
        fixture_dir: Path | None = None,
    ) -> PrimaryOutcome:
        fixture = fixture_dir or self.fixture_dir
        ids = _Ids(campaign_id, trial_id, attempt_id)
        agent: SandboxHandle | None = None
        candidate: SandboxHandle | None = None
        outcome = PrimaryOutcome.INFRASTRUCTURE_ERROR
        try:
            row = session.get(AttemptRow, attempt_id)
            if row is not None and row.cancel_requested:
                outcome = PrimaryOutcome.CANCELLED
                finalize_attempt(session, attempt_id, outcome)
                return outcome
            model = bind_model_access(backend, self.profile_name, plan=plan)
            set_attempt(session, attempt_id, state=AttemptState.SANDBOX_ALLOCATED)
            agent = self._create_role(
                session, ids, profile_id, image_digest, SandboxRole.AGENT, workload_class
            )
            self.sandbox.copy_in(
                agent,
                "/workspace",
                {"app.py": (fixture / "starter" / "app.py").read_bytes()},
            )
            self.sandbox.wait_ready(agent, timeout_s=wait_timeout_s)
            set_attempt(session, attempt_id, state=AttemptState.AGENT_RUNNING)
            broker = ToolBroker(self.sandbox, self.writer, fault=fault, lose_result=lose_result)
            early = MediatedRunner(
                model,
                broker,
                self.writer,
                max_tools=max_tools,
                max_wall_s=max_wall_s,
                max_fake_tokens=max_fake_tokens,
            ).run(
                session,
                campaign_id=campaign_id,
                trial_id=trial_id,
                attempt_id=attempt_id,
                agent=agent,
            )
            if early in {
                PrimaryOutcome.BUDGET_EXCEEDED,
                PrimaryOutcome.UNKNOWN_AMBIGUOUS,
                PrimaryOutcome.CANCELLED,
            }:
                outcome = early
                finalize_attempt(session, attempt_id, outcome)
                return outcome
            archive = self.sandbox.export_tree(
                agent, allowlist=EXPORT_ALLOWLIST, max_bytes=EXPORT_MAX_BYTES
            )
            exported = {name.split("/")[-1]: data for name, data in tar_to_files(archive).items()}
            set_attempt(session, attempt_id, state=AttemptState.EXPORTED)
            candidate = self._create_role(
                session, ids, profile_id, image_digest, SandboxRole.CANDIDATE, workload_class
            )
            self.sandbox.copy_in(candidate, "/workspace", exported)
            set_attempt(session, attempt_id, state=AttemptState.VERIFYING)
            self.sandbox.wait_ready(candidate, timeout_s=wait_timeout_s)
            request_event = self._event(
                session,
                ids,
                type="verify.request",
                provenance=FactProvenance.OBSERVED,
                payload={"target": candidate.container_name},
            )
            result = self._verify(attempt_id, candidate, timeout_s=verify_timeout_s)
            self._event(
                session,
                ids,
                type="verify.result",
                provenance=FactProvenance.VERIFIED,
                payload={"ok": result.ok, "failures": result.failures},
                causal=[request_event.event_id],
            )
            outcome = PrimaryOutcome.SUCCESS if result.ok else PrimaryOutcome.AGENT_FAILURE
            finalize_attempt(session, attempt_id, outcome)
        except InvalidWorkload:
            outcome = PrimaryOutcome.INVALID_CONFIG
            finalize_attempt(session, attempt_id, outcome)
        finally:
            self._cleanup(session, ids, profile_id, agent, candidate)
        return outcome

    def _create_role(
        self,
        session: Session,
        ids: _Ids,
        profile_id: UUID,
        image_digest: str,
        role: SandboxRole,
        workload_class,
    ) -> SandboxHandle:
        handle = self.sandbox.create(
            SandboxSpec(
                attempt_id=ids.attempt_id,
                role=role,
                image_digest=image_digest,
                workload_class=workload_class,
                profile=self.profile_name,
                runtime_class=(
                    GVISOR_RUNTIME_CLASS if self.profile_name == GKE_GVISOR else None
                ),
                isolation_class=isolation_for(self.profile_name),
            )
        )
        persist_sandbox(session, handle, profile_id, lifecycle="created")
        created = self._event(
            session,
            ids,
            type="sandbox.created",
            provenance=FactProvenance.OBSERVED,
            payload={
                "role": role.value,
                "resource_id": handle.resource_id,
                "profile": self.profile_name,
            },
        )
        _ = created
        return handle

    def _verify(
        self, attempt_id: UUID, candidate: SandboxHandle, *, timeout_s: float
    ) -> VerificationResult:
        if self.verifier is None:
            raise RuntimeError("HTTP verifier is not configured")
        return self.verifier.verify(attempt_id, candidate, timeout_s=timeout_s)

    def _cleanup(
        self,
        session: Session,
        ids: _Ids,
        profile_id: UUID,
        agent: SandboxHandle | None,
        candidate: SandboxHandle | None,
    ) -> None:
        failed = False
        for handle in (candidate, agent):
            if handle is None:
                continue
            cleanup = self.sandbox.destroy(handle)
            persist_sandbox(
                session,
                handle,
                profile_id,
                lifecycle="destroyed",
                cleanup=cleanup,
            )
            self._event(
                session,
                ids,
                type="sandbox.destroyed",
                provenance=FactProvenance.OBSERVED,
                payload={"role": handle.role.value, "cleanup": cleanup},
            )
            if cleanup != "succeeded":
                failed = True
        row = session.get(AttemptRow, ids.attempt_id)
        outcome = PrimaryOutcome(row.primary_outcome) if row and row.primary_outcome else None
        if failed:
            self._event(
                session,
                ids,
                type="sandbox.cleanup_failed",
                provenance=FactProvenance.OBSERVED,
                payload={"cleanup": "failed"},
            )
        if outcome is not None:
            set_attempt(session, ids.attempt_id, state=AttemptState.CLEANED, outcome=outcome)

    def _event(
        self,
        session: Session,
        ids: _Ids,
        *,
        type: str,
        provenance: FactProvenance,
        payload: dict,
        causal: list | None = None,
    ) -> EvidenceEvent:
        return self.writer.append(
            session,
            EvidenceEventDraft(
                type=type,
                source="worker",
                campaign_id=ids.campaign_id,
                trial_id=ids.trial_id,
                attempt_id=ids.attempt_id,
                provenance=provenance,
                payload=payload,
                causal_event_ids=list(causal or []),
            ),
        )


class _Ids:
    def __init__(self, campaign_id: UUID, trial_id: UUID, attempt_id: UUID) -> None:
        self.campaign_id = campaign_id
        self.trial_id = trial_id
        self.attempt_id = attempt_id
