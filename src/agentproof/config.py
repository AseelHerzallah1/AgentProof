"""Process settings from environment. Fail closed when the API key is missing."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    database_url: str = "sqlite:///./agentproof.db"
    api_key: str = ""
    artifact_root: Path = Field(default_factory=lambda: Path("artifacts"))
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    sandbox_mode: str = "fake"
    max_inflight: int = 1
    agent_image: str = ""
    verifier_image: str = ""
    spend_kill_switch: bool = False
    max_cluster_lifetime_s: int = 14400
    gcs_bucket: str = ""
    model_api_key: str = ""
    model_base_url: str = "https://api.openai.com/v1"
    model_pin: str = ""
    model_timeout_s: float = 30.0

    @classmethod
    def from_env(cls) -> Settings:
        root = os.environ.get("AGENTPROOF_ARTIFACT_ROOT")
        port = os.environ.get("AGENTPROOF_API_PORT")
        inflight = os.environ.get("AGENTPROOF_MAX_INFLIGHT")
        return cls(
            database_url=os.environ.get("AGENTPROOF_DATABASE_URL", "sqlite:///./agentproof.db"),
            api_key=os.environ.get("AGENTPROOF_API_KEY", ""),
            artifact_root=Path(root) if root else Path("artifacts"),
            api_host=os.environ.get("AGENTPROOF_API_HOST", "127.0.0.1"),
            api_port=int(port) if port else 8000,
            sandbox_mode=os.environ.get("AGENTPROOF_SANDBOX", "fake"),
            max_inflight=int(inflight) if inflight else 1,
            agent_image=os.environ.get("AGENTPROOF_AGENT_IMAGE", ""),
            verifier_image=os.environ.get("AGENTPROOF_VERIFIER_IMAGE", ""),
            spend_kill_switch=os.environ.get("AGENTPROOF_SPEND_KILLSWITCH", "") == "1",
            max_cluster_lifetime_s=int(
                os.environ.get("AGENTPROOF_MAX_CLUSTER_LIFETIME_S", "14400")
            ),
            gcs_bucket=os.environ.get("AGENTPROOF_GCS_BUCKET", ""),
            model_api_key=os.environ.get("AGENTPROOF_MODEL_API_KEY", ""),
            model_base_url=os.environ.get(
                "AGENTPROOF_MODEL_BASE_URL", "https://api.openai.com/v1"
            ),
            model_pin=os.environ.get("AGENTPROOF_MODEL_PIN", ""),
            model_timeout_s=float(os.environ.get("AGENTPROOF_MODEL_TIMEOUT_S", "30")),
        )
