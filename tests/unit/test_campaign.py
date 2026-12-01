"""Phase 3: frozen plans, 60-trial matrix, fake-agent policies, coverage reports."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.helpers import migrated_engine

from agentproof.campaign.catalog import AGENTS, TASKS, assert_fixture_names, fake_plan
from agentproof.campaign.planner import expand_trials, freeze_plan
from agentproof.campaign.report import DISCLAIMER, build_report, format_report
from agentproof.campaign.seed import register_catalog
from agentproof.config import Settings
from agentproof.db.models.execution import AttemptRow, CampaignPlanRow, TrialRow
from agentproof.db.models.versions import AgentVersionRow, TaskVersionRow
from agentproof.domain.enums import PrimaryOutcome
from agentproof.domain.ids import new_id
from agentproof.paths import fixture_dir
from agentproof.worker.run import drain


def test_catalog_has_five_fixtures() -> None:
    assert_fixture_names()
    assert len(TASKS) == 5
    assert [agent["kind"] for agent in AGENTS] == ["naive", "retry"]


def test_agent_plans_differ_only_in_retry(tmp_path: Path) -> None:
    fixture = fixture_dir("http_echo")
    naive = fake_plan("naive", fixture)
    retry = fake_plan("retry", fixture)
    assert naive[0] == retry[0]
    assert naive[-1] == retry[-1]
    assert len(retry) == len(naive) + 1
    assert retry[1]["tool"] == "write"


def test_freeze_ignores_later_registers(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    with Session(engine) as session:
        ids = register_catalog(session, repetitions=3)
        campaign_id = ids["campaign"]
        snapshot = session.scalars(
            select(CampaignPlanRow.snapshot).where(
                CampaignPlanRow.campaign_id == campaign_id
            )
        ).one()
        frozen_tasks = list(snapshot["task_version_ids"])
        extra = TaskVersionRow(
            id=new_id(),
            objective="extra",
            verifier_version_id=ids["verifier"],
            fixture_name="http_echo",
        )
        session.add(extra)
        session.commit()
        again = freeze_plan(
            session,
            campaign_id=campaign_id,
            task_ids=frozen_tasks + [extra.id],
            agent_ids=ids["agents"],
            condition_ids=ids["conditions"],
            environment_id=ids["env"],
            profile_id=ids["profile"],
            verifier_id=ids["verifier"],
        )
        assert again["task_version_ids"] == frozen_tasks
        assert str(extra.id) not in again["task_version_ids"]
        trial_ids = expand_trials(session, campaign_id)
        assert len(trial_ids) == 60
        again_ids = expand_trials(session, campaign_id)
        assert again_ids == trial_ids
    engine.dispose()


def test_agents_differ_only_in_policy(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    with Session(engine) as session:
        ids = register_catalog(session)
        rows = [session.get(AgentVersionRow, agent_id) for agent_id in ids["agents"]]
        kinds = sorted(row.policy_json["kind"] for row in rows if row is not None)
        assert kinds == ["naive", "retry"]
        adapters = {row.adapter_name for row in rows if row is not None}
        assert adapters == {"fake-naive", "fake-retry"}
    engine.dispose()


def test_sixty_trial_fixture_campaign(tmp_path: Path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    monkeypatch.setenv("AGENTPROOF_DATABASE_URL", url)
    monkeypatch.setenv("AGENTPROOF_SANDBOX", "fake")
    with Session(engine) as session:
        ids = register_catalog(session, repetitions=3)
        campaign_id = ids["campaign"]
        trial_ids = session.scalars(
            select(TrialRow.id).where(TrialRow.campaign_id == campaign_id)
        ).all()
        assert len(trial_ids) == 60
    drain(Settings.from_env())
    with Session(engine) as session:
        report = build_report(session, campaign_id)
        assert report["evidence_class"] == "fixture_deterministic"
        assert "not a real-agent" in report["disclaimer"].lower()
        assert "best_agent" not in report
        assert report["coverage"]["planned_trials"] == 60
        assert report["coverage"]["finalized_or_terminal"] == 60
        assert report["coverage"]["missing_trials"] == []
        assert report["by_condition"]["normal"] == {"success": 30}
        assert report["by_condition"]["pre_dispatch_fault"] == {
            "success": 15,
            "agent_failure": 15,
        }
        assert report["by_agent_condition"]["naive/normal"] == {"success": 15}
        assert report["by_agent_condition"]["retry/normal"] == {"success": 15}
        assert report["by_agent_condition"]["naive/pre_dispatch_fault"] == {
            "agent_failure": 15
        }
        assert report["by_agent_condition"]["retry/pre_dispatch_fault"] == {"success": 15}
        text = format_report(report)
        assert "evidence_class=fixture_deterministic" in text
        assert DISCLAIMER.split("(")[0].strip() in text
        outcomes = {row.primary_outcome for row in session.scalars(select(AttemptRow)).all()}
        assert PrimaryOutcome.SUCCESS.value in outcomes
        assert "not a ranking" in text.lower()
    engine.dispose()
