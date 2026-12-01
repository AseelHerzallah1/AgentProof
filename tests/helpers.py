"""Shared helpers for Alembic-backed SQLite tests."""

from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from agentproof.db.models.execution import AttemptRow, CampaignRow, TrialRow
from agentproof.db.models.versions import (
    AgentVersionRow,
    EnvironmentVersionRow,
    RuntimeProfileRevisionRow,
    TaskVersionRow,
    VerifierVersionRow,
)

ROOT = Path(__file__).resolve().parents[1]


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def migrated_engine(url: str, *, revision: str = "head") -> Engine:
    command.upgrade(alembic_config(url), revision)

    engine = create_engine(
        url,
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    return engine


def seed_minimal_attempt(engine: Engine) -> dict[str, UUID]:
    ids = {
        key: uuid4()
        for key in (
            "verifier",
            "task",
            "agent",
            "env",
            "profile",
            "campaign",
            "trial",
            "attempt",
        )
    }
    with Session(engine) as session:
        session.add(VerifierVersionRow(id=ids["verifier"], name="v"))
        session.flush()
        session.add_all(
            [
                TaskVersionRow(
                    id=ids["task"],
                    objective="obj",
                    verifier_version_id=ids["verifier"],
                ),
                AgentVersionRow(id=ids["agent"], adapter_name="inhouse"),
                EnvironmentVersionRow(
                    id=ids["env"],
                    image_digest="sha256:abc",
                    platform="linux/amd64",
                ),
                RuntimeProfileRevisionRow(
                    id=ids["profile"],
                    name="local-docker-dev",
                    isolation_class="non-conforming",
                ),
                CampaignRow(id=ids["campaign"], kind="evaluation"),
            ]
        )
        session.flush()
        session.add(
            TrialRow(
                id=ids["trial"],
                campaign_id=ids["campaign"],
                task_version_id=ids["task"],
                agent_version_id=ids["agent"],
                environment_version_id=ids["env"],
                runtime_profile_revision_id=ids["profile"],
                verifier_version_id=ids["verifier"],
                repetition_index=1,
                workload_class="trusted_fixture",
            )
        )
        session.flush()
        session.add(
            AttemptRow(
                id=ids["attempt"],
                trial_id=ids["trial"],
                attempt_number=1,
                workload_class="trusted_fixture",
                state="created",
            )
        )
        session.commit()
    return ids
