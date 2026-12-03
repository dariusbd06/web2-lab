from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Application
    APP_ENV: str = "development"
    APP_DEBUG: bool = True
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    APP_URL: str = ""  # public base URL: webhooks, OAuth callback and the /docs guide
    RENDER_EXTERNAL_URL: str = ""  # set by Render; used when APP_URL is empty
    SECRET_KEY: str = "dev-secret-key-for-local-testing-only-at-least-32-chars"

    # Database (PostgreSQL)
    DATABASE_URL: str = "postgresql://web2lab:web2lab_secret@localhost:5432/web2lab"
    POSTGRES_USER: str = "web2lab"
    POSTGRES_PASSWORD: str = "web2lab_secret"
    POSTGRES_DB: str = "web2lab"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432

    # Redis
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_URL: str = "redis://localhost:6379/0"

    # GitHub OAuth & Webhooks
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    ADMIN_GITHUB_LOGINS: str = ""  # comma-separated GitHub usernames made admin at login
    GITHUB_REDIRECT_URI: str = ""  # OAuth callback; default <public url>/auth/github/callback
    GITHUB_WEBHOOK_SECRET: str = ""
    WEBHOOK_SECRET_GLOBAL: str = "web2lab_webhook_default_secret"

    # Ephemeral Docker Runner (D-002)
    DOCKER_RUNNER_IMAGE: str = "web2-lab-runner:latest"
    CONTAINER_CPU_LIMIT: float = 1.0
    CONTAINER_MEM_LIMIT: str = "512m"
    ANALYSIS_TIMEOUT_SECONDS: int = 120

    @field_validator("DATABASE_URL")
    @classmethod
    def use_installed_driver(cls, url: str) -> str:
        """Hosts hand out postgres:// or postgresql://; the app uses sync psycopg2."""
        scheme, separator, rest = url.partition("://")
        if scheme in ("postgres", "postgresql", "postgresql+asyncpg"):
            scheme = "postgresql+psycopg2"
        return f"{scheme}{separator}{rest}"

    @property
    def admin_logins(self) -> set[str]:
        return {n.strip().lower() for n in self.ADMIN_GITHUB_LOGINS.split(",") if n.strip()}

    @property
    def external_url(self) -> str:
        """The configured public address, or "" when none is configured."""
        return (self.APP_URL or self.RENDER_EXTERNAL_URL).rstrip("/")

    @property
    def public_url(self) -> str:
        """Base URL GitHub can call: the public address, else where the server listens."""
        return self.external_url or f"http://{self.APP_HOST}:{self.APP_PORT}"

    @property
    def oauth_callback_url(self) -> str:
        return self.GITHUB_REDIRECT_URI or f"{self.public_url}/auth/github/callback"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
