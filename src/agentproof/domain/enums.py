"""Closed vocabularies for campaigns, workloads, attempt lifecycle, and outcomes."""

from enum import StrEnum


class CampaignKind(StrEnum):
    """Typed campaigns share one trial/attempt substrate (AD-005)."""

    EVALUATION = "evaluation"
    RELIABILITY = "reliability"
    INVESTIGATION = "investigation"
    RUNTIME = "runtime"


class WorkloadClass(StrEnum):
    """What may run on a given sandbox profile (AD-006)."""

    TRUSTED_FIXTURE = "trusted_fixture"
    UNTRUSTED_AGENT = "untrusted_agent"


class AttemptState(StrEnum):
    """Coordinator v1 states (ARCHITECTURE §9.2)."""

    CREATED = "created"
    ADMITTED = "admitted"
    SANDBOX_ALLOCATED = "sandbox_allocated"
    AGENT_RUNNING = "agent_running"
    EXPORTED = "exported"
    VERIFYING = "verifying"
    FINALIZED = "finalized"
    CLEANED = "cleaned"
    CANCELLED = "cancelled"
    FAILED_INFRASTRUCTURE = "failed_infrastructure"
    FAILED_INVALID_CONFIG = "failed_invalid_config"


class SandboxRole(StrEnum):
    """Attempt-owned sandbox role (evaluation uses agent + candidate)."""

    AGENT = "agent"
    CANDIDATE = "candidate"


class FactProvenance(StrEnum):
    """How an evidence fact was obtained (ARCHITECTURE §12.2)."""

    PLANNED = "planned"
    OBSERVED = "observed"
    REPORTED_BY_AGENT = "reported_by_agent"
    VERIFIED = "verified"
    INFERRED = "inferred"


class ToolState(StrEnum):
    """Brokered tool execution states (ARCHITECTURE §11)."""

    REQUESTED = "requested"
    AUTHORIZED = "authorized"
    DENIED = "denied"
    DISPATCHED = "dispatched"
    CANCELLED = "cancelled"
    FAULTED_PRE_DISPATCH = "faulted_pre_dispatch"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    UNKNOWN = "unknown"


class FaultMechanism(StrEnum):
    PRE_DISPATCH_ERROR = "pre_dispatch_error"


class ModelBackend(StrEnum):
    FAKE = "fake"
    DIRECT = "direct"
    GATEWAY = "gateway"


class FindingLabel(StrEnum):
    """Investigation conclusion labels (AD-005). Not a unique-root-cause claim."""

    OBSERVED = "observed"
    CORRELATED = "correlated"
    EXPERIMENTALLY_SUPPORTED = "experimentally_supported"
    INCONCLUSIVE = "inconclusive"


class PrimaryOutcome(StrEnum):
    """Mutually exclusive attempt result (AD-011). Faults are events, not a second primary."""

    SUCCESS = "success"
    AGENT_FAILURE = "agent_failure"
    BUDGET_EXCEEDED = "budget_exceeded"
    MODEL_PROVIDER_ERROR = "model_provider_error"
    INFRASTRUCTURE_ERROR = "infrastructure_error"
    INVALID_CONFIG = "invalid_config"
    CANCELLED = "cancelled"
    UNKNOWN_AMBIGUOUS = "unknown_ambiguous"
