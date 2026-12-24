"""OpenTelemetry SDK metrics and OTLP HTTP exporter for real-time pipeline observability.

All metrics are derived from actual pipeline execution.
Low-cardinality labels only (pipeline, source, stage, fault_type, category).
Never includes unique event_id, order_id, or user identifiers in metric attributes.
"""

from __future__ import annotations

import base64
import logging
import os
import threading
from typing import Any, Sequence

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    InMemoryMetricReader,
    MetricReader,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource

import config

logger = logging.getLogger(__name__)


def _parse_otlp_headers_env(raw_headers: str) -> dict[str, str]:
    """Parse comma-separated OTEL_EXPORTER_OTLP_HEADERS (e.g. 'Authorization=Basic ...')."""
    headers: dict[str, str] = {}
    for pair in raw_headers.split(","):
        item = pair.strip()
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key and value:
            headers[key] = value
    return headers


def _build_otlp_headers(
    instance_id: str | None = None,
    api_token: str | None = None,
) -> dict[str, str]:
    """Build OTLP HTTP Auth headers from OTEL_EXPORTER_OTLP_HEADERS or Grafana Cloud ID/token."""
    raw_env_headers = os.getenv("OTEL_EXPORTER_OTLP_HEADERS", "").strip()
    if raw_env_headers:
        parsed = _parse_otlp_headers_env(raw_env_headers)
        if parsed:
            return parsed

    resolved_id = (instance_id if instance_id is not None else os.getenv("GRAFANA_OTLP_INSTANCE_ID", "")).strip()
    resolved_token = (api_token if api_token is not None else os.getenv("GRAFANA_OTLP_API_TOKEN", "")).strip()
    if resolved_id and resolved_token:
        encoded = base64.b64encode(f"{resolved_id}:{resolved_token}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {encoded}"}
    return {}


def _resolve_metrics_endpoint(base_endpoint: str) -> str:
    """Normalize an OTLP base endpoint to a /v1/metrics URL."""
    cleaned = base_endpoint.strip().rstrip("/")
    if not cleaned:
        return ""
    if cleaned.endswith("/v1/metrics"):
        return cleaned
    return f"{cleaned}/v1/metrics"


