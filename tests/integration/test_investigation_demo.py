"""Phase 5 exit-gate demo: fixture investigation from a fault-injected failure."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_cli_investigate_demo(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    from tests.helpers import migrated_engine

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
            "investigate-demo",
            "--sandbox",
            "fake",
            "--repetitions",
            "2",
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
    assert "hypothesis=agent never retries after pre-dispatch error" in result.stdout
    assert "tool.faulted_pre_dispatch" in result.stdout
    assert "experimentally_supported" in result.stdout
    assert "the unique root cause is" not in result.stdout.lower()
    assert "not live-model" in result.stdout.lower() or "not live-model evidence" in result.stdout
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["finding_label"] == "experimentally_supported"
    assert payload["evidence_class"] == "fixture_deterministic"
