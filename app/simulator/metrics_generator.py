"""Log and metric generation utilities in JSONL format (Person 1).

All timestamps use ISO 8601 UTC format (YYYY-MM-DDTHH:MM:SSZ).
All error_rate values are validated to be within [0.0, 1.0].
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ALLOWED_LOG_LEVELS: tuple[str, ...] = ("INFO", "WARNING", "ERROR", "CRITICAL")


def utc_now_iso(dt: datetime | None = None) -> str:
    """Return an ISO 8601 UTC timestamp string ending with 'Z'."""
    target = dt or datetime.now(timezone.utc)
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    return target.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class LogEvent:
    """Structured log entry matching both framework and Person 1 observability contracts."""

    event_id: str
    timestamp: str
    pipeline_name: str
    processing_stage: str
    event_type: str
    log_level: str
    description: str
    service: str
    level: str
    message: str
    order_id: str | None = None
    error_details: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class MetricRecord:
    """Structured pipeline stage metric derived from actual execution."""

    timestamp: str
    pipeline: str
    stage: str
    rows_processed: int
    error_rate: float
    duration_seconds: float
    total_orders_received: int = 0
    total_orders_processed: int = 0
    failed_orders: int = 0
    processing_latency_ms: float = 0.0
    average_processing_time: float = 0.0
    database_write_latency_ms: float = 0.0
    successful_requests: int = 0
    failed_requests: int = 0
    pipeline_throughput: float = 0.0
    fault_type: str = "none"

    def __post_init__(self) -> None:
        if not 0.0 <= self.error_rate <= 1.0:
            raise ValueError(f"error_rate must be between 0 and 1, got {self.error_rate}")
        if self.rows_processed < 0:
            raise ValueError(f"rows_processed must be >= 0, got {self.rows_processed}")
        if self.duration_seconds < 0:
            raise ValueError(f"duration_seconds must be >= 0, got {self.duration_seconds}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class TelemetryCollector:
    """Collects logs and metrics during a pipeline run and writes JSONL files."""

    def __init__(self, pipeline_name: str) -> None:
        self.pipeline_name = pipeline_name
        self.logs: list[LogEvent] = []
        self.metrics: list[MetricRecord] = []

    def add_log(
        self,
        service: str,
        level: str,
        message: str,
        timestamp: str | None = None,
        processing_stage: str = "PIPELINE",
        event_type: str = "PIPELINE_EVENT",
        order_id: str | None = None,
        error_details: str | None = None,
    ) -> LogEvent:
        """Record a structured log event."""
        normalized_level = level.upper()
        if normalized_level == "WARN":
            normalized_level = "WARNING"
        if normalized_level not in ALLOWED_LOG_LEVELS:
            normalized_level = "INFO"

        event = LogEvent(
            event_id=f"LOG-{uuid.uuid4().hex[:10].upper()}",
            timestamp=timestamp or utc_now_iso(),
            pipeline_name=self.pipeline_name,
            processing_stage=processing_stage,
            event_type=event_type,
            log_level=normalized_level,
            description=message,
            service=service,
            level=normalized_level,
            message=message,
            order_id=order_id,
            error_details=error_details,
        )
        self.logs.append(event)
        return event

    def add_metric(
        self,
        stage: str,
        rows_processed: int,
        error_rate: float,
        duration_seconds: float,
        timestamp: str | None = None,
        total_orders_received: int | None = None,
        failed_orders: int = 0,
        database_write_latency_ms: float = 0.0,
        fault_type: str = "none",
    ) -> MetricRecord:
        """Record a structured stage metric calculated from real execution."""
        clamped_rate = round(max(0.0, min(1.0, float(error_rate))), 4)
        received = total_orders_received if total_orders_received is not None else rows_processed
        latency_ms = round(float(duration_seconds) * 1000.0, 2)
        avg_time_ms = round(latency_ms / max(1, rows_processed), 4)
        throughput = round(rows_processed / max(0.001, float(duration_seconds)), 2)

        metric = MetricRecord(
            timestamp=timestamp or utc_now_iso(),
            pipeline=self.pipeline_name,
            stage=stage,
            rows_processed=int(rows_processed),
            error_rate=clamped_rate,
            duration_seconds=round(float(duration_seconds), 4),
            total_orders_received=int(received),
            total_orders_processed=int(rows_processed),
            failed_orders=int(failed_orders),
            processing_latency_ms=latency_ms,
            average_processing_time=avg_time_ms,
            database_write_latency_ms=round(float(database_write_latency_ms), 2),
            successful_requests=int(rows_processed),
            failed_requests=int(failed_orders),
            pipeline_throughput=throughput,
            fault_type=fault_type,
        )
        self.metrics.append(metric)
        return metric

    def write_jsonl(
        self,
        logs_path: Path,
        metrics_path: Path,
        append: bool = False,
    ) -> None:
        """Write collected logs and metrics to JSONL files."""
        write_records_jsonl(logs_path, [e.to_dict() for e in self.logs], append=append)
        write_records_jsonl(metrics_path, [m.to_dict() for m in self.metrics], append=append)


def write_records_jsonl(path: Path, records: list[dict[str, Any]], append: bool = False) -> None:
    """Write a list of dictionaries as JSONL (one JSON object per line)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with path.open(mode, encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")


def read_records_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL file into a list of dictionaries."""
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                records.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {line_number} of {path}: {exc}") from exc
    return records
