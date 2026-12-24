"""Central configuration and project-root-safe paths for the Incident Intelligence Framework."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    # python-dotenv is optional; environment variables still work without it.
    pass

# Project root directory (incident-intelligence-agent/)
BASE_DIR: Final[Path] = Path(__file__).resolve().parent

# Data directories
DATA_DIR: Final[Path] = BASE_DIR / "data"
RAW_DATA_DIR: Final[Path] = DATA_DIR / "raw"
LOGS_DIR: Final[Path] = DATA_DIR / "logs"
METRICS_DIR: Final[Path] = DATA_DIR / "metrics"
CHANGES_DIR: Final[Path] = DATA_DIR / "changes"
DEPENDENCIES_DIR: Final[Path] = DATA_DIR / "dependencies"
PAST_INCIDENTS_DIR: Final[Path] = DATA_DIR / "past_incidents"

# Output directories
OUTPUTS_DIR: Final[Path] = BASE_DIR / "outputs"
INCIDENTS_OUTPUT_DIR: Final[Path] = OUTPUTS_DIR / "incidents"
TRACES_OUTPUT_DIR: Final[Path] = OUTPUTS_DIR / "traces"

# Default file paths
DEFAULT_DB_PATH: Final[Path] = RAW_DATA_DIR / "orders.db"
DEFAULT_LOGS_PATH: Final[Path] = LOGS_DIR / "pipeline_logs.jsonl"
DEFAULT_METRICS_PATH: Final[Path] = METRICS_DIR / "pipeline_metrics.jsonl"
DEFAULT_BASELINE_PATH: Final[Path] = METRICS_DIR / "baseline.json"
DEFAULT_SIGNAL_PATH: Final[Path] = INCIDENTS_OUTPUT_DIR / "signal.json"
DEFAULT_EVIDENCE_PATH: Final[Path] = INCIDENTS_OUTPUT_DIR / "evidence.json"
DEFAULT_DIAGNOSIS_PATH: Final[Path] = INCIDENTS_OUTPUT_DIR / "diagnosis.json"

# Runtime configuration
PIPELINE_NAME: Final[str] = os.getenv("PIPELINE_NAME", "revenue_pipeline")
DEFAULT_ORDER_COUNT: Final[int] = int(os.getenv("SIMULATION_ORDER_COUNT", "100"))
ANOMALY_Z_THRESHOLD: Final[float] = float(os.getenv("ANOMALY_Z_THRESHOLD", "2.5"))
DEFAULT_STREAM_RATE: Final[float] = float(os.getenv("STREAM_EVENTS_PER_SECOND", "1.0"))

# OpenTelemetry / Grafana Cloud configuration
OTEL_SERVICE_NAME: Final[str] = os.getenv("OTEL_SERVICE_NAME", "incident-intelligence-pipeline")
OTEL_EXPORTER_OTLP_ENDPOINT: Final[str] = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
GRAFANA_OTLP_INSTANCE_ID: Final[str] = os.getenv("GRAFANA_OTLP_INSTANCE_ID", "")
GRAFANA_OTLP_API_TOKEN: Final[str] = os.getenv("GRAFANA_OTLP_API_TOKEN", "")
OTEL_METRIC_EXPORT_INTERVAL_MS: Final[int] = int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL_MS", "5000"))

# Optional LLM settings (Person 2)
LLM_PROVIDER: Final[str] = os.getenv("LLM_PROVIDER", "none")
LLM_API_KEY: Final[str] = os.getenv("LLM_API_KEY", "")
LLM_MODEL: Final[str] = os.getenv("LLM_MODEL", "gpt-4o-mini")

# Allowed enum values (Section 10 of specification)
ALLOWED_SEVERITIES: Final[tuple[str, ...]] = ("LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN")
ALLOWED_HYPOTHESIS_STATUSES: Final[tuple[str, ...]] = (
    "SUPPORTED",
    "WEAKENED",
    "REJECTED",
    "INCONCLUSIVE",
)
ALLOWED_FAILURE_DOMAINS: Final[tuple[str, ...]] = (
    "DATA_PIPELINE",
    "SCHEMA",
    "SQL",
    "CLOUD_SERVICE",
    "AUTH",
    "NETWORK",
    "INFRASTRUCTURE",
    "API",
    "DATA_QUALITY",
    "APPLICATION",
    "UNKNOWN",
)
ALLOWED_INCIDENT_STATUSES: Final[tuple[str, ...]] = (
    "OPEN",
    "INVESTIGATING",
    "DIAGNOSED",
    "INSUFFICIENT_EVIDENCE",
)
ALLOWED_ROOT_CAUSE_STATUSES: Final[tuple[str, ...]] = ("CONFIRMED", "PROVISIONAL", "UNKNOWN")


def ensure_directories() -> None:
    """Ensure all required data and output directories exist."""
    for directory in (
        RAW_DATA_DIR,
        LOGS_DIR,
        METRICS_DIR,
        CHANGES_DIR,
        DEPENDENCIES_DIR,
        PAST_INCIDENTS_DIR,
        INCIDENTS_OUTPUT_DIR,
        TRACES_OUTPUT_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)
