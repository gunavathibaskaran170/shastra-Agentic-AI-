"""Background Order Stream Manager for starting/stopping/controlling ContinuousOrderPipeline from the dashboard."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

import config
from app.dashboard.services.event_bus import EventBus
from app.simulator.fault_injector import validate_fault_type
from app.simulator.metrics_generator import utc_now_iso
from app.simulator.stream_pipeline import ContinuousOrderPipeline


class OrderStreamManager:
    """Thread-safe lifecycle manager for in-process ContinuousOrderPipeline."""

    def __init__(self, event_bus: EventBus) -> None:
        self.event_bus = event_bus
        self._lock = threading.Lock()
        self._pipeline: ContinuousOrderPipeline | None = None
        self._thread: threading.Thread | None = None
        self._fault_started_at: str | None = None
        self._fault_ended_at: str | None = None

    def start(
        self,
        events_per_second: float = 1.0,
        fault_type: str = "none",
        slow_delay_seconds: float = 0.65,
        window_size: int = 5,
    ) -> dict[str, Any]:
        normalized_fault = validate_fault_type(fault_type)
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("Order stream is already running.")
            self._pipeline = ContinuousOrderPipeline(
                events_per_second=events_per_second,
                fault_type=normalized_fault,
                slow_delay_seconds=slow_delay_seconds,
                window_size=window_size,
            )
            now = utc_now_iso()
            self._fault_started_at = now if normalized_fault != "none" else None
            self._fault_ended_at = None

            def _runner() -> None:
                assert self._pipeline is not None
                self._pipeline.run()
                self.event_bus.publish("order_stream_stopped", {"timestamp": utc_now_iso()})

            self._thread = threading.Thread(target=_runner, daemon=True)
            self._thread.start()

        self.event_bus.publish("order_stream_started", {"rate": events_per_second, "fault_type": normalized_fault})
        return self.get_status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            pipeline = self._pipeline
            thread = self._thread
            if self._fault_started_at and not self._fault_ended_at:
                self._fault_ended_at = utc_now_iso()
        if pipeline is not None:
            pipeline.stop()
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        # Also signal any external stream.py process via orders.db
        if config.DEFAULT_DB_PATH.exists():
            try:
                with sqlite3.connect(config.DEFAULT_DB_PATH) as conn:
                    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    if "order_stream_state" in tables:
                        conn.execute("UPDATE order_stream_state SET stop_requested = 1, running = 0, source_connected = 0 WHERE id = 1")
                        conn.commit()
            except sqlite3.Error:
                pass
        return self.get_status()

    def set_fault(self, fault_type: str) -> dict[str, Any]:
        normalized = validate_fault_type(fault_type)
        with self._lock:
            pipeline = self._pipeline
            now = utc_now_iso()
            if normalized == "none":
                if self._fault_started_at and not self._fault_ended_at:
                    self._fault_ended_at = now
            else:
                self._fault_started_at = now
                self._fault_ended_at = None
        if pipeline is not None:
            pipeline.set_fault_type(normalized)
        elif config.DEFAULT_DB_PATH.exists():
            try:
                with sqlite3.connect(config.DEFAULT_DB_PATH) as conn:
                    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    if "order_stream_state" in tables:
                        conn.execute("UPDATE order_stream_state SET requested_fault = ? WHERE id = 1", (normalized,))
                        conn.commit()
            except sqlite3.Error:
                pass
        self.event_bus.publish("order_stream_fault_changed", {"fault_type": normalized})
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            pipeline = self._pipeline
            running = bool(self._thread is not None and self._thread.is_alive())
            fault_started_at = self._fault_started_at
            fault_ended_at = self._fault_ended_at

        if pipeline is None:
            return {
                "running": False,
                "active_fault": "none",
                "fault_started_at": fault_started_at,
                "fault_ended_at": fault_ended_at,
            }
        stats = pipeline.get_stats()
        return {
            "running": running and stats.running,
            "source_connected": stats.source_connected,
            "events_per_second": pipeline.events_per_second,
            "active_fault": stats.active_fault,
            "fault_started_at": fault_started_at,
            "fault_ended_at": fault_ended_at,
            "events_received": stats.events_received,
            "events_validated": stats.events_validated,
            "events_rejected": stats.events_rejected,
            "events_processed": stats.events_processed,
            "events_failed": stats.events_failed,
            "incidents_detected": stats.incidents_detected,
            "total_revenue": stats.total_revenue,
            "last_latency_ms": stats.last_latency_ms,
            "last_event_timestamp": stats.last_event_timestamp,
            "otlp_configured": pipeline.telemetry.otlp_configured,
            "otlp_last_error": pipeline.telemetry.last_error,
            "recent_errors": list(reversed(stats.recent_errors[-5:])),
        }