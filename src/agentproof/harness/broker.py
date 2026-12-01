"""Tool Broker: authorize, optional pre-dispatch fault, then sandbox dispatch."""

from __future__ import annotations

from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy.orm import Session

from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import FactProvenance, ToolState
from agentproof.evidence.models import EvidenceEventDraft
from agentproof.evidence.writer import EvidenceWriter
from agentproof.harness.faults import FaultDefinition
from agentproof.harness.tool_state import ToolExecution
from agentproof.sandbox.port import SandboxManager
from agentproof.sandbox.types import SandboxHandle

ALLOWED_TOOLS = frozenset({"read", "list", "write", "submit"})
ALLOWED_ROOT = "/workspace"


class ToolBroker:
    def __init__(
        self,
        sandbox: SandboxManager,
        writer: EvidenceWriter,
        *,
        fault: FaultDefinition | None = None,
        lose_result: bool = False,
    ) -> None:
        self.sandbox = sandbox
        self.writer = writer
        self.fault = fault
        self.lose_result = lose_result
        self.dispatch_count = 0
        self.sandbox_execs = 0

    def request(
        self,
        session: Session,
        *,
        campaign_id: UUID,
        trial_id: UUID,
        attempt_id: UUID,
        agent: SandboxHandle,
        tool: str,
        args: dict,
    ) -> ToolExecution:
        execution = ToolExecution(tool, args)
        req = self._event(
            session,
            campaign_id,
            trial_id,
            attempt_id,
            "tool.request",
            {"tool": tool, "args": {k: args[k] for k in args if k != "content"}},
        )
        if tool not in ALLOWED_TOOLS or not self._path_ok(tool, args):
            execution.transition(ToolState.DENIED)
            self._event(
                session,
                campaign_id,
                trial_id,
                attempt_id,
                "tool.denied",
                {"tool": tool},
                causal=[req.event_id],
            )
            return execution
        execution.transition(ToolState.AUTHORIZED)
        if self._cancel_requested(session, attempt_id):
            execution.transition(ToolState.CANCELLED)
            self._event(
                session,
                campaign_id,
                trial_id,
                attempt_id,
                "tool.cancelled",
                {"tool": tool},
                causal=[req.event_id],
            )
            return execution
        if self.fault and self.fault.matches(tool, self.dispatch_count) and tool != "submit":
            self.dispatch_count += 1
            execution.transition(ToolState.FAULTED_PRE_DISPATCH)
            self._event(
                session,
                campaign_id,
                trial_id,
                attempt_id,
                "tool.faulted_pre_dispatch",
                {"tool": tool, "mechanism": self.fault.mechanism.value},
                causal=[req.event_id],
            )
            return execution
        if tool == "submit":
            execution.transition(ToolState.DISPATCHED)
            execution.transition(ToolState.SUCCEEDED)
            return execution
        execution.transition(ToolState.DISPATCHED)
        dispatched = self._event(
            session,
            campaign_id,
            trial_id,
            attempt_id,
            "tool.dispatched",
            {"tool": tool},
            causal=[req.event_id],
        )
        self.dispatch_count += 1
        if self.lose_result or self._cancel_requested(session, attempt_id):
            execution.transition(ToolState.UNKNOWN)
            self._event(
                session,
                campaign_id,
                trial_id,
                attempt_id,
                "tool.unknown",
                {
                    "tool": tool,
                    "reason": "cancel" if not self.lose_result else "lost_result",
                },
                causal=[dispatched.event_id],
            )
            return execution
        self._dispatch(agent, tool, args)
        if self._cancel_requested(session, attempt_id):
            execution.transition(ToolState.UNKNOWN)
            self._event(
                session,
                campaign_id,
                trial_id,
                attempt_id,
                "tool.unknown",
                {"tool": tool, "reason": "cancel_after_dispatch"},
                causal=[dispatched.event_id],
            )
            return execution
        execution.transition(ToolState.SUCCEEDED)
        self._event(
            session,
            campaign_id,
            trial_id,
            attempt_id,
            "tool.succeeded",
            {"tool": tool},
            causal=[dispatched.event_id],
        )
        return execution

    def _dispatch(self, agent: SandboxHandle, tool: str, args: dict) -> None:
        self.sandbox_execs += 1
        if tool == "write":
            rel = str(PurePosixPath(args["path"]).name)
            self.sandbox.copy_in(agent, "/workspace", {rel: str(args["content"]).encode()})
            return
        if tool == "read":
            self.sandbox.exec(agent, ["python", "-c", f"print(open({args['path']!r}).read())"])
            return
        if tool == "list":
            self.sandbox.exec(agent, ["python", "-c", "import os; print(os.listdir('/workspace'))"])

    def _cancel_requested(self, session: Session, attempt_id: UUID) -> bool:
        row = session.get(AttemptRow, attempt_id)
        return bool(row is not None and row.cancel_requested)

    def _path_ok(self, tool: str, args: dict) -> bool:
        if tool == "submit":
            return True
        path = str(args.get("path") or "/workspace")
        resolved = str(PurePosixPath(path))
        return resolved == ALLOWED_ROOT or resolved.startswith(ALLOWED_ROOT + "/")

    def _event(self, session, campaign_id, trial_id, attempt_id, type: str, payload, causal=None):
        return self.writer.append(
            session,
            EvidenceEventDraft(
                type=type,
                source="broker",
                campaign_id=campaign_id,
                trial_id=trial_id,
                attempt_id=attempt_id,
                provenance=FactProvenance.OBSERVED,
                payload=payload,
                causal_event_ids=list(causal or []),
            ),
        )
