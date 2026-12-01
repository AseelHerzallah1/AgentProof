"""Phase 5: investigation campaigns, findings, timelines, and diffs."""

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.conftest import TEST_API_KEY
from tests.helpers import migrated_engine

from agentproof.api.app import create_app
from agentproof.campaign.diff import LIMITATION, first_divergence
from agentproof.campaign.finding import record_finding, suggest_label
from agentproof.campaign.investigate import create_investigation, failed_naive_fault_attempt
from agentproof.campaign.report import build_report, format_report
from agentproof.campaign.seed import register_catalog
from agentproof.campaign.timeline import attempt_timeline
from agentproof.config import Settings
from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow, CampaignPlanRow, CampaignRow
from agentproof.db.models.investigation import HypothesisRow, InvestigationParentRow
from agentproof.domain.enums import FindingLabel
from agentproof.worker.run import drain

AUTH = {"X-API-Key": TEST_API_KEY}


def _reliability(tmp_path: Path, monkeypatch, *, repetitions: int = 1):
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    monkeypatch.setenv("AGENTPROOF_DATABASE_URL", url)
    monkeypatch.setenv("AGENTPROOF_SANDBOX", "fake")
    with Session(engine) as session:
        ids = register_catalog(
            session,
            repetitions=repetitions,
            fixtures=("http_ping",),
        )
        campaign_id = ids["campaign"]
    drain(Settings.from_env())
    return engine, campaign_id


def _parent_failure(session: Session, campaign_id) -> AttemptRow:
    attempt_id = failed_naive_fault_attempt(session, campaign_id)
    assert attempt_id is not None
    row = session.get(AttemptRow, attempt_id)
    assert row is not None
    return row


def test_frozen_child_lists_changed_fields(tmp_path: Path, monkeypatch) -> None:
    engine, campaign_id = _reliability(tmp_path, monkeypatch)
    with Session(engine) as session:
        parent = _parent_failure(session, campaign_id)
        parent_events = session.scalars(
            select(EvidenceEventRow.id).where(EvidenceEventRow.attempt_id == parent.id)
        ).all()
        child_id = create_investigation(
            session,
            parent_attempt_id=parent.id,
            hypothesis="agent never retries after pre-dispatch error",
            intervention={"remove_fault": True},
            repetitions=1,
        )
        plan = session.scalars(
            select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == child_id)
        ).one()
        assert plan.snapshot["changed"] == ["condition"]
        assert "task_version" in plan.snapshot["held_constant"]
        assert plan.snapshot["parent_attempt_ids"] == [str(parent.id)]
        assert plan.snapshot["evidence_class"] == "fixture_deterministic"
        assert session.scalars(
            select(HypothesisRow).where(HypothesisRow.campaign_id == child_id)
        ).first()
        assert session.get(InvestigationParentRow, (child_id, parent.id))
        still = session.scalars(
            select(EvidenceEventRow.id).where(EvidenceEventRow.attempt_id == parent.id)
        ).all()
        assert still == parent_events
        child = session.get(CampaignRow, child_id)
        assert child is not None
        assert child.kind == "investigation"
        assert len(plan.snapshot["task_version_ids"]) == 1
        assert len(plan.snapshot["agent_version_ids"]) == 1
        assert len(plan.snapshot["condition_ids"]) == 1
    engine.dispose()


def test_switch_retry_changes_only_agent_policy(tmp_path: Path, monkeypatch) -> None:
    engine, campaign_id = _reliability(tmp_path, monkeypatch)
    with Session(engine) as session:
        parent = _parent_failure(session, campaign_id)
        parent_trial = parent.trial_id
        from agentproof.db.models.execution import TrialRow

        trial = session.get(TrialRow, parent_trial)
        child_id = create_investigation(
            session,
            parent_attempt_id=parent.id,
            hypothesis="retry-aware policy recovers",
            intervention={"agent_kind": "retry"},
            repetitions=1,
        )
        plan = session.scalars(
            select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == child_id)
        ).one()
        assert plan.snapshot["changed"] == ["agent_policy"]
        assert plan.snapshot["condition_ids"] == [str(trial.condition_id)]
        kinds = {meta["kind"] for meta in plan.snapshot["agents"].values()}
        assert kinds == {"retry"}
        assert plan.snapshot["environment_version_id"] == str(trial.environment_version_id)
    engine.dispose()


