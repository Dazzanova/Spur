from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Spur API"
    environment: str = "development"
    log_level: str = "INFO"
    telemetry_enabled: bool = True
    metrics_port: int = 9464
    database_url: str = "postgresql+asyncpg://spur:spur@localhost:5432/spur"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"
    service_name: str = "spur-api"
    fault_injection_enabled: bool = False
    database_pool_size: int = Field(default=5, ge=1, le=20)
    database_max_overflow: int = Field(default=0, ge=0, le=20)
    database_pool_timeout_seconds: float = Field(default=1.0, gt=0, le=30)


@lru_cache
def get_settings() -> Settings:
    return Settings()
