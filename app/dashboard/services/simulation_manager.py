"""Simulation manager bridging Person 1's pipeline, detector, and live SSE UI."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

import config
from app.dashboard.services.event_bus import EventBus
from app.detection.baseline import load_baseline
from app.detection.detector import AnomalyDetector, write_signal
from app.simulator.fault_injector import canonical_fault_name, validate_fault_type
from app.simulator.metrics_generator import read_records_jsonl, utc_now_iso
from app.simulator.pipeline import OrderRevenuePipeline
from scripts.setup_demo import setup_demo

STAGE_ORDER: tuple[str, ...] = ("ingest", "validate", "transform", "calculate_revenue", "store")
STAGE_LABELS: dict[str, str] = {
    "ingest": "Ingestion",
    "validate": "Validation",
    "transform": "Transformation",
    "calculate_revenue": "Revenue Calculation",
    "store": "Database Storage",
}


class SimulationManager:
    """Manages non-blocking pipeline runs, stop controls, and live telemetry state."""

    def __init__(self, event_bus: EventBus) -> None:
        self.event_bus = event_bus
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._running = False
        self._incident_count = 1 if config.DEFAULT_SIGNAL_PATH.exists() else 0

        self._status: dict[str, Any] = {
            "running": False,
            "pipeline": config.PIPELINE_NAME,
            "fault_type": "none",
            "canonical_fault": "NORMAL",
            "current_stage": "IDLE",
            "last_status": "IDLE",
            "orders_received": 0,
            "orders_processed": 0,
            "failed_orders": 0,
            "total_revenue": 0.0,
            "processing_latency_ms": 0.0,
            "pipeline_throughput": 0.0,
            "incidents_detected": self._incident_count,
            "last_event_timestamp": utc_now_iso(),
            "stages": {
                stage: {
                    "stage": stage,
                    "label": STAGE_LABELS[stage],
                    "status": "IDLE",
                    "processed": 0,
                    "failed": 0,
                    "duration_ms": 0.0,
                }
                for stage in STAGE_ORDER
            },
        }
        self._latest_detection: dict[str, Any] | None = None
        self._recent_orders: list[dict[str, Any]] = []

    def get_status(self) -> dict[str, Any]:
        with self._state_lock:
            return json.loads(json.dumps(self._status))

    def get_latest_detection(self) -> dict[str, Any] | None:
        with self._state_lock:
            return dict(self._latest_detection) if self._latest_detection else None

    def get_recent_orders(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._state_lock:
            if self._recent_orders:
                return list(self._recent_orders[-limit:])
        # Fallback to reading normal production SQLite DB
        if not config.DEFAULT_DB_PATH.exists():
            return []
        with sqlite3.connect(config.DEFAULT_DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT order_id, customer_id, product_id, quantity, total_amount,
                       order_timestamp, order_status, created_at
                FROM processed_orders
                ORDER BY rowid DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def start_simulation(
        self,
        order_count: int = 100,
        fault_type: str = "none",
        stage_delay: float = 0.25,
    ) -> dict[str, Any]:
        """Start a background simulation if none is currently running."""
        normalized_fault = validate_fault_type(fault_type)
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError("A simulation is already running. Stop it or wait for completion.")

        self._stop_event.clear()
        with self._state_lock:
            self._running = True
            self._status["running"] = True
            self._status["fault_type"] = normalized_fault
            self._status["canonical_fault"] = canonical_fault_name(normalized_fault)
            self._status["current_stage"] = "STARTING"
            self._status["last_status"] = "RUNNING"
            self._status["orders_received"] = order_count
            self._status["orders_processed"] = 0
            self._status["failed_orders"] = 0
            self._status["total_revenue"] = 0.0
            self._status["processing_latency_ms"] = 0.0
            self._status["pipeline_throughput"] = 0.0
            self._latest_detection = None
            for stage in STAGE_ORDER:
                self._status["stages"][stage].update(
                    {"status": "PENDING", "processed": 0, "failed": 0, "duration_ms": 0.0}
                )

        self._worker = threading.Thread(
            target=self._run_worker,
            args=(order_count, normalized_fault, stage_delay),
            daemon=True,
        )
        self._worker.start()
        return self.get_status()

    def stop_simulation(self) -> dict[str, Any]:
        """Signal an active simulation to stop."""
        self._stop_event.set()
        self.event_bus.publish(
            "simulation_stopping",
            {"message": "Stop requested by operator", "timestamp": utc_now_iso()},
        )
        return self.get_status()

    def _run_worker(self, order_count: int, fault_type: str, stage_delay: float) -> None:
        try:
            config.ensure_directories()
            if not config.DEFAULT_BASELINE_PATH.exists():
                baseline = setup_demo(order_count=order_count)
            else:
                baseline = load_baseline(config.DEFAULT_BASELINE_PATH)

            # Never inject faults into the normal production database
            target_db = (
                config.DEFAULT_DB_PATH
                if fault_type == "none"
                else config.RAW_DATA_DIR / "orders_fault_sandbox.db"
            )
            pipeline = OrderRevenuePipeline(db_path=target_db)

            def on_event(event_name: str, payload: dict[str, Any]) -> None:
                with self._state_lock:
                    self._status["last_event_timestamp"] = utc_now_iso()
                    if event_name == "stage_started":
                        stg = payload["stage"]
                        self._status["current_stage"] = STAGE_LABELS.get(stg, stg)
                        if stg in self._status["stages"]:
                            self._status["stages"][stg]["status"] = "RUNNING"
                    elif event_name == "order_generated":
                        self._recent_orders.append(payload["order"])
                        if len(self._recent_orders) > 200:
                            self._recent_orders = self._recent_orders[-200:]
                    elif event_name == "order_ingested":
                        for ord_item in payload.get("orders", []):
                            self._recent_orders.append(ord_item)
                        if len(self._recent_orders) > 200:
                            self._recent_orders = self._recent_orders[-200:]
                    elif event_name == "stage_completed":
                        stg = payload["stage"]
                        metric = payload.get("metric", {})
                        if stg in self._status["stages"]:
                            self._status["stages"][stg].update(
                                {
                                    "status": payload["status"],
                                    "processed": metric.get("rows_processed", 0),
                                    "failed": metric.get("failed_orders", 0),
                                    "duration_ms": metric.get("processing_latency_ms", 0.0),
                                }
                            )
                        if "total_revenue" in payload:
                            self._status["total_revenue"] = payload["total_revenue"]
                        if "orders" in payload and payload["orders"]:
                            self._recent_orders = list(payload["orders"])
                        self._status["processing_latency_ms"] = round(
                            sum(s["duration_ms"] for s in self._status["stages"].values()), 2
                        )
                        self._status["pipeline_throughput"] = metric.get("pipeline_throughput", 0.0)
                self.event_bus.publish(event_name, payload)

            run_result = pipeline.run(
                order_count=order_count,
                fault_type=fault_type,
                append_telemetry=True,
                base_delay=0.05,
                event_callback=on_event,
                stop_event=self._stop_event,
                stage_delay=stage_delay,
            )

            detector = AnomalyDetector(baseline)
            detection = detector.detect(run_result.stage_metrics)
            detection_payload = {
                "anomaly_detected": detection.anomaly_detected,
                "anomaly_type": detection.anomaly_type,
                "affected_metric": detection.affected_metric,
                "observed_value": detection.observed_value,
                "baseline_value": detection.baseline_value,
                "threshold": detection.threshold,
                "severity": detection.severity,
                "explanation": detection.explanation,
                "anomalous_stages": detection.anomalous_stages,
                "timestamp": detection.timestamp,
            }
            self.event_bus.publish("anomaly_detected", detection_payload)

            with self._state_lock:
                self._latest_detection = detection_payload
                self._status["orders_processed"] = run_result.stored_orders
                self._status["failed_orders"] = run_result.failed_orders
                self._status["total_revenue"] = run_result.total_revenue
                self._status["last_status"] = run_result.status
                self._status["current_stage"] = "COMPLETED"

            if detection.is_anomaly and detection.signal is not None:
                write_signal(detection.signal, config.DEFAULT_SIGNAL_PATH)
                with self._state_lock:
                    self._incident_count += 1
                    self._status["incidents_detected"] = self._incident_count
                self.event_bus.publish("incident_generated", detection.signal)

            self.event_bus.publish("simulation_completed", self.get_status())
        except InterruptedError:
            with self._state_lock:
                self._status["last_status"] = "STOPPED"
                self._status["current_stage"] = "STOPPED"
            self.event_bus.publish("simulation_stopped", self.get_status())
        except Exception as exc:
            with self._state_lock:
                self._status["last_status"] = "ERROR"
                self._status["current_stage"] = "ERROR"
            self.event_bus.publish("simulation_error", {"error": str(exc), "timestamp": utc_now_iso()})
        finally:
            with self._state_lock:
                self._running = False
                self._status["running"] = False
            self._run_lock.release()
