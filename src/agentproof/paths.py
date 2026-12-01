"""Repository paths for fixtures and images (not packaged data)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_ROOT = REPO_ROOT / "fixtures"
FIXTURE_HTTP_ECHO = FIXTURES_ROOT / "http_echo"
FIXTURE_NAMES = ("http_echo", "http_add", "http_upper", "http_count", "http_ping")
IMAGE_AGENT_DIR = REPO_ROOT / "images" / "agent"
IMAGE_VERIFIER_DIR = REPO_ROOT / "images" / "verifier"


def fixture_dir(name: str) -> Path:
    return FIXTURES_ROOT / name
