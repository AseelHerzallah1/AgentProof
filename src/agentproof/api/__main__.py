"""Run the API process: ``python -m agentproof.api``."""

from __future__ import annotations

import uvicorn

from agentproof.api.app import create_app
from agentproof.config import Settings


def main() -> None:
    settings = Settings.from_env()
    if not settings.api_key:
        raise SystemExit("AGENTPROOF_API_KEY is required")
    uvicorn.run(
        create_app(settings),
        host=settings.api_host,
        port=settings.api_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
