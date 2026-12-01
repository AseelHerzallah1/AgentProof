"""Worker loop: claim a created attempt and no-op (harness arrives in later phases)."""

from __future__ import annotations

import argparse
import time

from agentproof.config import Settings
from agentproof.db.session import create_db_engine, make_session_factory
from agentproof.worker.coordinator import PostgresCoordinator


def run(*, once: bool = False, poll_seconds: float = 1.0) -> None:
    settings = Settings.from_env()
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    coordinator = PostgresCoordinator()
    while True:
        with factory() as session:
            coordinator.claim_next(session)
        if once:
            return
        time.sleep(poll_seconds)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="AgentProof worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Claim at most one attempt and exit",
    )
    args = parser.parse_args(argv)
    run(once=args.once)


if __name__ == "__main__":
    main()
