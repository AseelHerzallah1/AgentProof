"""Mediated loop: fake model → broker → budgets. Sandbox has no model credentials."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from agentproof.domain.enums import FactProvenance, PrimaryOutcome, ToolState
from agentproof.evidence.models import EvidenceEventDraft
from agentproof.evidence.writer import EvidenceWriter
from agentproof.harness.broker import ToolBroker
from agentproof.harness.model import ModelAccess, ModelRequest
from agentproof.sandbox.types import SandboxHandle


class MediatedRunner:
    def __init__(
        self,
        model: ModelAccess,
        broker: ToolBroker,
        writer: EvidenceWriter,
        *,
        max_steps: int = 8,
        max_tools: int = 8,
        requested_model: str = "fake-repair",
    ) -> None:
        self.model = model
        self.broker = broker
        self.writer = writer
        self.max_steps = max_steps
        self.max_tools = max_tools
        self.requested_model = requested_model

    def run(
        self,
        session: Session,
        *,
        campaign_id: UUID,
        trial_id: UUID,
        attempt_id: UUID,
        agent: SandboxHandle,
    ) -> PrimaryOutcome | None:
        tools = 0
        for step in range(self.max_steps):
            result = self.model.complete(
                ModelRequest(
                    requested_model=self.requested_model,
                    messages=[{"role": "user", "content": "repair"}],
                )
            )
            payload = {
                "requested_model": result.requested_model,
                "effective_model": result.effective_model,
                "usage_missing": result.usage_missing,
                "cached": result.cached,
                "fallback_used": result.fallback_used,
            }
            if result.usage is not None:
                payload["usage"] = result.usage
            self.writer.append(
                session,
                EvidenceEventDraft(
                    type="model.call",
                    source="model_access",
                    campaign_id=campaign_id,
                    trial_id=trial_id,
                    attempt_id=attempt_id,
                    provenance=FactProvenance.OBSERVED,
                    payload=payload,
                ),
            )
            if result.usage is not None and result.usage_missing:
                raise RuntimeError("usage_missing cannot coexist with numeric usage")
            if result.done or result.tool == "submit":
                if result.tool == "submit":
                    self.broker.request(
                        session,
                        campaign_id=campaign_id,
                        trial_id=trial_id,
                        attempt_id=attempt_id,
                        agent=agent,
                        tool="submit",
                        args={},
                    )
                return None
            if result.tool is None:
                return None
            tools += 1
            if tools > self.max_tools:
                return PrimaryOutcome.BUDGET_EXCEEDED
            execution = self.broker.request(
                session,
                campaign_id=campaign_id,
                trial_id=trial_id,
                attempt_id=attempt_id,
                agent=agent,
                tool=result.tool,
                args=result.args,
            )
            if execution.state is ToolState.UNKNOWN:
                return PrimaryOutcome.UNKNOWN_AMBIGUOUS
            stopped = {ToolState.DENIED, ToolState.FAULTED_PRE_DISPATCH, ToolState.FAILED}
            if execution.state in stopped:
                return None
            _ = step
        return PrimaryOutcome.BUDGET_EXCEEDED
