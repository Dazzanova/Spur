from functools import lru_cache

from pydantic import Field, SecretStr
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
    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"
    tempo_url: str = "http://localhost:3200"
    ai_investigation_enabled: bool = False
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    ai_investigation_timeout_seconds: float = Field(default=30.0, gt=0, le=60)
    telemetry_query_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    correlation_max_range_hours: int = Field(default=24, ge=1, le=168)
    correlation_baseline_minutes: int = Field(default=15, ge=1, le=1440)
    correlation_step_seconds: int = Field(default=15, ge=5, le=300)
    correlation_histogram_rate_seconds: int = Field(default=120, ge=30, le=600)
    correlation_temporal_window_seconds: int = Field(default=120, ge=1, le=3600)
    correlation_deployment_window_minutes: int = Field(default=30, ge=1, le=1440)
    correlation_max_logs: int = Field(default=250, ge=1, le=1000)
    correlation_max_traces: int = Field(default=40, ge=1, le=200)
    correlation_max_spans: int = Field(default=1000, ge=1, le=5000)
    correlation_max_deployments: int = Field(default=500, ge=1, le=5_000)
    correlation_min_baseline_points: int = Field(default=3, ge=2, le=100)
    correlation_min_current_points: int = Field(default=2, ge=1, le=100)
    correlation_max_relationships: int = Field(default=1_500, ge=1, le=10_000)
    correlation_min_relationship_score: float = Field(default=0.35, ge=0, le=1)
    correlation_max_relationships_per_source: int = Field(default=20, ge=1, le=500)
    correlation_max_relationships_per_type: int = Field(default=500, ge=1, le=5_000)
    correlation_max_candidates: int = Field(default=20_000, ge=100, le=100_000)
    correlation_temporal_candidates_per_anomaly: int = Field(default=20, ge=1, le=200)
    correlation_z_score_threshold: float = Field(default=2.0, gt=0, le=10)
    correlation_relative_change_threshold: float = Field(default=0.5, gt=0, le=10)
    correlation_error_rate_delta: float = Field(default=0.05, gt=0, le=1)
    correlation_pool_utilization_threshold: float = Field(default=0.8, gt=0, le=1)
    correlation_request_rate_change_ratio: float = Field(default=1.5, gt=1, le=10)
    correlation_min_request_rate: float = Field(default=0.02, ge=0, le=10)
    correlation_min_latency_delta_seconds: float = Field(default=0.02, ge=0, le=10)
    correlation_baseline_error_rate_floor: float = Field(default=0.01, ge=0, le=1)
    correlation_critical_z_score_threshold: float = Field(default=5.0, gt=0, le=20)
    correlation_weight_temporal: float = Field(default=0.18, ge=0, le=1)
    correlation_weight_trace: float = Field(default=0.32, ge=0, le=1)
    correlation_weight_dependency: float = Field(default=0.18, ge=0, le=1)
    correlation_weight_anomaly: float = Field(default=0.14, ge=0, le=1)
    correlation_weight_deployment: float = Field(default=0.08, ge=0, le=1)
    correlation_weight_evidence_quality: float = Field(default=0.05, ge=0, le=1)
    correlation_weight_source_reliability: float = Field(default=0.05, ge=0, le=1)
    correlation_weight_relationship_context: float = Field(default=0.12, ge=0, le=1)

    def correlation_weights(self) -> dict[str, float]:
        return {
            "temporal": self.correlation_weight_temporal,
            "trace": self.correlation_weight_trace,
            "dependency": self.correlation_weight_dependency,
            "anomaly": self.correlation_weight_anomaly,
            "deployment": self.correlation_weight_deployment,
            "evidence_quality": self.correlation_weight_evidence_quality,
            "source_reliability": self.correlation_weight_source_reliability,
            "relationship_context": self.correlation_weight_relationship_context,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
