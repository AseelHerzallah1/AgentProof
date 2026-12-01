"""Spend kill-switch and cluster lifetime bound (AD-015)."""

from __future__ import annotations

import time

from agentproof.sandbox.types import InvalidWorkload


class SpendBlocked(InvalidWorkload):
    """Kill-switch or cluster lifetime bound refused a create."""


class SpendGuard:
    def __init__(
        self,
        *,
        kill_switch: bool = False,
        started_at: float | None = None,
        max_lifetime_s: int = 14400,
    ) -> None:
        self.kill_switch = kill_switch
        self.started_at = started_at if started_at is not None else time.time()
        self.max_lifetime_s = max_lifetime_s

    def check(self) -> None:
        if self.kill_switch:
            raise SpendBlocked("spend kill-switch engaged")
        if time.time() - self.started_at > self.max_lifetime_s:
            raise SpendBlocked("max cluster lifetime exceeded")
