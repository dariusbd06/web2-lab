from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Application
    APP_ENV: str = "development"
    APP_DEBUG: bool = True
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    APP_URL: str = ""  # public base URL: webhooks and the /docs guide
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
    GITHUB_WEBHOOK_SECRET: str = ""
    WEBHOOK_SECRET_GLOBAL: str = "web2lab_webhook_default_secret"

    # Ephemeral Docker Runner (D-002)
    DOCKER_RUNNER_IMAGE: str = "web2-lab-runner:latest"
    CONTAINER_CPU_LIMIT: float = 1.0
    CONTAINER_MEM_LIMIT: str = "512m"
    ANALYSIS_TIMEOUT_SECONDS: int = 120

    @property
    def public_url(self) -> str:
        """Base URL GitHub can call: APP_URL, else the address the server listens on."""
        return (self.APP_URL or f"http://{self.APP_HOST}:{self.APP_PORT}").rstrip("/")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
