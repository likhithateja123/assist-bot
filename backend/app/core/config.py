from functools import lru_cache
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "OmniAgent"
    app_env: str = "development"
    api_host: str = "http://localhost:8000"
    debug: bool = True

    # Security
    encryption_key: str = ""
    admin_api_key: str = "omni_admin_dev_key_change_me"
    jwt_secret: str = ""

    # Database
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/omniagent"
    supabase_url: str = ""
    supabase_service_role_key: str = ""

    # Default Fallback Provider Keys (optional)
    default_gemini_api_key: str = ""
    default_openrouter_api_key: str = ""
    default_openai_api_key: str = ""
    default_anthropic_api_key: str = ""
    default_embedding_provider: str = "gemini"
    default_embedding_model: str = "text-embedding-004"
    default_chat_provider: str = "gemini"
    default_chat_model: str = "gemini-2.5-flash"

    # Vector dimension (matches pgvector column vector(768))
    embedding_dimensions: int = 768

    # Crawler & Ingestion
    enable_playwright_fallback: bool = True
    crawl_user_agent: str = "OmniAgentBot/1.0 (+https://omniagent.local)"
    crawl_timeout_seconds: float = 20.0
    max_upload_mb: int = 20

    # Scheduler
    enable_scheduler: bool = True
    scheduler_poll_minutes: int = 15

    # CORS
    dashboard_origins: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173"

    @property
    def dashboard_origin_list(self) -> List[str]:
        return [o.strip() for o in self.dashboard_origins.split(",") if o.strip()]

    @property
    def async_database_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+asyncpg://", 1)
        if url.startswith("postgresql://") and "+asyncpg" not in url:
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
