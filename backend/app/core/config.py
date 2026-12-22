"""Application configuration and filesystem path definitions."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent

EXPECTED_RAW_FILES: Dict[str, str] = {
    "orders": "orders.csv",
    "ad_clicks": "ad_clicks.csv",
    "ad_impressions": "ad_impressions.csv",
    "campaigns": "campaigns.csv",
    "restaurants": "restaurants.csv",
    "sessions": "sessions.csv",
    "calendar": "calendar.csv",
}


class Settings(BaseSettings):
    """Typed environment configuration for AdTruth AI backend."""

    model_config = SettingsConfigDict(
        env_prefix="ADTRUTH_",
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AdTruth AI"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    auto_init_db: bool = False
    cors_origins: List[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    raw_data_dir: Path = BACKEND_DIR / "data" / "raw"
    processed_data_dir: Path = BACKEND_DIR / "data" / "processed"
    profiles_dir: Path = BACKEND_DIR / "data" / "profiles"
    duckdb_path: Path = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
    docs_dir: Path = PROJECT_ROOT / "docs"

    # Configurable LLM provider settings (never hardcode API keys)
    llm_provider: str = "openai_compatible"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_timeout_seconds: float = 30.0

    # Analyst authentication, session, rate limiting & security headers
    analyst_auth_required: bool = True
    public_demo_mode: bool = True
    analyst_access_code: str = ""
    judge_demo_access_code: str = ""
    session_secret: str = ""
    session_ttl_seconds: int = 3600
    session_cookie_samesite: str = "lax"
    session_cookie_secure: Optional[bool] = None

    rate_limit_enabled: bool = True
    analyst_rate_limit_requests: int = 12
    analyst_rate_limit_window_seconds: int = 60
    analyst_max_body_bytes: int = 65536
    trusted_proxy_ips: List[str] = Field(default_factory=list)
    enable_hsts: bool = False

    # Restaurant Portal authentication & session settings
    restaurant_portal_access_code: str = ""
    restaurant_session_secret: str = ""
    restaurant_session_ttl_seconds: int = 3600

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, v: List[str]) -> List[str]:
        cleaned = [origin.strip().rstrip("/") for origin in v if origin and origin.strip()]
        if "*" in cleaned:
            raise ValueError("Wildcard '*' CORS origin is forbidden when credentials are enabled.")
        return cleaned

    @field_validator("session_cookie_samesite")
    @classmethod
    def validate_samesite(cls, v: str) -> str:
        low = v.strip().lower()
        if low not in {"lax", "strict", "none"}:
            raise ValueError("session_cookie_samesite must be 'lax', 'strict', or 'none'.")
        return low

    @model_validator(mode="after")
    def validate_cookie_security(self) -> "Settings":
        if self.session_cookie_samesite == "none" and not self.resolved_cookie_secure:
            raise ValueError(
                "session_cookie_samesite='none' requires Secure cookies (resolved_cookie_secure=True)."
            )
        return self

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() == "production"

    @property
    def resolved_cookie_secure(self) -> bool:
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        return self.is_production

    def resolve_path(self, path: Path) -> Path:
        """Resolve relative configured paths against backend directory."""
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    @property
    def resolved_raw_data_dir(self) -> Path:
        return self.resolve_path(self.raw_data_dir)

    @property
    def resolved_processed_data_dir(self) -> Path:
        return self.resolve_path(self.processed_data_dir)

    @property
    def resolved_profiles_dir(self) -> Path:
        return self.resolve_path(self.profiles_dir)

    @property
    def resolved_duckdb_path(self) -> Path:
        return self.resolve_path(self.duckdb_path)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
