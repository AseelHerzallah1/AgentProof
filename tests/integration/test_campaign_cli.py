"""CLI: one command runs the 60-trial fixture campaign and prints the report."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy.orm import Session
from tests.helpers import migrated_engine

from agentproof.campaign.report import build_report
from agentproof.db.session import create_db_engine

ROOT = Path(__file__).resolve().parents[2]


def test_cli_run_fake_sixty_trial_campaign(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    migrated_engine(url).dispose()
    env = os.environ.copy()
    env["AGENTPROOF_DATABASE_URL"] = url
    env["AGENTPROOF_SANDBOX"] = "fake"
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "agentproof.cli",
            "run",
            "--sandbox",
            "fake",
            "--kind",
            "reliability",
        ],
        cwd=ROOT,
        env=env,
        check=False,
        timeout=120,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "evidence_class=fixture_deterministic" in result.stdout
    assert "Not a real-agent" in result.stdout
    assert "not a ranking" in result.stdout.lower()
    engine = create_db_engine(url)
    from sqlalchemy import select

    from agentproof.db.models.execution import CampaignRow

    with Session(engine) as session:
        campaign = session.scalars(select(CampaignRow)).first()
        assert campaign is not None
        report = build_report(session, campaign.id)
        assert report["coverage"]["planned_trials"] == 60
        assert report["coverage"]["finalized_or_terminal"] == 60
    engine.dispose()
