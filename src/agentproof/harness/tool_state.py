"""Tool execution state machine (AD-010). Illegal transitions are rejected."""

from __future__ import annotations

from agentproof.domain.enums import ToolState
from agentproof.domain.ids import new_id

_TRANSITIONS: dict[ToolState, frozenset[ToolState]] = {
    ToolState.REQUESTED: frozenset({ToolState.AUTHORIZED, ToolState.DENIED}),
    ToolState.AUTHORIZED: frozenset(
        {ToolState.DISPATCHED, ToolState.CANCELLED, ToolState.FAULTED_PRE_DISPATCH}
    ),
    ToolState.DISPATCHED: frozenset(
        {ToolState.SUCCEEDED, ToolState.FAILED, ToolState.TIMED_OUT, ToolState.UNKNOWN}
    ),
}


class IllegalTransition(ValueError):
    """Attempted a tool-state change that the protocol does not allow."""


class ToolExecution:
    def __init__(self, tool: str, args: dict) -> None:
        self.id = new_id()
        self.tool = tool
        self.args = args
        self.state = ToolState.REQUESTED

    def transition(self, target: ToolState) -> None:
        allowed = _TRANSITIONS.get(self.state, frozenset())
        if target not in allowed:
            raise IllegalTransition(f"{self.state.value} -> {target.value}")
        self.state = target
