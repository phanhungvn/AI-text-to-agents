"""Runtime configuration, loaded from environment variables only."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", case_sensitive=False)

    env: str = "production"
    secret_key: str = Field(min_length=32)
    database_url: str
    redis_url: str = "redis://redis:6379/0"

    sandbox_manager_url: str = "http://sandbox-manager:9000"
    sandbox_manager_token: str = Field(min_length=16)
    sandbox_runtime: str = "runsc"
    sandbox_image: str = "agentstudio-sandbox:latest"
    require_strong_runtime: bool = True
    sandbox_workspace_root: str = "/var/lib/agentstudio/workspaces"

    ai_base_url: str = "https://api.openai.com/v1"
    ai_api_key: str = ""
    ai_model: str = "gpt-4o-mini"
    ai_timeout: float = 120.0
    # A tool call carries its own payload (a 3-paragraph Vietnamese document, say).
    # Vietnamese runs ~2-3 tokens per word, so 2048 cuts the JSON mid-string and the
    # call fails to parse.
    ai_max_tokens: int = 8000
    ai_temperature: float = 0.2
    ai_json_mode: bool = False

    session_ttl_hours: int = 24
    max_agent_steps: int = 15
    memory_mb: int = 1024
    cpu_limit: float = 1.0
    pids_limit: int = 64
    workspace_mb: int = 512
    command_timeout_s: int = 60
    max_concurrent_sandboxes: int = 4
    global_sandbox_cap: int = 6
    max_upload_mb: int = 25
    # Account-level ceilings, layered per plan and per user below these defaults.
    max_sessions: int = 10
    messages_per_hour: int = 60
    monthly_tokens: int = 2_000_000

    admin_email: str = "admin@example.com"
    admin_password: str = ""

    cors_allowed_origins: str = ""
    login_rate_limit: int = 10

    @field_validator("session_ttl_hours", "max_agent_steps", "memory_mb", "pids_limit",
                     "workspace_mb", "command_timeout_s", "max_concurrent_sandboxes",
                     "global_sandbox_cap", "max_upload_mb", mode="after")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("must be positive")
        return v

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


settings = get_settings()
