"""Task 0.5: store-assigned evidence seq, unique constraint, concurrent producers."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import FactProvenance
from agentproof.evidence import AttemptNotFound, EvidenceEventDraft, EvidenceWriter


def _draft(ids: dict, source: str = "harness") -> EvidenceEventDraft:
    return EvidenceEventDraft(
        type="test_event",
        source=source,
        campaign_id=ids["campaign"],
        trial_id=ids["trial"],
        attempt_id=ids["attempt"],
        provenance=FactProvenance.OBSERVED,
    )


def test_head_creates_evidence_events(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ev.db'}")
    names = set(inspect(engine).get_table_names())
    constraints = inspect(engine).get_unique_constraints("evidence_events")
    engine.dispose()
    assert "evidence_events" in names
    assert any(
        c["name"] == "uq_evidence_attempt_seq" and c["column_names"] == ["attempt_id", "seq"]
        for c in constraints
    )


def test_draft_has_no_seq_field() -> None:
    assert "seq" not in EvidenceEventDraft.model_fields


def test_draft_rejects_caller_supplied_seq() -> None:
    with pytest.raises(ValidationError):
        EvidenceEventDraft(
            type="x",
            source="y",
            campaign_id=uuid4(),
            trial_id=uuid4(),
            attempt_id=uuid4(),
            provenance=FactProvenance.OBSERVED,
            seq=1,
        )


def test_append_assigns_monotonic_seq(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ev.db'}")
    ids = seed_minimal_attempt(engine)
    writer = EvidenceWriter()
    with Session(engine) as session:
        first = writer.append(session, _draft(ids, "sandbox"))
        second = writer.append(session, _draft(ids, "broker"))
    assert first.seq == 1
    assert second.seq == 2
    assert first.event_id != second.event_id
    engine.dispose()


def test_seq_is_scoped_per_attempt(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ev.db'}")
    ids = seed_minimal_attempt(engine)
    other_attempt = uuid4()
    with Session(engine) as session:
        session.add(
            AttemptRow(
                id=other_attempt,
                trial_id=ids["trial"],
                attempt_number=2,
                workload_class="trusted_fixture",
                state="created",
            )
        )
        session.commit()
    writer = EvidenceWriter()
    other_ids = {**ids, "attempt": other_attempt}
    with Session(engine) as session:
        a = writer.append(session, _draft(ids))
        b = writer.append(session, _draft(other_ids))
    assert a.seq == 1
    assert b.seq == 1
    engine.dispose()


def test_append_unknown_attempt_raises(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ev.db'}")
    seed_minimal_attempt(engine)
    writer = EvidenceWriter()
    missing = EvidenceEventDraft(
        type="x",
        source="y",
        campaign_id=uuid4(),
        trial_id=uuid4(),
        attempt_id=uuid4(),
        provenance=FactProvenance.OBSERVED,
    )
    with Session(engine) as session, pytest.raises(AttemptNotFound):
        writer.append(session, missing)
    engine.dispose()


def test_unique_attempt_seq_constraint(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ev.db'}")
    ids = seed_minimal_attempt(engine)

    def _row() -> EvidenceEventRow:
        return EvidenceEventRow(
            id=uuid4(),
            schema_version=1,
            type="t",
            source="s",
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            seq=1,
            provenance="observed",
            payload={},
            artifact_ids=[],
            causal_event_ids=[],
        )

    with Session(engine) as session:
        session.add(_row())
        session.commit()
        session.add(_row())
        with pytest.raises(IntegrityError):
            session.commit()
    engine.dispose()


def test_concurrent_appends_unique_monotonic_seq(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ev.db'}")
    ids = seed_minimal_attempt(engine)
    factory = sessionmaker(bind=engine)
    writer = EvidenceWriter()
    n = 20

    def _one(_: int) -> int:
        with factory() as session:
            return writer.append(session, _draft(ids)).seq

    with ThreadPoolExecutor(max_workers=8) as pool:
        seqs = list(pool.map(_one, range(n)))

    assert sorted(seqs) == list(range(1, n + 1))
    with Session(engine) as session:
        stored = session.scalars(
            select(EvidenceEventRow.seq).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        counter = session.scalars(
            select(AttemptRow.event_seq_counter).where(AttemptRow.id == ids["attempt"])
        ).one()
    assert sorted(stored) == list(range(1, n + 1))
    assert len(set(stored)) == n
    assert counter == n
    engine.dispose()
