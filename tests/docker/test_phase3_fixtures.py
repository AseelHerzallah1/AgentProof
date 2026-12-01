"""Phase 3 fixture validation on real Docker: 5/5 pos-neg plus a reliability slice."""

from sqlalchemy.orm import Session
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.campaign.report import build_report
from agentproof.campaign.seed import register_catalog
from agentproof.config import Settings
from agentproof.domain.enums import PrimaryOutcome, WorkloadClass
from agentproof.evidence.writer import EvidenceWriter
from agentproof.paths import FIXTURE_NAMES, fixture_dir
from agentproof.sandbox.docker_dev import LocalDockerDevSandbox
from agentproof.verify.http import HttpVerifier
from agentproof.worker.executor import AttemptExecutor
from agentproof.worker.run import drain


def test_five_fixture_pairs_pos_neg(
    tmp_path, docker_client, agent_image, verifier_image
) -> None:
    passed = 0
    failed = 0
    for name in FIXTURE_NAMES:
        fixture = fixture_dir(name)
        pairs = (
            ("known_correct", PrimaryOutcome.SUCCESS),
            ("known_incorrect", PrimaryOutcome.AGENT_FAILURE),
        )
        for tree, expected in pairs:
            engine = migrated_engine(f"sqlite:///{tmp_path / f'{name}-{tree}.db'}")
            ids = seed_minimal_attempt(engine)
            sandbox = LocalDockerDevSandbox(docker_client)
            verifier = HttpVerifier(docker_client, verifier_image, fixture_dir=fixture)
            executor = AttemptExecutor(
                sandbox, EvidenceWriter(), verifier=verifier, fixture_dir=fixture
            )
            with Session(engine) as session:
                outcome = executor.run_fixture(
                    session,
                    campaign_id=ids["campaign"],
                    trial_id=ids["trial"],
                    attempt_id=ids["attempt"],
                    profile_id=ids["profile"],
                    image_digest=agent_image,
                    tree=tree,
                    workload_class=WorkloadClass.TRUSTED_FIXTURE,
                    wait_timeout_s=15,
                    verify_timeout_s=20,
                    fixture_dir=fixture,
                )
            leftovers = docker_client.containers.list(
                all=True, filters={"name": f"ap-{ids['attempt']}"}
            )
            assert leftovers == []
            if expected is PrimaryOutcome.SUCCESS:
                assert outcome is PrimaryOutcome.SUCCESS, name
                passed += 1
            else:
                assert outcome is PrimaryOutcome.AGENT_FAILURE, name
                failed += 1
            engine.dispose()
    assert passed == 5
    assert failed == 5


def test_reliability_slice_two_agents_two_conditions(
    tmp_path, docker_client, agent_image, verifier_image, monkeypatch
) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    monkeypatch.setenv("AGENTPROOF_DATABASE_URL", url)
    monkeypatch.setenv("AGENTPROOF_SANDBOX", "docker")
    monkeypatch.setenv("AGENTPROOF_AGENT_IMAGE", agent_image)
    monkeypatch.setenv("AGENTPROOF_VERIFIER_IMAGE", verifier_image)
    with Session(engine) as session:
        ids = register_catalog(
            session,
            image_digest=agent_image,
            repetitions=1,
            fixtures=("http_ping",),
        )
        campaign_id = ids["campaign"]
    drain(Settings.from_env())
    with Session(engine) as session:
        report = build_report(session, campaign_id)
        assert report["evidence_class"] == "fixture_deterministic"
        assert report["coverage"]["planned_trials"] == 4
        assert report["coverage"]["missing_trials"] == []
        assert report["by_agent_condition"]["naive/normal"] == {"success": 1}
        assert report["by_agent_condition"]["retry/normal"] == {"success": 1}
        assert report["by_agent_condition"]["naive/pre_dispatch_fault"] == {
            "agent_failure": 1
        }
        assert report["by_agent_condition"]["retry/pre_dispatch_fault"] == {"success": 1}
    leftovers = docker_client.containers.list(all=True, filters={"label": "agentproof=1"})
    assert leftovers == []
    engine.dispose()
