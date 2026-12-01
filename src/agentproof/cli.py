"""Campaign CLI: register, run, investigate, timelines, reports, findings."""

from __future__ import annotations

import argparse
import json
import sys
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.diff import first_divergence, format_diff
from agentproof.campaign.finding import auto_record, format_finding, record_finding
from agentproof.campaign.investigate import (
    DEFAULT_HYPOTHESIS,
    create_investigation,
    failed_naive_fault_attempt,
)
from agentproof.campaign.report import build_report, format_report
from agentproof.campaign.seed import register_catalog
from agentproof.campaign.timeline import attempt_timeline, format_timeline
from agentproof.config import Settings
from agentproof.db.models.execution import AttemptRow, CampaignPlanRow, TrialRow
from agentproof.db.session import create_db_engine, make_session_factory
from agentproof.domain.enums import CampaignKind, FindingLabel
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
    inv = sub.add_parser("investigate", help="Create and run an investigation campaign")
    inv.add_argument("--from-attempt", required=True)
    inv.add_argument("--hypothesis", default=DEFAULT_HYPOTHESIS)
    inv.add_argument("--repetitions", type=int, default=3)
    inv.add_argument("--remove-fault", action="store_true")
    inv.add_argument("--agent-kind", choices=["naive", "retry"])
    inv.add_argument("--vary", action="store_true", help="2x2 agents x conditions")
    inv.add_argument("--sandbox", choices=["fake", "docker"], default="fake")
    demo = sub.add_parser("investigate-demo", help="Phase 5 fixture investigation demo")
    demo.add_argument("--sandbox", choices=["fake", "docker"], default="fake")
    demo.add_argument("--repetitions", type=int, default=2)
    diff_p = sub.add_parser("diff", help="First divergence between two attempts")
    diff_p.add_argument("--left", required=True)
    diff_p.add_argument("--right", required=True)
    find_p = sub.add_parser("finding", help="Record a labeled finding")
    find_p.add_argument("--campaign", required=True)
    find_p.add_argument("--label", required=True, choices=[item.value for item in FindingLabel])
    find_p.add_argument("--statement", required=True)
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if args.cmd == "run":
        return _run(settings, args.sandbox, args.kind, args.repetitions)
    if args.cmd == "register":
        return _register(settings, args.kind, args.repetitions)
    if args.cmd == "investigate":
        return _investigate(settings, args)
    if args.cmd == "investigate-demo":
        return _investigate_demo(settings, args.sandbox, args.repetitions)
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    with factory() as session:
        if args.cmd == "timeline":
            print(format_timeline(attempt_timeline(session, UUID(args.attempt))))
            return 0
        if args.cmd == "diff":
            print(format_diff(first_divergence(session, UUID(args.left), UUID(args.right))))
            return 0
        if args.cmd == "finding":
            row = record_finding(
                session,
                campaign_id=UUID(args.campaign),
                label=args.label,
                statement=args.statement,
            )
            print(format_finding(row))
            return 0
        print(format_report(build_report(session, UUID(args.campaign))))
        return 0


def _run(settings: Settings, sandbox: str, kind: str, repetitions: int) -> int:
    settings, image = _sandbox_settings(settings, sandbox)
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
        print(
            json.dumps(
                {
                    "campaign_id": str(campaign_id),
                    "evidence_class": report["evidence_class"],
                }
            )
        )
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


def _investigate(settings: Settings, args: argparse.Namespace) -> int:
    settings, _image = _sandbox_settings(settings, args.sandbox)
    spec: dict = {}
    if args.vary:
        spec = {"vary_agents": True, "vary_conditions": True}
    elif args.remove_fault:
        spec["remove_fault"] = True
    if args.agent_kind:
        spec["agent_kind"] = args.agent_kind
    if not spec:
        spec = {"vary_agents": True, "vary_conditions": True}
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    with factory() as session:
        campaign_id = create_investigation(
            session,
            parent_attempt_id=UUID(args.from_attempt),
            hypothesis=args.hypothesis,
            intervention=spec,
            repetitions=args.repetitions,
        )
    drain(settings)
    with factory() as session:
        finding = auto_record(session, campaign_id)
        report = build_report(session, campaign_id)
        print(format_report(report))
        print(format_finding(finding, report))
    return 0


def _investigate_demo(settings: Settings, sandbox: str, repetitions: int) -> int:
    settings, image = _sandbox_settings(settings, sandbox)
    engine = create_db_engine(settings.database_url)
    factory = make_session_factory(engine)
    with factory() as session:
        ids = register_catalog(
            session,
            image_digest=image,
            kind=CampaignKind.RELIABILITY,
            repetitions=1,
            fixtures=("http_ping",),
        )
        parent_campaign = ids["campaign"]
    drain(settings)
    with factory() as session:
        parent_id = failed_naive_fault_attempt(session, parent_campaign)  # type: ignore[arg-type]
        if parent_id is None:
            print("no naive+fault failure to investigate", file=sys.stderr)
            return 1
        print(format_timeline(attempt_timeline(session, parent_id)))
        print(f"hypothesis={DEFAULT_HYPOTHESIS}")
        child_id = create_investigation(
            session,
            parent_attempt_id=parent_id,
            hypothesis=DEFAULT_HYPOTHESIS,
            intervention={"vary_agents": True, "vary_conditions": True},
            repetitions=repetitions,
        )
    drain(settings)
    with factory() as session:
        finding = auto_record(session, child_id)
        report = build_report(session, child_id)
        print(format_report(report))
        print(format_finding(finding, report))
        pair = _naive_retry_fault_pair(session, child_id)
        if pair:
            print(format_diff(first_divergence(session, pair[0], pair[1])))
        print(
            json.dumps(
                {
                    "parent_attempt_id": str(parent_id),
                    "campaign_id": str(child_id),
                    "finding_label": finding.label,
                    "evidence_class": report["evidence_class"],
                }
            )
        )
    return 0


def _naive_retry_fault_pair(session: Session, campaign_id: UUID) -> tuple[UUID, UUID] | None:
    plan = session.scalars(
        select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == campaign_id)
    ).one_or_none()
    if plan is None:
        return None
    snapshot = plan.snapshot
    naive = retry = None
    for trial in session.scalars(select(TrialRow).where(TrialRow.campaign_id == campaign_id)):
        agent = (snapshot.get("agents") or {}).get(str(trial.agent_version_id), {})
        condition = (snapshot.get("conditions") or {}).get(str(trial.condition_id), {})
        if condition.get("name") != "pre_dispatch_fault":
            continue
        attempt = session.scalars(
            select(AttemptRow).where(AttemptRow.trial_id == trial.id)
        ).first()
        if attempt is None:
            continue
        if agent.get("kind") == "naive" and naive is None:
            naive = attempt.id
        if agent.get("kind") == "retry" and retry is None:
            retry = attempt.id
    if naive is None or retry is None:
        return None
    return naive, retry


def _sandbox_settings(settings: Settings, sandbox: str) -> tuple[Settings, str]:
    image = settings.agent_image or "sha256:fixture"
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
    return settings, image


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
