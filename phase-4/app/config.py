from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every setting comes from an environment variable (or a local .env file). Nothing secret has a real default."""

    database_url: str = "sqlite:///./ledgerforge.db"
    data_dir: str = "./data"
    secret_key: str

    # Task 16: environment name, queue and logging
    environment: str = "local"  # local | staging | production
    celery_broker_url: str = ""  # e.g. redis://redis:6379/0 ; empty = no queue configured
    celery_always_eager: bool = False  # True = run jobs inside the API process (tests, laptop without Redis)
    log_level: str = "INFO"
    log_json: bool = True

    # Task 18: report cache
    cache_ttl_seconds: int = 300

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("database_url")
    @classmethod
    def _use_psycopg2_driver(cls, url: str) -> str:
        """Hosts hand out postgres://... or postgresql://...; SQLAlchemy 2 would then look for the newer 'psycopg'
        driver. We ship psycopg2, so name it explicitly. Works with any host's connection string."""
        url = url.strip()
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg2://" + url[len(prefix):]
        return url


settings = Settings()

API_VERSION = "1.0.0-rc1"
API_PREFIX = "/api/v1"
