"""FaultDefinition: target + mechanism + schedule (AD-010)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from agentproof.domain.enums import FaultMechanism


class FaultDefinition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    target: str
    mechanism: FaultMechanism = FaultMechanism.PRE_DISPATCH_ERROR
    schedule: str = Field(default="first")

    def matches(self, tool: str, dispatch_index: int) -> bool:
        if self.target not in {tool, "*"}:
            return False
        if self.schedule == "always":
            return True
        return self.schedule == "first" and dispatch_index == 0
