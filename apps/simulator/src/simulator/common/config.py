from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_role: str = "gateway"
    environment: str = "development"
    service_name: str = "simulator-gateway"
    checkout_url: str = "http://localhost:8081"
    payment_url: str = "http://localhost:8082"
    inventory_url: str = "http://localhost:8083"
    request_timeout_seconds: float = 3.0
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"
    log_level: str = "INFO"
    telemetry_enabled: bool = True
    metrics_port: int = 9464
    fault_injection_enabled: bool = False
    backend_url: str | None = None
    service_version: str = "1.0.0"
    regression_version: str = "1.1.0"
    database_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SIMULATOR_DATABASE_URL", "DATABASE_URL"),
    )
    database_pool_size: int = Field(default=2, ge=1, le=10)
    database_max_overflow: int = Field(default=0, ge=0, le=10)
    database_pool_timeout_seconds: float = Field(default=1.0, gt=0, le=10)
