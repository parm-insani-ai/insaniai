"""Typed application settings loaded once at import time."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Runtime
    env: str = "development"
    log_level: str = "info"
    is_prod: bool = False  # derived in post init

    # API
    api_port: int = 8000
    api_public_url: str = "http://localhost:8000"
    web_public_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000"

    # Database
    database_url: str = (
        "postgresql+asyncpg://insani:insani@localhost:5432/insani"
    )

    # Auth
    jwt_secret: str = "dev-only-secret-change-in-production-0000"
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_days: int = 30

    # Secrets encryption (must not equal jwt_secret in production)
    encryption_key: str = "dev-fernet-key-change-in-production"

    # Object storage
    s3_endpoint_url: str = ""
    s3_bucket: str = "insani-documents-dev"
    s3_region: str = "us-east-1"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    # AI
    anthropic_api_key: str = ""
    # Model used for company research. Cheaper options: claude-sonnet-5-5, claude-haiku-5-5.
    anthropic_model_research: str = "claude-opus-5-5"
    research_effort: str = "medium"  # low | medium | high
    research_max_searches: int = 5  # web searches allowed per company
    research_refusal_fallback: bool = True
    research_max_seconds_per_run: int = 900
    research_concurrency: int = 3
    # Draft outreach with the model when a key is configured; otherwise a fixed template is used.
    outreach_draft_with_model: bool = True

    # Discovery adapters
    # Which adapter each discovery agent reads when a run does not name one.
    development_source: str = "hrm_all"  # mock | hrm_all | hrm_permits | hrm_planning | hrm_subdivisions | hrm_land_use
    business_source: str = "ns_tenders"  # mock | ns_tenders
    # Hours between automatic discovery runs queued by the worker. 0 = off.
    discovery_interval_hours: int = 0
    hrm_open_data_url: str = ""
    tavily_api_key: str = ""
    serper_api_key: str = ""

    # Geocoding
    geocode_provider: str = "mock"
    mapbox_token: str = ""

    # Email
    email_provider: str = "mock"
    postmark_api_key: str = ""
    resend_api_key: str = ""
    email_from: str = "mardana@example.com"

    # Agent budgets
    max_agent_dollars_per_run: float = 2.0
    max_agent_seconds_per_run: int = 120

    # Uploaded files (request documents, bid documents). A folder on this machine.
    upload_dir: str = "uploads"
    max_upload_mb: int = 15

    # Outbound email by SMTP (EMAIL_PROVIDER=smtp). Used only when EXTERNAL_ACTIONS_ENABLED is true.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True

    # Sign-in lockout
    login_max_failures: int = 5
    login_lock_minutes: int = 15

    # Company research: the most one run may spend when the operator asks for a larger batch.
    research_max_dollars_per_run: float = 25.0

    # Safety switches
    external_actions_enabled: bool = False  # outbound email etc. stay off until explicitly enabled
    rate_limit_enabled: bool = True

    # Approvals
    approval_expiry_hours: int = 168

    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.is_prod = s.env == "production"
    # Fail hard in production if defaults slipped through.
    if s.is_prod:
        if s.jwt_secret.startswith("dev-") or len(s.jwt_secret) < 32:
            raise RuntimeError("JWT_SECRET must be set to a random value of at least 32 characters in production")
        if s.encryption_key in {"dev-fernet-key-change-in-production", ""}:
            raise RuntimeError("ENCRYPTION_KEY must be set in production")
        if "*" in s.cors_list():
            raise RuntimeError("CORS_ORIGINS must not be '*' in production")
    return s


settings = get_settings()
