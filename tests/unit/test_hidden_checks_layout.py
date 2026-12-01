"""Task 1.1: hidden checks live outside the agent image build context."""

from pathlib import Path

from agentproof.paths import IMAGE_AGENT_DIR, REPO_ROOT


def test_hidden_checks_exist_on_host() -> None:
    path = REPO_ROOT / "fixtures" / "http_echo" / "hidden_checks.json"
    assert path.is_file()


def test_agent_dockerfile_does_not_copy_hidden_checks() -> None:
    text = (IMAGE_AGENT_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "hidden" not in text.lower()
    assert "fixtures" not in text.lower()


def test_agent_image_context_has_no_hidden_checks() -> None:
    names = {p.name for p in Path(IMAGE_AGENT_DIR).rglob("*") if p.is_file()}
    assert "hidden_checks.json" not in names
    assert "run_checks.py" not in names
