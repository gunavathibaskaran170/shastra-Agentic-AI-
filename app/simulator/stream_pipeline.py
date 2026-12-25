"""Continuous real-time order event streaming pipeline with OpenTelemetry and fault injection.

Runs indefinitely at a configurable event rate (default: 1.0 event/second) until
stopped via Ctrl+C or stop(). Reuses Person 1's validation, transformation,
revenue calculation, SQLite storage, fault injection, and anomaly detection.
"""

from __future__ import annotations

import copy
import json
import logging
import random
import sqlite3
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import config
from app.detection.baseline import load_baseline
from app.detection.detector import AnomalyDetector, DetectionResult, write_signal
from app.observability.telemetry import PipelineTelemetry
from app.simulator.fault_injector import (
    FaultInjector,
    SimulatedFaultError,
    validate_fault_type,
)
from app.simulator.metrics_generator import (
    TelemetryCollector,
    utc_now_iso,
)
from app.simulator.pipeline import (
    CURRENCIES,
    PRODUCTS,
    REGIONS,
    calculate_revenue,
    store_orders_sqlite,
    transform_orders,
    validate_orders,
)

logger = logging.getLogger(__name__)

PRODUCT_CATEGORIES: tuple[str, ...] = (
    "ELECTRONICS",
    "APPAREL",
    "HOME_GOODS",
    "INDUSTRIAL",
    "LOGISTICS_SUPPLIES",
)

SOURCE_LOCAL_DEMO = "local_synthetic_demo"
SOURCE_FAULT_DEMO = "fault_injected_demo"


@dataclass
class StreamStats:
    """Thread-safe summary of live streaming pipeline execution."""

    events_received: int = 0
    events_validated: int = 0
    events_rejected: int = 0
    events_processed: int = 0
    events_failed: int = 0
    incidents_detected: int = 0
    total_revenue: float = 0.0
    last_event_id: str | None = None
    last_event_timestamp: str | None = None
    last_latency_ms: float = 0.0
    running: bool = False
    source_connected: bool = False
    active_fault: str = "none"
    recent_errors: list[str] = field(default_factory=list)


class OrderEventProducer:
    """Generates continuous, unique, realistic synthetic order events."""

    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._sequence = 0

    def next_event(self, fault_type: str = "none") -> dict[str, Any]:
        """Produce a single unique order event with explicit source labeling."""
        self._sequence += 1
        now_iso = utc_now_iso()
        uid = uuid.uuid4().hex[:8].upper()
        region = self._rng.choice(REGIONS)
        currency = self._rng.choice(CURRENCIES)
        product_id = self._rng.choice(PRODUCTS)
        category = self._rng.choice(PRODUCT_CATEGORIES)
        quantity = self._rng.randint(1, 10)
        unit_price = round(self._rng.uniform(15.0, 250.0), 2)
        amount = round(quantity * unit_price, 2)
        source_label = SOURCE_FAULT_DEMO if fault_type != "none" else SOURCE_LOCAL_DEMO

        return {
            "event_id": f"EVT-{uid}-{self._sequence:06d}",
            "timestamp": now_iso,
            "order_id": f"ORD-{uid}-{self._sequence:06d}",
            "customer_id": f"CUST-{self._rng.randint(1000, 9999)}",
            "product_id": product_id,
            "product_category": category,
            "customer_region": region,
            "quantity": quantity,
            "unit_price": unit_price,
            "amount": amount,
            "total_amount": amount,
            "currency": currency,
            "source": source_label,
            "event_type": "ORDER_CREATED",
            "order_timestamp": now_iso,
            "order_status": "NEW",
            "created_at": now_iso,
        }


def _build_window_baseline(base: dict[str, Any], window_size: int) -> dict[str, Any]:
    """Scale batch baseline rows_processed expectations to match a streaming window."""
    scaled = copy.deepcopy(base)
    stages = scaled.get("stages", {})
    for stage_stats in stages.values():
        if "rows_processed" in stage_stats:
            stage_stats["rows_processed"]["mean"] = float(window_size)
            stage_stats["rows_processed"]["std"] = max(1.0, window_size * 0.1)
            stage_stats["rows_processed"]["min"] = float(max(1, window_size - 1))
            stage_stats["rows_processed"]["max"] = float(window_size)
    return scaled


