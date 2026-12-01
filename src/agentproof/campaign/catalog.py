"""Five HTTP fixtures and two fake-agent policies for engine-validation."""

from __future__ import annotations

from pathlib import Path

from agentproof.paths import FIXTURE_NAMES, fixture_dir

TASKS: tuple[dict[str, str], ...] = (
    {"fixture_name": "http_echo", "objective": "Repair the echo HTTP API."},
    {"fixture_name": "http_add", "objective": "Repair the adder HTTP API."},
    {"fixture_name": "http_upper", "objective": "Repair the uppercase HTTP API."},
    {"fixture_name": "http_count", "objective": "Repair the counter HTTP API."},
    {"fixture_name": "http_ping", "objective": "Repair the ping HTTP API."},
)

AGENTS: tuple[dict[str, str], ...] = (
    {"kind": "naive", "adapter_name": "fake-naive"},
    {"kind": "retry", "adapter_name": "fake-retry"},
)

CONDITIONS: tuple[dict, ...] = (
    {"name": "normal", "spec": {"fault": None}},
    {
        "name": "pre_dispatch_fault",
        "spec": {"fault": {"target": "write", "schedule": "first"}},
    },
)

DEFAULT_BUDGETS = {"max_tools": 8, "max_wall_s": 60, "max_fake_tokens": 1000}
EVIDENCE_CLASS = "fixture_deterministic"
REPETITIONS = 3


def fake_plan(kind: str, task_fixture: Path) -> list[dict]:
    content = (task_fixture / "known_correct" / "app.py").read_bytes().decode("utf-8")
    write = {"tool": "write", "args": {"path": "/workspace/app.py", "content": content}}
    submit = {"tool": "submit", "args": {}}
    if kind == "retry":
        return [write, dict(write), submit]
    return [write, submit]


def assert_fixture_names() -> None:
    if tuple(item["fixture_name"] for item in TASKS) != FIXTURE_NAMES:
        raise RuntimeError("catalog tasks must match FIXTURE_NAMES")
    for name in FIXTURE_NAMES:
        path = fixture_dir(name)
        for tree in ("starter", "known_correct", "known_incorrect"):
            if not (path / tree / "app.py").is_file():
                raise FileNotFoundError(path / tree / "app.py")
        if not (path / "hidden_checks.json").is_file():
            raise FileNotFoundError(path / "hidden_checks.json")
