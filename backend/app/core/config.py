"""Environment-based configuration. No credentials are hardcoded."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # BLOGFLOW_ENV_FILE="" disables .env loading (the test suite does this so it can never pick up real keys).
    model_config = SettingsConfigDict(env_file=os.environ.get("BLOGFLOW_ENV_FILE", ".env") or None, env_prefix="BLOGFLOW_", extra="ignore")

    env: str = "development"
    database_url: str = "sqlite+aiosqlite:///./blogflow.db"
    checkpoint_url: str = "./blogflow_checkpoints.db"  # sqlite path or postgres DSN
    redis_url: str | None = None

    secret_key: str = Field(default="", description="JWT signing key (>=32 chars)")
    encryption_key: str = Field(default="", description="Fernet key for stored credentials")
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    cors_origins: list[str] = ["http://localhost:3000"]

    # Provider defaults (credentials come from env or encrypted per-user settings)
    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    llm_fallback_models: list[str] = []
    llm_timeout_s: float = 90.0
    llm_max_retries: int = 3
    search_provider: str = "tavily"
    image_provider: str = "openai"
    openai_api_key: str | None = None
    google_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    tavily_api_key: str | None = None
    brave_api_key: str | None = None

    # Fetching / extraction limits
    fetch_timeout_s: float = 15.0
    fetch_max_bytes: int = 5_000_000
    fetch_max_redirects: int = 4
    fetch_per_host_delay_s: float = 1.0
    user_agent: str = "BlogFlowBot/0.1 (+https://example.invalid/bot; research assistant)"
    allow_private_fetch: bool = False  # tests only

    # Workflow bounds
    max_research_rounds: int = 2
    max_revision_cycles: int = 2
    max_sources_quick: int = 6
    max_sources_standard: int = 12
    max_sources_deep: int = 24
    job_timeout_s: int = 1800
    job_heartbeat_s: int = 15
    job_stale_after_s: int = 120

    media_dir: Path = Path("./media")
    langsmith_tracing: bool = False
    embedded_worker: bool = False  # run the worker inside the API process (dev convenience)
    public_base_url: str = ""

    @model_validator(mode="after")
    def _check_secrets(self) -> Settings:
        if self.env == "production" and (len(self.secret_key) < 32 or not self.encryption_key):
            raise ValueError("Production requires BLOGFLOW_SECRET_KEY (>=32 chars) and BLOGFLOW_ENCRYPTION_KEY")
        return self


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.secret_key:  # dev convenience: ephemeral key (tokens invalid after restart)
        import secrets

        s.secret_key = secrets.token_urlsafe(48)
    if not s.encryption_key:
        from cryptography.fernet import Fernet

        s.encryption_key = Fernet.generate_key().decode()
    return s
