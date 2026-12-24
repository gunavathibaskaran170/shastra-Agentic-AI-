"""Logistics anomaly detection and primary-fault deduplication engine."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import config
from app.detection.detector import write_signal
from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.simulator.metrics_generator import utc_now_iso


class LogisticsAnomalyEngine:
    """Detects operational anomalies and distinguishes primary faults from downstream symptoms."""

    def __init__(self, db_path: Path = LOGISTICS_DB_PATH) -> None:
        self.db_path = db_path
        self._run_primary_anomalies: dict[str, set[str]] = {}

    def evaluate_metric(
        self,
        run_id: str,
        scenario: str,
        metric: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Evaluate a stage metric and return newly detected primary anomalies."""
        anomalies: list[dict[str, Any]] = []
        seen = self._run_primary_anomalies.setdefault(run_id, set())

        stage = metric["stage"]
        err_rate = float(metric.get("error_rate", 0.0))
        proc_lat = float(metric.get("processing_latency_ms", 0.0))
        delayed = int(metric.get("delayed_shipments", 0))
        throughput = float(metric.get("throughput", 0.0))
        ts = metric.get("timestamp") or utc_now_iso()

        # Primary fault 1: API / Data validation failure spike
        if err_rate > 0.05 and "ERROR_RATE_SPIKE" not in seen:
            seen.add("ERROR_RATE_SPIKE")
            anomalies.append(
                self._build_anomaly(
                    run_id=run_id,
                    anomaly_type="API_OR_VALIDATION_FAILURE",
                    affected_component=stage,
                    observed_value=err_rate,
                    expected_value=0.01,
                    threshold=0.05,
                    severity="CRITICAL" if err_rate >= 0.5 else "HIGH",
                    detected_at=ts,
                    description=f"Error rate {err_rate:.2%} in {stage} exceeded threshold 5.0%.",
                )
            )

        # Primary fault 2: Hub congestion / processing latency spike
        if proc_lat > 450.0 and "LATENCY_SPIKE" not in seen:
            seen.add("LATENCY_SPIKE")
            anomalies.append(
                self._build_anomaly(
                    run_id=run_id,
                    anomaly_type="HUB_CONGESTION_LATENCY" if scenario == "HUB_CONGESTION" else "PROCESSING_LATENCY_SPIKE",
                    affected_component=stage,
                    observed_value=proc_lat,
                    expected_value=145.0,
                    threshold=450.0,
                    severity="HIGH" if proc_lat > 800.0 else "MEDIUM",
                    detected_at=ts,
                    description=f"Processing latency {proc_lat:.1f}ms in {stage} exceeded 450.0ms baseline ceiling.",
                )
            )

        # Primary fault 3: Shipment delay spike (vehicle breakdown / route delay / congestion)
        if delayed >= 3 and "DELAY_SPIKE" not in seen:
            seen.add("DELAY_SPIKE")
            anomalies.append(
                self._build_anomaly(
                    run_id=run_id,
                    anomaly_type="SHIPMENT_DELAY_SPIKE",
                    affected_component=stage,
                    observed_value=float(delayed),
                    expected_value=0.0,
                    threshold=3.0,
                    severity="HIGH" if delayed >= 8 else "MEDIUM",
                    detected_at=ts,
                    description=f"{delayed} shipments delayed in {stage} (threshold=3).",
                )
            )

        # Primary fault 4: Throughput drop
        if throughput > 0 and throughput < 15.0 and "THROUGHPUT_DROP" not in seen and not anomalies:
            seen.add("THROUGHPUT_DROP")
            anomalies.append(
                self._build_anomaly(
                    run_id=run_id,
                    anomaly_type="THROUGHPUT_DROP",
                    affected_component=stage,
                    observed_value=throughput,
                    expected_value=150.0,
                    threshold=15.0,
                    severity="MEDIUM",
                    detected_at=ts,
                    description=f"Throughput dropped to {throughput:.1f} shipments/s in {stage}.",
                )
            )

        return anomalies

    def _build_anomaly(
        self,
        run_id: str,
        anomaly_type: str,
        affected_component: str,
        observed_value: float,
        expected_value: float,
        threshold: float,
        severity: str,
        detected_at: str,
        description: str,
    ) -> dict[str, Any]:
        with get_connection(self.db_path) as conn:
            evt_rows = conn.execute(
                """
                SELECT event_id, hub_id FROM shipment_events
                WHERE run_id = ? AND stage = ?
                ORDER BY sequence_number DESC LIMIT 10
                """,
                (run_id, affected_component),
            ).fetchall()

        supporting_ids = [r["event_id"] for r in evt_rows]
        affected_hub = next((r["hub_id"] for r in evt_rows if r["hub_id"]), "HUB-BLR-SORT")

        return {
            "anomaly_id": f"ANOM-{uuid.uuid4().hex[:8].upper()}",
            "run_id": run_id,
            "anomaly_type": anomaly_type,
            "affected_component": affected_component,
            "affected_hub": affected_hub,
            "observed_value": observed_value,
            "expected_value": expected_value,
            "threshold": threshold,
            "detected_at": detected_at,
            "severity": severity,
            "supporting_event_ids": supporting_ids,
            "description": description,
        }

    def record_incident(self, run_id: str, anomaly: dict[str, Any]) -> dict[str, Any]:
        """Persist incident to SQLite and write outputs/incidents/signal.json."""
        incident_id = f"INC-2026-{uuid.uuid4().hex[:6].upper()}"
        with get_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO incidents (
                    incident_id, run_id, anomaly_id, timestamp, status, severity,
                    anomaly_type, affected_component, affected_hub, observed_value,
                    expected_value, threshold, description, supporting_event_ids_json
                ) VALUES (?, ?, ?, ?, 'OPEN', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    incident_id,
                    run_id,
                    anomaly["anomaly_id"],
                    anomaly["detected_at"],
                    anomaly["severity"],
                    anomaly["anomaly_type"],
                    anomaly["affected_component"],
                    anomaly.get("affected_hub"),
                    anomaly["observed_value"],
                    anomaly["expected_value"],
                    anomaly["threshold"],
                    anomaly["description"],
                    json.dumps(anomaly["supporting_event_ids"]),
                ),
            )
            conn.commit()

        signal = {
            "schema_version": "1.0",
            "incident_id": incident_id,
            "run_id": run_id,
            "anomaly_id": anomaly["anomaly_id"],
            "timestamp": anomaly["detected_at"],
            "status": "OPEN",
            "source": "logistics_monitoring",
            "pipeline": "logistics_network",
            "stage": anomaly["affected_component"].lower(),
            "pipeline_stage": anomaly["affected_component"],
            "signal_type": "anomaly",
            "anomaly_type": anomaly["anomaly_type"],
            "severity_hint": anomaly["severity"],
            "affected_hub": anomaly.get("affected_hub"),
            "description": anomaly["description"],
            "affected_metric": anomaly["anomaly_type"].lower(),
            "observed_value": anomaly["observed_value"],
            "baseline_value": anomaly["expected_value"],
            "threshold": anomaly["threshold"],
            "supporting_event_ids": anomaly["supporting_event_ids"],
            "observations": [
                {
                    "metric": anomaly["anomaly_type"].lower(),
                    "observed_value": anomaly["observed_value"],
                    "expected_value": anomaly["expected_value"],
                }
            ],
            "evidence": {
                "logs": "data/logs/events.jsonl",
                "metrics": "data/metrics/metrics.jsonl",
                "database": "data/raw/logistics.db",
            },
            "data_sources": [
                "data/logs/events.jsonl",
                "data/metrics/metrics.jsonl",
                "data/raw/logistics.db",
            ],
            "related_sources": ["logs", "metrics", "changes", "dependencies"],
        }
        write_signal(signal, config.DEFAULT_SIGNAL_PATH)
        return signal
