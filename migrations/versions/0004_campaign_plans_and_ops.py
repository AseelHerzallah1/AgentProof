"""campaign plans, conditions, cancel flag, agent policy, task fixture

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-01

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "conditions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", _TS, server_default=sa.func.now(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_conditions_name"),
    )
    op.create_table(
        "campaign_plans",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", _TS, server_default=sa.func.now(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("campaign_id", name="uq_campaign_plans_campaign"),
    )
    op.add_column(
        "attempts",
        sa.Column("cancel_requested", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "attempts",
        sa.Column("missing_reason", sa.String(length=255), nullable=True),
    )
    op.add_column("agent_versions", sa.Column("policy_json", sa.JSON(), nullable=True))
    op.add_column(
        "task_versions",
        sa.Column("fixture_name", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("task_versions", "fixture_name")
    op.drop_column("agent_versions", "policy_json")
    op.drop_column("attempts", "missing_reason")
    op.drop_column("attempts", "cancel_requested")
    op.drop_table("campaign_plans")
    op.drop_table("conditions")