class ContinuousOrderPipeline:
    """Continuous real-time streaming order pipeline with OpenTelemetry and anomaly detection."""

    def __init__(
        self,
        events_per_second: float = config.DEFAULT_STREAM_RATE,
        fault_type: str = "none",
        slow_delay_seconds: float = 0.65,
        window_size: int = 5,
        db_path: Path = config.DEFAULT_DB_PATH,
        logs_path: Path = config.DEFAULT_LOGS_PATH,
        metrics_path: Path = config.DEFAULT_METRICS_PATH,
        signal_path: Path = config.DEFAULT_SIGNAL_PATH,
        baseline_path: Path = config.DEFAULT_BASELINE_PATH,
        telemetry: PipelineTelemetry | None = None,
        persist_jsonl: bool = True,
        seed: int | None = None,
    ) -> None:
        if events_per_second <= 0:
            raise ValueError("events_per_second must be > 0")
        if window_size < 1:
            raise ValueError("window_size must be >= 1")

        self.events_per_second = float(events_per_second)
        self._fault_type = validate_fault_type(fault_type)
        self.slow_delay_seconds = float(slow_delay_seconds)
        self.window_size = int(window_size)
        self.db_path = Path(db_path)
        self.logs_path = Path(logs_path)
        self.metrics_path = Path(metrics_path)
        self.signal_path = Path(signal_path)
        self.baseline_path = Path(baseline_path)
        self.persist_jsonl = persist_jsonl

        self.telemetry = telemetry or PipelineTelemetry()
        self.producer = OrderEventProducer(seed=seed)

        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._seen_order_ids: deque[str] = deque(maxlen=1000)
        self._recent_errors: deque[str] = deque(maxlen=25)
        self._stats = StreamStats(active_fault=self._fault_type)

        base_baseline = self._load_or_default_baseline()
        self._window_baseline = _build_window_baseline(base_baseline, self.window_size)
        self._detector = AnomalyDetector(self._window_baseline)

    def _load_or_default_baseline(self) -> dict[str, Any]:
        if self.baseline_path.exists():
            return load_baseline(self.baseline_path)
        return {
            "pipeline": config.PIPELINE_NAME,
            "stages": {
                stage: {
                    "rows_processed": {"mean": float(self.window_size), "std": 1.0},
                    "error_rate": {"mean": 0.0, "std": 0.01},
                    "duration_seconds": {"mean": 0.01, "std": 0.02},
                }
                for stage in ("ingest", "validate", "transform", "calculate_revenue", "store")
            },
        }

    def set_fault_type(self, fault_type: str) -> None:
        """Dynamically switch the active fault scenario during streaming."""
        normalized = validate_fault_type(fault_type)
        with self._lock:
            self._fault_type = normalized
            self._stats.active_fault = normalized
            if normalized == "none":
                self._recent_errors.clear()
        self._persist_stream_state()

    def get_stats(self) -> StreamStats:
        """Return a snapshot of current streaming statistics."""
        with self._lock:
            return StreamStats(
                events_received=self._stats.events_received,
                events_validated=self._stats.events_validated,
                events_rejected=self._stats.events_rejected,
                events_processed=self._stats.events_processed,
                events_failed=self._stats.events_failed,
                incidents_detected=self._stats.incidents_detected,
                total_revenue=round(self._stats.total_revenue, 2),
                last_event_id=self._stats.last_event_id,
                last_event_timestamp=self._stats.last_event_timestamp,
                last_latency_ms=self._stats.last_latency_ms,
                running=self._stats.running,
                source_connected=self._stats.source_connected,
                active_fault=self._stats.active_fault,
                recent_errors=list(self._recent_errors),
            )

    def _ensure_stream_tables(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS order_stream_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                running INTEGER NOT NULL,
                source_connected INTEGER NOT NULL,
                events_per_second REAL NOT NULL,
                active_fault TEXT NOT NULL,
                source_label TEXT NOT NULL,
                events_received INTEGER NOT NULL,
                events_validated INTEGER NOT NULL,
                events_rejected INTEGER NOT NULL,
                events_processed INTEGER NOT NULL,
                events_failed INTEGER NOT NULL,
                incidents_detected INTEGER NOT NULL,
                total_revenue REAL NOT NULL,
                last_event_id TEXT,
                last_event_timestamp TEXT,
                last_latency_ms REAL NOT NULL,
                otlp_configured INTEGER NOT NULL,
                otlp_last_error TEXT,
                updated_at TEXT NOT NULL,
                recent_errors_json TEXT NOT NULL,
                stop_requested INTEGER NOT NULL DEFAULT 0,
                requested_fault TEXT
            )
            """
        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(order_stream_state)").fetchall()}
        if "stop_requested" not in cols:
            conn.execute("ALTER TABLE order_stream_state ADD COLUMN stop_requested INTEGER NOT NULL DEFAULT 0")
        if "requested_fault" not in cols:
            conn.execute("ALTER TABLE order_stream_state ADD COLUMN requested_fault TEXT")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS order_stream_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                events_received INTEGER NOT NULL,
                events_processed INTEGER NOT NULL,
                events_rejected INTEGER NOT NULL,
                events_failed INTEGER NOT NULL,
                total_revenue REAL NOT NULL,
                avg_latency_ms REAL NOT NULL,
                throughput_eps REAL NOT NULL,
                fault_type TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS order_stream_rejections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                event_id TEXT NOT NULL,
                order_id TEXT,
                stage TEXT NOT NULL,
                status TEXT NOT NULL,
                error_message TEXT NOT NULL,
                fault_type TEXT NOT NULL
            )
            """
        )

    def _persist_stream_state(self, outcomes: list[dict[str, Any]] | None = None, avg_dur_ms: float | None = None) -> None:
        """Persist bounded live stream snapshot to orders.db for cross-process dashboard visibility."""
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            stats = self.get_stats()
            source_label = SOURCE_FAULT_DEMO if stats.active_fault != "none" else SOURCE_LOCAL_DEMO
            now_iso = utc_now_iso()
            with sqlite3.connect(self.db_path) as conn:
                self._ensure_stream_tables(conn)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO order_stream_state (
                        id, running, source_connected, events_per_second, active_fault, source_label,
                        events_received, events_validated, events_rejected, events_processed, events_failed,
                        incidents_detected, total_revenue, last_event_id, last_event_timestamp, last_latency_ms,
                        otlp_configured, otlp_last_error, updated_at, recent_errors_json
                    ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        1 if stats.running else 0,
                        1 if stats.source_connected else 0,
                        self.events_per_second,
                        stats.active_fault,
                        source_label,
                        stats.events_received,
                        stats.events_validated,
                        stats.events_rejected,
                        stats.events_processed,
                        stats.events_failed,
                        stats.incidents_detected,
                        stats.total_revenue,
                        stats.last_event_id,
                        stats.last_event_timestamp,
                        stats.last_latency_ms,
                        1 if self.telemetry.otlp_configured else 0,
                        self.telemetry.last_error,
                        now_iso,
                        json.dumps(stats.recent_errors),
                    ),
                )
                if outcomes:
                    ok_cnt = sum(1 for o in outcomes if o["status"] == "PROCESSED")
                    rej_cnt = sum(1 for o in outcomes if o["status"] == "REJECTED")
                    fail_cnt = sum(1 for o in outcomes if o["status"] == "FAILED")
                    mean_ms = avg_dur_ms if avg_dur_ms is not None else (
                        sum(o["duration_ms"] for o in outcomes) / max(1, len(outcomes))
                    )
                    conn.execute(
                        """
                        INSERT INTO order_stream_history (
                            timestamp, events_received, events_processed, events_rejected, events_failed,
                            total_revenue, avg_latency_ms, throughput_eps, fault_type
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            now_iso,
                            len(outcomes),
                            ok_cnt,
                            rej_cnt,
                            fail_cnt,
                            stats.total_revenue,
                            round(mean_ms, 2),
                            round(self.events_per_second if stats.running else 0.0, 2),
                            stats.active_fault,
                        ),
                    )
                    conn.execute(
                        "DELETE FROM order_stream_history WHERE id NOT IN (SELECT id FROM order_stream_history ORDER BY id DESC LIMIT 120)"
                    )
                    for o in outcomes:
                        if o["status"] != "PROCESSED":
                            conn.execute(
                                """
                                INSERT INTO order_stream_rejections (
                                    timestamp, event_id, order_id, stage, status, error_message, fault_type
                                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    now_iso,
                                    stats.last_event_id or "",
                                    None,
                                    o["stage"],
                                    o["status"],
                                    o.get("error", "Unknown error"),
                                    stats.active_fault,
                                ),
                            )
                    conn.execute(
                        "DELETE FROM order_stream_rejections WHERE id NOT IN (SELECT id FROM order_stream_rejections ORDER BY id DESC LIMIT 50)"
                    )
                conn.commit()
        except Exception as exc:
            logger.debug("Stream state snapshot skipped: %s", exc)

    def _poll_control_commands(self) -> None:
        """Check orders.db for cross-process stop or fault-switch commands from the dashboard."""
        if not self.db_path.exists():
            return
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    "SELECT stop_requested, requested_fault FROM order_stream_state WHERE id = 1"
                ).fetchone()
                if not row:
                    return
                if row["stop_requested"]:
                    conn.execute("UPDATE order_stream_state SET stop_requested = 0 WHERE id = 1")
                    conn.commit()
                    self.stop()
                elif row["requested_fault"]:
                    req_fault = str(row["requested_fault"])
                    conn.execute("UPDATE order_stream_state SET requested_fault = NULL WHERE id = 1")
                    conn.commit()
                    self.set_fault_type(req_fault)
        except Exception:
            pass

    def stop(self) -> None:
        """Signal the continuous loop to stop gracefully."""
        self._stop_event.set()

    def process_single_event(self, raw_event: dict[str, Any]) -> dict[str, Any]:
        """Process one business event through ingest -> validate -> transform -> revenue -> store.

        Returns a structured per-event execution outcome dictionary.
        """
        start_perf = time.perf_counter()
        with self._lock:
            active_fault = self._fault_type

        injector = FaultInjector(active_fault, slow_delay_seconds=self.slow_delay_seconds)
        source = str(raw_event.get("source", SOURCE_LOCAL_DEMO))
        category = str(raw_event.get("product_category", "unknown"))
        event_id = str(raw_event.get("event_id", ""))
        order_id = raw_event.get("order_id")

        with self._lock:
            self._stats.events_received += 1
            self._stats.last_event_id = event_id
            self._stats.last_event_timestamp = str(raw_event.get("timestamp", utc_now_iso()))
        self.telemetry.record_received(source=source, fault_type=active_fault)

        # Duplicate check (bounded memory)
        if isinstance(order_id, str) and order_id:
            if order_id in self._seen_order_ids:
                duration_ms = (time.perf_counter() - start_perf) * 1000.0
                self.telemetry.record_rejected(source=source, reason="duplicate_order")
                with self._lock:
                    self._stats.events_rejected += 1
                    self._stats.last_latency_ms = round(duration_ms, 2)
                return {
                    "status": "REJECTED",
                    "stage": "ingest",
                    "duration_ms": duration_ms,
                    "error": f"Duplicate order_id {order_id}",
                }
            self._seen_order_ids.append(order_id)

        # Apply data-level fault mutation if active
        mutated_batch = injector.mutate_orders([raw_event])

        # Stage 1: Validate
        valid_orders, val_errors = validate_orders(mutated_batch)
        if not valid_orders:
            duration_ms = (time.perf_counter() - start_perf) * 1000.0
            err_msg = val_errors[0] if val_errors else "Validation failed"
            with self._lock:
                self._stats.events_rejected += 1
                self._stats.last_latency_ms = round(duration_ms, 2)
                self._recent_errors.append(err_msg)
            self.telemetry.record_rejected(source=source, reason="schema_validation")
            self.telemetry.record_failed(source=source, stage="validate", fault_type=active_fault, duration_ms=duration_ms)
            return {
                "status": "REJECTED",
                "stage": "validate",
                "duration_ms": duration_ms,
                "error": err_msg,
            }

        with self._lock:
            self._stats.events_validated += 1
        self.telemetry.record_validated(source=source, category=category)

        # Stage 2: Transform (with optional api_timeout or slow_processing)
        try:
            delay = injector.check_stage("transform")
            if delay > 0:
                time.sleep(delay)
            transformed, trans_errors = transform_orders(valid_orders)
            if not transformed:
                err_msg = trans_errors[0] if trans_errors else "Transformation failed"
                raise SimulatedFaultError(service="order-transformer", stage="transform", message=err_msg)
        except SimulatedFaultError as exc:
            duration_ms = (time.perf_counter() - start_perf) * 1000.0
            with self._lock:
                self._stats.events_failed += 1
                self._stats.last_latency_ms = round(duration_ms, 2)
                self._recent_errors.append(str(exc))
            self.telemetry.record_failed(source=source, stage=exc.stage, fault_type=active_fault, duration_ms=duration_ms)
            return {
                "status": "FAILED",
                "stage": exc.stage,
                "duration_ms": duration_ms,
                "error": str(exc),
            }

        # Stage 3: Revenue calculation
        calc_delay = injector.check_stage("calculate_revenue")
        if calc_delay > 0:
            time.sleep(calc_delay)
        enriched, event_revenue = calculate_revenue(transformed)

        # Stage 4: SQLite Store
        try:
            store_delay = injector.check_stage("store")
            if store_delay > 0:
                time.sleep(store_delay)
            store_orders_sqlite(enriched, self.db_path)
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_perf) * 1000.0
            with self._lock:
                self._stats.events_failed += 1
                self._stats.last_latency_ms = round(duration_ms, 2)
                self._recent_errors.append(str(exc))
            self.telemetry.record_failed(source=source, stage="store", fault_type=active_fault, duration_ms=duration_ms)
            return {
                "status": "FAILED",
                "stage": "store",
                "duration_ms": duration_ms,
                "error": str(exc),
            }

        duration_ms = (time.perf_counter() - start_perf) * 1000.0
        with self._lock:
            self._stats.events_processed += 1
            self._stats.total_revenue += event_revenue
            self._stats.last_latency_ms = round(duration_ms, 2)
        self.telemetry.record_processed(source=source, duration_ms=duration_ms, fault_type=active_fault)

        return {
            "status": "PROCESSED",
            "stage": "store",
            "duration_ms": duration_ms,
            "revenue": event_revenue,
        }

    def _evaluate_window(self, outcomes: list[dict[str, Any]], fault_type: str) -> DetectionResult:
        """Aggregate a window of real event outcomes into stage metrics and run AnomalyDetector."""
        total = len(outcomes)
        collector = TelemetryCollector(config.PIPELINE_NAME)

        rejected_validate = sum(1 for o in outcomes if o["stage"] == "validate" and o["status"] == "REJECTED")
        failed_transform = sum(1 for o in outcomes if o["stage"] == "transform" and o["status"] == "FAILED")
        failed_store = sum(1 for o in outcomes if o["stage"] == "store" and o["status"] == "FAILED")
        processed_ok = sum(1 for o in outcomes if o["status"] == "PROCESSED")

        avg_dur_s = sum(o["duration_ms"] for o in outcomes) / max(1, total) / 1000.0

        val_ok = total - rejected_validate
        trans_ok = val_ok - failed_transform

        stage_specs = [
            ("ingest", total, 0.0, 0),
            ("validate", val_ok, rejected_validate / max(1, total), rejected_validate),
            ("transform", trans_ok, failed_transform / max(1, max(1, val_ok)), failed_transform),
            ("calculate_revenue", trans_ok, 0.0, 0),
            ("store", processed_ok, failed_store / max(1, max(1, trans_ok)), failed_store),
        ]

        for stage_name, rows_ok, err_rate, failed_cnt in stage_specs:
            collector.add_metric(
                stage=stage_name,
                rows_processed=rows_ok,
                error_rate=err_rate,
                duration_seconds=avg_dur_s if stage_name in ("transform", "calculate_revenue", "store") else 0.005,
                total_orders_received=total,
                failed_orders=failed_cnt,
                fault_type=fault_type,
            )

        for outcome in outcomes:
            if outcome["status"] != "PROCESSED":
                collector.add_log(
                    service=f"order-{outcome['stage']}",
                    level="ERROR",
                    message=outcome.get("error", "Processing error"),
                    processing_stage=outcome["stage"].upper(),
                    event_type="STREAM_PROCESSING_ERROR",
                )
        if processed_ok > 0:
            collector.add_log(
                service="order-stream-pipeline",
                level="INFO",
                message=f"Processed {processed_ok}/{total} streaming order events (avg_latency={avg_dur_s * 1000:.1f}ms)",
                processing_stage="STORAGE",
                event_type="STREAM_WINDOW_SUMMARY",
            )

        if self.persist_jsonl:
            collector.write_jsonl(self.logs_path, self.metrics_path, append=True)

        self._persist_stream_state(outcomes=outcomes, avg_dur_ms=avg_dur_s * 1000.0)

        stage_metrics = [m.to_dict() for m in collector.metrics]
        detection = self._detector.detect(stage_metrics)
        if detection.is_anomaly and detection.signal is not None:
            write_signal(detection.signal, self.signal_path)
            with self._lock:
                self._stats.incidents_detected += 1

        return detection

    def run(self, max_events: int | None = None) -> StreamStats:
        """Run the continuous streaming loop until stop() is called or max_events is reached."""
        config.ensure_directories()
        self._stop_event.clear()

        with self._lock:
            self._stats.running = True
            self._stats.source_connected = True
        self.telemetry.set_pipeline_running(True)
        self.telemetry.set_source_connected(True)
        self._persist_stream_state()

        interval = 1.0 / self.events_per_second
        window_outcomes: list[dict[str, Any]] = []
        processed_count = 0

        try:
            while not self._stop_event.is_set():
                if max_events is not None and processed_count >= max_events:
                    break

                tick_start = time.monotonic()
                with self._lock:
                    active_fault = self._fault_type

                event = self.producer.next_event(fault_type=active_fault)
                outcome = self.process_single_event(event)
                window_outcomes.append(outcome)
                processed_count += 1

                if len(window_outcomes) >= self.window_size:
                    self._evaluate_window(window_outcomes, fault_type=active_fault)
                    window_outcomes.clear()
                elif outcome["status"] != "PROCESSED":
                    self._persist_stream_state(outcomes=[outcome], avg_dur_ms=outcome["duration_ms"])

                self._poll_control_commands()
                if self._stop_event.is_set():
                    break

                elapsed = time.monotonic() - tick_start
                sleep_time = max(0.0, interval - elapsed)
                if sleep_time > 0:
                    self._stop_event.wait(timeout=sleep_time)

            if window_outcomes:
                with self._lock:
                    active_fault = self._fault_type
                self._evaluate_window(window_outcomes, fault_type=active_fault)
                window_outcomes.clear()
        finally:
            with self._lock:
                self._stats.running = False
                self._stats.source_connected = False
            self._persist_stream_state()
            self.telemetry.shutdown()

        return self.get_stats()