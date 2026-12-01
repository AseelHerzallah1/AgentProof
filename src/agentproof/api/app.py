"""FastAPI application factory."""

from __future__ import annotations

from fastapi import Depends, FastAPI
from sqlalchemy.engine import Engine

from agentproof.api.auth import require_api_key
from agentproof.api.investigation import router as investigation_router
from agentproof.api.versions import router as versions_router
from agentproof.config import Settings
from agentproof.db.session import create_db_engine, make_session_factory


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = engine or create_db_engine(settings.database_url)
    app = FastAPI(title="AgentProof", version="0.0.0")
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/status", dependencies=[Depends(require_api_key)])
    def status() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(versions_router)
    app.include_router(investigation_router)
    return app
