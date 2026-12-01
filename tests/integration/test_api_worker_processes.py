"""Task 0.9: API and worker processes start; worker claims an attempt."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
from sqlalchemy.orm import Session
from tests.helpers import alembic_config, migrated_engine, seed_minimal_attempt

from agentproof.db.models.execution import AttemptRow
from agentproof.db.session import create_db_engine

ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _env(tmp_path: Path, url: str, port: int | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["AGENTPROOF_API_KEY"] = "process-key"
    env["AGENTPROOF_DATABASE_URL"] = url
    env["AGENTPROOF_ARTIFACT_ROOT"] = str(tmp_path / "artifacts")
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    if port is not None:
        env["AGENTPROOF_API_HOST"] = "127.0.0.1"
        env["AGENTPROOF_API_PORT"] = str(port)
    return env


def test_api_and_worker_processes_start(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    from alembic import command

    command.upgrade(alembic_config(url), "head")
    port = _free_port()
    env = _env(tmp_path, url, port)
    api = subprocess.Popen(
        [sys.executable, "-m", "agentproof.api"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                response = httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5)
                if response.status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            stderr = api.stderr.read().decode() if api.stderr else ""
            raise AssertionError(f"API process did not become healthy\n{stderr}")

        worker = subprocess.run(
            [sys.executable, "-m", "agentproof.worker", "--once"],
            cwd=ROOT,
            env=env,
            check=False,
            timeout=20,
            capture_output=True,
            text=True,
        )
        assert worker.returncode == 0, worker.stderr
    finally:
        api.terminate()
        try:
            api.wait(timeout=10)
        except subprocess.TimeoutExpired:
            api.kill()


def test_worker_process_claims_created_attempt(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    ids = seed_minimal_attempt(engine)
    engine.dispose()
    env = _env(tmp_path, url)
    worker = subprocess.run(
        [sys.executable, "-m", "agentproof.worker", "--once"],
        cwd=ROOT,
        env=env,
        check=False,
        timeout=20,
        capture_output=True,
        text=True,
    )
    assert worker.returncode == 0, worker.stderr
    engine = create_db_engine(url)
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        assert row is not None
        assert row.state == "admitted"
    engine.dispose()
