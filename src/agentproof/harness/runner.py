"""Mediated loop: fake model → broker → budgets. Sandbox has no model credentials."""

from __future__ import annotations

import time
from uuid import UUID

from sqlalchemy.orm import Session

from agentproof.db.models.execution import AttemptRow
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
        max_wall_s: float = 60,
        max_fake_tokens: int = 1000,
        requested_model: str = "fake-repair",
    ) -> None:
        self.model = model
        self.broker = broker
        self.writer = writer
        self.max_steps = max_steps
        self.max_tools = max_tools
        self.max_wall_s = max_wall_s
        self.max_fake_tokens = max_fake_tokens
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
        fake_tokens = 0
        started = time.monotonic()
        for step in range(self.max_steps):
            if time.monotonic() - started > self.max_wall_s:
                return PrimaryOutcome.BUDGET_EXCEEDED
            row = session.get(AttemptRow, attempt_id)
            if row is not None and row.cancel_requested:
                return PrimaryOutcome.CANCELLED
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
            if result.usage is not None:
                fake_tokens += int(result.usage.get("prompt_tokens", 0))
                fake_tokens += int(result.usage.get("completion_tokens", 0))
            else:
                fake_tokens += 1
            if fake_tokens > self.max_fake_tokens:
                return PrimaryOutcome.BUDGET_EXCEEDED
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
            if execution.state is ToolState.CANCELLED:
                return PrimaryOutcome.CANCELLED
            if execution.state is ToolState.UNKNOWN:
                latest = session.get(AttemptRow, attempt_id)
                if latest is not None and latest.cancel_requested:
                    return PrimaryOutcome.CANCELLED
                return PrimaryOutcome.UNKNOWN_AMBIGUOUS
            if execution.state is ToolState.FAULTED_PRE_DISPATCH:
                continue
            stopped = {ToolState.DENIED, ToolState.FAILED}
            if execution.state in stopped:
                return None
            _ = step
        return PrimaryOutcome.BUDGET_EXCEEDED
