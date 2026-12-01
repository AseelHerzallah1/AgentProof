"""Worker loop: recover, claim, execute via AttemptExecutor, honor concurrency."""

from __future__ import annotations

import argparse
import time

from sqlalchemy import select

from agentproof.config import Settings
from agentproof.db.models.execution import AttemptRow
from agentproof.db.session import create_db_engine, make_session_factory
from agentproof.domain.enums import AttemptState
from agentproof.evidence.writer import EvidenceWriter
from agentproof.sandbox.fake import FakeSandboxManager
from agentproof.worker.coordinator import PostgresCoordinator
from agentproof.worker.execute import execute_attempt


def run(*, once: bool = False, poll_seconds: float = 1.0, settings: Settings | None = None) -> None:
    settings = settings or Settings.from_env()
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    coordinator = PostgresCoordinator()
    sandbox = _sandbox(settings)
    writer = EvidenceWriter()
    with factory() as session:
        coordinator.recover(session, writer=writer, sandbox=sandbox)
    while True:
        with factory() as session:
            claimed = coordinator.next_work(session, max_inflight=settings.max_inflight)
            if claimed is not None:
                execute_attempt(
                    session, claimed, sandbox=sandbox, writer=writer, settings=settings
                )
            elif once:
                return
            else:
                created = session.scalar(
                    select(AttemptRow.id).where(
                        AttemptRow.state == AttemptState.CREATED.value
                    ).limit(1)
                )
                if created is None and coordinator.inflight_count(session) == 0:
                    time.sleep(poll_seconds)
        if once:
            return
        if claimed is None:
            time.sleep(poll_seconds)


def drain(settings: Settings | None = None) -> None:
    """Execute until no created/inflight attempts remain (campaign CLI)."""
    settings = settings or Settings.from_env()
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    coordinator = PostgresCoordinator()
    sandbox = _sandbox(settings)
    writer = EvidenceWriter()
    with factory() as session:
        coordinator.recover(session, writer=writer, sandbox=sandbox)
    while True:
        with factory() as session:
            claimed = coordinator.next_work(session, max_inflight=settings.max_inflight)
            if claimed is None:
                created = session.scalar(
                    select(AttemptRow.id).where(
                        AttemptRow.state == AttemptState.CREATED.value
                    ).limit(1)
                )
                if created is None:
                    return
                continue
            execute_attempt(
                session,
                claimed,
                sandbox=sandbox,
                writer=writer,
                settings=settings,
            )


def _sandbox(settings: Settings):
    if settings.sandbox_mode == "gke":
        from agentproof.sandbox.types import InvalidWorkload

        raise InvalidWorkload(
            "refusing implicit GKE cluster access; inject a kube client"
        )
    if settings.sandbox_mode == "docker":
        import docker
        from agentproof.sandbox.docker_dev import LocalDockerDevSandbox

        return LocalDockerDevSandbox(docker.from_env())
    return FakeSandboxManager()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="AgentProof worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Claim at most one attempt, execute if a frozen plan exists, and exit",
    )
    args = parser.parse_args(argv)
    run(once=args.once)


if __name__ == "__main__":
    main()
