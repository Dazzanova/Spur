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
