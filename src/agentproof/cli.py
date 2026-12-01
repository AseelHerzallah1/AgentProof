"""Campaign CLI: register, run, inspect timelines, print fixture-deterministic reports."""

from __future__ import annotations

import argparse
import json
import sys
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.report import build_report, format_report
from agentproof.campaign.seed import register_catalog
from agentproof.config import Settings
from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.session import create_db_engine, make_session_factory
from agentproof.domain.enums import CampaignKind
from agentproof.worker.run import drain


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AgentProof campaign CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run", help="Freeze, expand, execute, and print a report")
    run_p.add_argument("--sandbox", choices=["fake", "docker"], default="fake")
    run_p.add_argument("--kind", choices=["reliability", "evaluation"], default="reliability")
    run_p.add_argument("--repetitions", type=int, default=3)
    reg = sub.add_parser("register", help="Register catalog versions and freeze a plan")
    reg.add_argument("--kind", choices=["reliability", "evaluation"], default="reliability")
    reg.add_argument("--repetitions", type=int, default=3)
    tl = sub.add_parser("timeline", help="Print evidence events for an attempt")
    tl.add_argument("--attempt", required=True)
    report_p = sub.add_parser("report", help="Print a coverage-aware campaign report")
    report_p.add_argument("--campaign", required=True)
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if args.cmd == "run":
        return _run(settings, args.sandbox, args.kind, args.repetitions)
    if args.cmd == "register":
        return _register(settings, args.kind, args.repetitions)
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    with factory() as session:
        if args.cmd == "timeline":
            print(_timeline(session, UUID(args.attempt)))
            return 0
        print(format_report(build_report(session, UUID(args.campaign))))
        return 0


def _run(settings: Settings, sandbox: str, kind: str, repetitions: int) -> int:
    image = settings.agent_image or "sha256:fixture"
    verifier_image = settings.verifier_image
    if sandbox == "docker":
        image = settings.agent_image or _build_agent_image()
        verifier_image = settings.verifier_image or _build_verifier_image()
        settings = settings.model_copy(
            update={
                "sandbox_mode": "docker",
                "agent_image": image,
                "verifier_image": verifier_image,
            }
        )
    else:
        settings = settings.model_copy(update={"sandbox_mode": "fake"})
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    with factory() as session:
        ids = register_catalog(
            session,
            image_digest=image,
            kind=CampaignKind(kind),
            repetitions=repetitions,
            evaluation_only=kind == "evaluation",
        )
        campaign_id = ids["campaign"]
    drain(settings)
    with factory() as session:
        report = build_report(session, campaign_id)  # type: ignore[arg-type]
        print(format_report(report))
        payload = {
            "campaign_id": str(campaign_id),
            "evidence_class": report["evidence_class"],
        }
        print(json.dumps(payload))
    return 0


def _register(settings: Settings, kind: str, repetitions: int) -> int:
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    with factory() as session:
        ids = register_catalog(
            session,
            kind=CampaignKind(kind),
            repetitions=repetitions,
            evaluation_only=kind == "evaluation",
        )
        print(json.dumps({"campaign_id": str(ids["campaign"])}))
    return 0


def _timeline(session: Session, attempt_id: UUID) -> str:
    events = session.scalars(
        select(EvidenceEventRow)
        .where(EvidenceEventRow.attempt_id == attempt_id)
        .order_by(EvidenceEventRow.seq)
    ).all()
    if not events:
        return f"no events for attempt {attempt_id}"
    lines = [f"attempt={attempt_id} events={len(events)}"]
    for event in events:
        lines.append(f"  seq={event.seq} {event.type} source={event.source}")
    return "\n".join(lines)


def _build_agent_image() -> str:
    import docker
    from agentproof.paths import IMAGE_AGENT_DIR

    client = docker.from_env()
    image, _logs = client.images.build(
        path=str(IMAGE_AGENT_DIR), rm=True, tag="agentproof-agent:p3"
    )
    return image.id


def _build_verifier_image() -> str:
    import docker
    from agentproof.paths import IMAGE_VERIFIER_DIR

    client = docker.from_env()
    image, _logs = client.images.build(
        path=str(IMAGE_VERIFIER_DIR), rm=True, tag="agentproof-verifier:p3"
    )
    return image.id


if __name__ == "__main__":
    sys.exit(main())