def test_finding_requires_label(tmp_path: Path, monkeypatch) -> None:
    engine, campaign_id = _reliability(tmp_path, monkeypatch)
    with Session(engine) as session:
        with pytest.raises(ValueError, match="required"):
            record_finding(session, campaign_id=campaign_id, label="", statement="x")
        with pytest.raises(ValueError, match="unique root cause"):
            record_finding(
                session,
                campaign_id=campaign_id,
                label=FindingLabel.OBSERVED,
                statement="the unique root cause is retries",
            )
    engine.dispose()


def test_investigation_follow_up_grouped_outcomes(tmp_path: Path, monkeypatch) -> None:
    engine, campaign_id = _reliability(tmp_path, monkeypatch)
    with Session(engine) as session:
        parent = _parent_failure(session, campaign_id)
        parent_id = parent.id
        child_id = create_investigation(
            session,
            parent_attempt_id=parent_id,
            hypothesis="agent never retries after pre-dispatch error",
            intervention={"vary_agents": True, "vary_conditions": True},
            repetitions=2,
        )
    drain(Settings.from_env())
    with Session(engine) as session:
        report = build_report(session, child_id)
        assert report["kind"] == "investigation"
        assert report["evidence_class"] == "fixture_deterministic"
        assert report["coverage"]["planned_trials"] == 8
        assert report["coverage"]["missing_trials"] == []
        assert report["by_agent_condition"]["naive/pre_dispatch_fault"] == {
            "agent_failure": 2
        }
        assert report["by_agent_condition"]["retry/pre_dispatch_fault"] == {"success": 2}
        text = format_report(report)
        assert "the unique root cause is" not in text.lower()
        assert suggest_label(report) is FindingLabel.EXPERIMENTALLY_SUPPORTED
        naive = next(
            item
            for item in report["attempts"]
            if item["agent"] == "naive" and item["condition"] == "pre_dispatch_fault"
        )
        retry = next(
            item
            for item in report["attempts"]
            if item["agent"] == "retry" and item["condition"] == "pre_dispatch_fault"
        )
        diff = first_divergence(
            session, UUID(naive["attempt_id"]), UUID(retry["attempt_id"])
        )
        assert diff["diverged"] is True
        assert LIMITATION in diff["limitation"]
        assert "stochastic" in diff["limitation"]
        timeline = attempt_timeline(session, parent_id)
        types = [event["type"] for event in timeline["events"]]
        assert "tool.faulted_pre_dispatch" in types
        assert "verify.result" in types
    engine.dispose()


def test_timeline_and_finding_api(tmp_path: Path, monkeypatch) -> None:
    engine, campaign_id = _reliability(tmp_path, monkeypatch)
    with Session(engine) as session:
        parent = _parent_failure(session, campaign_id)
        attempt_id = parent.id
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'ap.db'}",
            api_key=TEST_API_KEY,
            artifact_root=tmp_path / "artifacts",
        ),
        engine=engine,
    )
    client = TestClient(app)
    missing = client.get(f"/v1/attempts/{uuid4()}/timeline", headers=AUTH)
    assert missing.status_code == 404
    timeline = client.get(f"/v1/attempts/{attempt_id}/timeline", headers=AUTH)
    assert timeline.status_code == 200
    body = timeline.json()
    assert body["primary_outcome"] == "agent_failure"
    assert body["evidence_class"] == "fixture_deterministic"
    types = [event["type"] for event in body["events"]]
    assert "tool.faulted_pre_dispatch" in types
    assert "verify.result" in types
    no_label = client.post(
        f"/v1/campaigns/{campaign_id}/findings",
        json={"statement": "nope"},
        headers=AUTH,
    )
    assert no_label.status_code == 422
    created = client.post(
        f"/v1/campaigns/{campaign_id}/findings",
        json={
            "label": "experimentally_supported",
            "statement": "fixture traces support the retry hypothesis",
        },
        headers=AUTH,
    )
    assert created.status_code == 201
    assert created.json()["label"] == "experimentally_supported"
    unauth = client.get(f"/v1/attempts/{attempt_id}/timeline")
    assert unauth.status_code == 401
    engine.dispose()
