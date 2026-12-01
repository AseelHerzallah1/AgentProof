"""Task 0.4: campaign/trial/attempt/sandbox tables; unique attempts; no deletes."""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from tests.helpers import alembic_config, migrated_engine, seed_minimal_attempt

from agentproof.db.models.execution import AttemptRow, SandboxResourceRow, TrialRow

EXECUTION_TABLES = {"campaigns", "trials", "attempts", "sandbox_resources"}


def test_head_creates_execution_tables(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    names = set(inspect(engine).get_table_names())
    engine.dispose()
    assert EXECUTION_TABLES <= names


def test_downgrade_0002_drops_execution_keeps_registry(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    cfg = alembic_config(url)
    command.upgrade(cfg, "0002")
    command.downgrade(cfg, "0001")
    engine = create_engine(url)
    names = set(inspect(engine).get_table_names())
    engine.dispose()
    assert names.isdisjoint(EXECUTION_TABLES)
    assert "task_versions" in names


def test_attempt_id_is_unique(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    with Session(engine) as session:
        session.add(
            AttemptRow(
                id=ids["attempt"],
                trial_id=ids["trial"],
                attempt_number=2,
                workload_class="trusted_fixture",
                state="created",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
    engine.dispose()


def test_attempt_number_unique_per_trial(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    with Session(engine) as session:
        session.add(
            AttemptRow(
                id=uuid4(),
                trial_id=ids["trial"],
                attempt_number=1,
                workload_class="trusted_fixture",
                state="created",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
    engine.dispose()


def test_cannot_delete_trial_that_has_attempts(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    with Session(engine) as session:
        session.delete(session.get(TrialRow, ids["trial"]))
        with pytest.raises(IntegrityError, match="FOREIGN KEY|foreign key"):
            session.commit()
    engine.dispose()


def test_cannot_delete_attempt_that_has_sandbox_resource(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    with Session(engine) as session:
        session.add(
            SandboxResourceRow(
                id=uuid4(),
                attempt_id=ids["attempt"],
                role="agent",
                runtime_profile_revision_id=ids["profile"],
                lifecycle_state="created",
                cleanup_state="pending",
            )
        )
        session.commit()
        session.delete(session.get(AttemptRow, ids["attempt"]))
        with pytest.raises(IntegrityError, match="FOREIGN KEY|foreign key"):
            session.commit()
    engine.dispose()


def test_sandbox_role_unique_per_attempt(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    with Session(engine) as session:
        session.add(
            SandboxResourceRow(
                id=uuid4(),
                attempt_id=ids["attempt"],
                role="agent",
                runtime_profile_revision_id=ids["profile"],
                lifecycle_state="created",
                cleanup_state="pending",
            )
        )
        session.commit()
        session.add(
            SandboxResourceRow(
                id=uuid4(),
                attempt_id=ids["attempt"],
                role="agent",
                runtime_profile_revision_id=ids["profile"],
                lifecycle_state="created",
                cleanup_state="pending",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
    engine.dispose()


def test_attempt_has_state_and_seq_counter(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    columns = {c["name"] for c in inspect(engine).get_columns("attempts")}
    fks = inspect(engine).get_foreign_keys("attempts")
    engine.dispose()
    assert {"state", "event_seq_counter", "primary_outcome"} <= columns
    assert all((fk.get("ondelete") or "RESTRICT").upper() == "RESTRICT" for fk in fks)
