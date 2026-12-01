"""Task 0.9: exclusive created → admitted claim."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import AttemptState
from agentproof.worker.coordinator import PostgresCoordinator


def test_claim_marks_created_admitted(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    coordinator = PostgresCoordinator()
    with Session(engine) as session:
        claimed = coordinator.claim_attempt(session, ids["attempt"])
    assert claimed is not None
    assert claimed.state is AttemptState.ADMITTED
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        assert row is not None
        assert row.state == AttemptState.ADMITTED.value
    engine.dispose()


def test_claim_is_exclusive(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    factory = sessionmaker(bind=engine)
    coordinator = PostgresCoordinator()

    def _claim(_: int) -> bool:
        with factory() as session:
            return coordinator.claim_attempt(session, ids["attempt"]) is not None

    with ThreadPoolExecutor(max_workers=8) as pool:
        wins = list(pool.map(_claim, range(8)))

    assert sum(wins) == 1
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        assert row is not None
        assert row.state == AttemptState.ADMITTED.value
    engine.dispose()


def test_claim_next_no_op_when_empty(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    coordinator = PostgresCoordinator()
    with Session(engine) as session:
        assert coordinator.claim_next(session) is None
    engine.dispose()