class PipelineTelemetry:
    """Thread-safe OpenTelemetry metrics collector and OTLP exporter."""

    def __init__(
        self,
        service_name: str | None = None,
        otlp_endpoint: str | None = None,
        instance_id: str | None = None,
        api_token: str | None = None,
        export_interval_ms: int | None = None,
        extra_readers: Sequence[MetricReader] = (),
        enable_otlp: bool = True,
    ) -> None:
        self._lock = threading.Lock()
        self._pipeline_running: int = 0
        self._source_connected: int = 0
        self._shutdown_called = False
        self.last_error: str | None = None

        resolved_service = service_name or os.getenv("OTEL_SERVICE_NAME", config.OTEL_SERVICE_NAME)
        resolved_endpoint = _resolve_metrics_endpoint(
            otlp_endpoint if otlp_endpoint is not None else os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", config.OTEL_EXPORTER_OTLP_ENDPOINT)
        )
        interval = export_interval_ms or config.OTEL_METRIC_EXPORT_INTERVAL_MS

        readers: list[MetricReader] = list(extra_readers)
        self.otlp_configured = False

        if enable_otlp and resolved_endpoint:
            try:
                from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

                headers = _build_otlp_headers(instance_id=instance_id, api_token=api_token)
                exporter = OTLPMetricExporter(
                    endpoint=resolved_endpoint,
                    headers=headers,
                    timeout=5,
                )
                readers.append(
                    PeriodicExportingMetricReader(
                        exporter=exporter,
                        export_interval_millis=interval,
                    )
                )
                self.otlp_configured = True
            except Exception as exc:
                logger.warning("OTLP exporter initialization failed (pipeline will continue): %s", exc)

        resource = Resource.create(
            {
                "service.name": resolved_service,
                "service.namespace": "shastra-incident-intelligence",
            }
        )
        self._provider = MeterProvider(resource=resource, metric_readers=readers)
        self._meter = self._provider.get_meter("incident_intelligence.pipeline", version="1.0.0")

        # Counters
        self._events_received = self._meter.create_counter(
            name="events_received_total",
            unit="1",
            description="Total business events received by the ingestion stage.",
        )
        self._events_validated = self._meter.create_counter(
            name="events_validated_total",
            unit="1",
            description="Total business events passing schema validation.",
        )
        self._events_processed = self._meter.create_counter(
            name="events_processed_total",
            unit="1",
            description="Total business events successfully processed and stored.",
        )
        self._events_failed = self._meter.create_counter(
            name="events_failed_total",
            unit="1",
            description="Total business events that failed during processing or storage.",
        )
        self._events_rejected = self._meter.create_counter(
            name="events_rejected_total",
            unit="1",
            description="Total business events rejected due to schema or data validation errors.",
        )
        self._stream_reconnects = self._meter.create_counter(
            name="stream_reconnects_total",
            unit="1",
            description="Total source stream reconnect attempts.",
        )

        # Histogram for actual processing latency
        self._processing_duration_ms = self._meter.create_histogram(
            name="processing_duration_ms",
            unit="ms",
            description="Actual end-to-end processing latency per event in milliseconds.",
        )

        # Observable Gauges for live status
        self._meter.create_observable_gauge(
            name="pipeline_running",
            callbacks=[self._observe_pipeline_running],
            unit="1",
            description="1 if the streaming pipeline is running, 0 otherwise.",
        )
        self._meter.create_observable_gauge(
            name="source_connected",
            callbacks=[self._observe_source_connected],
            unit="1",
            description="1 if the event source is connected, 0 otherwise.",
        )

    def _observe_pipeline_running(self, _options: CallbackOptions) -> list[Observation]:
        with self._lock:
            return [Observation(self._pipeline_running, {"pipeline": config.PIPELINE_NAME})]

    def _observe_source_connected(self, _options: CallbackOptions) -> list[Observation]:
        with self._lock:
            return [Observation(self._source_connected, {"pipeline": config.PIPELINE_NAME})]

    def set_pipeline_running(self, running: bool) -> None:
        with self._lock:
            self._pipeline_running = 1 if running else 0

    def set_source_connected(self, connected: bool) -> None:
        with self._lock:
            self._source_connected = 1 if connected else 0

    def record_received(self, source: str, fault_type: str = "none") -> None:
        self._events_received.add(1, {"pipeline": config.PIPELINE_NAME, "source": source, "fault_type": fault_type})

    def record_validated(self, source: str, category: str = "unknown") -> None:
        self._events_validated.add(1, {"pipeline": config.PIPELINE_NAME, "source": source, "category": category})

    def record_rejected(self, source: str, reason: str = "validation_error") -> None:
        self._events_rejected.add(1, {"pipeline": config.PIPELINE_NAME, "source": source, "reason": reason})

    def record_processed(self, source: str, duration_ms: float, fault_type: str = "none") -> None:
        attrs = {"pipeline": config.PIPELINE_NAME, "source": source, "fault_type": fault_type}
        self._events_processed.add(1, attrs)
        self._processing_duration_ms.record(max(0.0, float(duration_ms)), attrs)

    def record_failed(self, source: str, stage: str, fault_type: str, duration_ms: float) -> None:
        attrs = {"pipeline": config.PIPELINE_NAME, "source": source, "stage": stage, "fault_type": fault_type}
        self._events_failed.add(1, attrs)
        self._processing_duration_ms.record(max(0.0, float(duration_ms)), {"pipeline": config.PIPELINE_NAME, "source": source, "fault_type": fault_type})

    def record_reconnect(self, source: str) -> None:
        self._stream_reconnects.add(1, {"pipeline": config.PIPELINE_NAME, "source": source})

    def force_flush(self) -> None:
        """Flush buffered metrics without raising if OTLP destination is unavailable."""
        try:
            ok = self._provider.force_flush(timeout_millis=3000)
            if ok is False:
                self.last_error = "OTLP exporter flush returned false (destination unreachable or timed out)"
            else:
                self.last_error = None
        except Exception as exc:
            self.last_error = str(exc)
            logger.warning("OTLP force_flush failed (business pipeline unaffected): %s", exc)

    def shutdown(self) -> None:
        """Flush and shut down the MeterProvider cleanly."""
        if self._shutdown_called:
            return
        self._shutdown_called = True
        self.set_pipeline_running(False)
        self.set_source_connected(False)
        try:
            self._provider.force_flush(timeout_millis=3000)
        except Exception:
            pass
        try:
            self._provider.shutdown(timeout_millis=3000)
        except Exception as exc:
            logger.warning("OTLP shutdown warning: %s", exc)


def create_in_memory_telemetry() -> tuple[PipelineTelemetry, InMemoryMetricReader]:
    """Helper for tests: create a PipelineTelemetry backed by an InMemoryMetricReader."""
    reader = InMemoryMetricReader()
    telemetry = PipelineTelemetry(extra_readers=[reader], enable_otlp=False)
    return telemetry, reader