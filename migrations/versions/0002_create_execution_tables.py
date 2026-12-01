"""create campaign, trial, attempt, and sandbox resource tables

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "campaigns",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", _TS, server_default=sa.func.now(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "trials",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", _TS, server_default=sa.func.now(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("task_version_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_version_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("environment_version_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("runtime_profile_revision_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("verifier_version_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("repetition_index", sa.Integer(), nullable=False),
        sa.Column("workload_class", sa.String(length=32), nullable=False),
        sa.Column("condition_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"]),
        sa.ForeignKeyConstraint(["task_version_id"], ["task_versions.id"]),
        sa.ForeignKeyConstraint(["agent_version_id"], ["agent_versions.id"]),
        sa.ForeignKeyConstraint(["environment_version_id"], ["environment_versions.id"]),
        sa.ForeignKeyConstraint(
            ["runtime_profile_revision_id"], ["runtime_profile_revisions.id"]
        ),
        sa.ForeignKeyConstraint(["verifier_version_id"], ["verifier_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "attempts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", _TS, server_default=sa.func.now(), nullable=False),
        sa.Column("trial_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("workload_class", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("primary_outcome", sa.String(length=32), nullable=True),
        sa.Column("event_seq_counter", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(["trial_id"], ["trials.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trial_id", "attempt_number", name="uq_attempts_trial_number"),
    )
    op.create_table(
        "sandbox_resources",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", _TS, server_default=sa.func.now(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("runtime_profile_revision_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("lifecycle_state", sa.String(length=32), nullable=False),
        sa.Column("cleanup_state", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["runtime_profile_revision_id"], ["runtime_profile_revisions.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("attempt_id", "role", name="uq_sandbox_attempt_role"),
    )


def downgrade() -> None:
    op.drop_table("sandbox_resources")
    op.drop_table("attempts")
    op.drop_table("trials")
    op.drop_table("campaigns")
