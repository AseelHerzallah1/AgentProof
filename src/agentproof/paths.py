"""Repository paths for fixtures and images (not packaged data)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_HTTP_ECHO = REPO_ROOT / "fixtures" / "http_echo"
IMAGE_AGENT_DIR = REPO_ROOT / "images" / "agent"
IMAGE_VERIFIER_DIR = REPO_ROOT / "images" / "verifier"
