"""Command Center aggregation service for Order Streaming, Logistics, Incidents, and Health."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config
from app.dashboard.services.order_stream_manager import OrderStreamManager
from app.logistics.database import get_connection
from app.logistics.simulator import LogisticsSimulationEngine
from app.simulator.metrics_generator import utc_now_iso


def _is_recent_iso(ts_str: str | None, max_age_seconds: float = 15.0) -> bool:
    if not ts_str:
        return False
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() <= max_age_seconds
    except Exception:
        return False


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


class CommandCenterService:
    """Aggregates real-time Order Pipeline, Logistics, and Incident status without modifying Person 2/3."""

    def __init__(
        self,
        logistics_sim: LogisticsSimulationEngine,
        order_manager: OrderStreamManager,
        orders_db_path: Path = config.DEFAULT_DB_PATH,
    ) -> None:
        self.logistics_sim = logistics_sim
        self.order_manager = order_manager
        self.orders_db_path = Path(orders_db_path)

    def get_order_telemetry(self) -> dict[str, Any]:
        """Return live Order Pipeline telemetry from in-process manager or cross-process orders.db snapshot."""
        in_proc = self.order_manager.get_status()
        persisted_orders_count = 0
        persisted_revenue = 0.0
        recent_orders: list[dict[str, Any]] = []
        recent_rejections: list[dict[str, Any]] = []
        history: list[dict[str, Any]] = []
        db_state: dict[str, Any] | None = None

        if self.orders_db_path.exists():
            try:
                with sqlite3.connect(self.orders_db_path) as conn:
                    conn.row_factory = sqlite3.Row
                    tables = {
                        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    }
                    if "processed_orders" in tables:
                        row = conn.execute(
                            "SELECT COUNT(*) AS cnt, COALESCE(SUM(total_amount), 0.0) AS rev FROM processed_orders"
                        ).fetchone()
                        persisted_orders_count = int(row["cnt"])
                        persisted_revenue = round(float(row["rev"]), 2)
                        recent_orders = [
                            dict(r)
                            for r in conn.execute(
                                "SELECT order_id, customer_id, product_id, customer_region, quantity, total_amount, currency, order_status, order_timestamp "
                                "FROM processed_orders ORDER BY rowid DESC LIMIT 25"
                            ).fetchall()
                        ]
                    if "order_stream_state" in tables:
                        st = conn.execute("SELECT * FROM order_stream_state WHERE id = 1").fetchone()
                        if st:
                            db_state = dict(st)
                    if "order_stream_history" in tables:
                        history = [
                            dict(r)
                            for r in conn.execute(
                                "SELECT * FROM order_stream_history ORDER BY id DESC LIMIT 60"
                            ).fetchall()
                        ]
                        history.reverse()
                    if "order_stream_rejections" in tables:
                        recent_rejections = [
                            dict(r)
                            for r in conn.execute(
                                "SELECT * FROM order_stream_rejections ORDER BY id DESC LIMIT 25"
                            ).fetchall()
                        ]
            except sqlite3.Error:
                pass

        # Prefer in-process if running; otherwise use cross-process DB snapshot if recent
        if in_proc.get("running"):
            stream_info = {
                "pipeline_running": True,
                "source_connected": bool(in_proc.get("source_connected", True)),
                "status": "RUNNING",
                "events_per_second": float(in_proc.get("events_per_second", 1.0)),
                "active_fault": in_proc.get("active_fault", "none"),
                "fault_started_at": in_proc.get("fault_started_at"),
                "fault_ended_at": in_proc.get("fault_ended_at"),
                "source_label": "fault_injected_demo" if in_proc.get("active_fault", "none") != "none" else "local_synthetic_demo",
                "events_received_total": int(in_proc.get("events_received", 0)),
                "events_validated_total": int(in_proc.get("events_validated", 0)),
                "events_rejected_total": int(in_proc.get("events_rejected", 0)),
                "events_processed_total": int(in_proc.get("events_processed", 0)),
                "events_failed_total": int(in_proc.get("events_failed", 0)),
                "incidents_detected": int(in_proc.get("incidents_detected", 0)),
                "current_revenue": round(float(in_proc.get("total_revenue", 0.0)), 2),
                "processing_duration_ms": round(float(in_proc.get("last_latency_ms", 0.0)), 2),
                "last_event_timestamp": in_proc.get("last_event_timestamp"),
                "otlp_configured": bool(in_proc.get("otlp_configured", bool(config.OTEL_EXPORTER_OTLP_ENDPOINT))),
                "otlp_last_error": in_proc.get("otlp_last_error"),
                "recent_errors": in_proc.get("recent_errors") or [r["error_message"] for r in recent_rejections[:5]],
            }
        elif db_state is not None:
            is_alive = bool(db_state["running"]) and _is_recent_iso(db_state.get("updated_at"), max_age_seconds=12.0)
            stream_info = {
                "pipeline_running": is_alive,
                "source_connected": bool(db_state["source_connected"]) and is_alive,
                "status": "RUNNING" if is_alive else "STOPPED",
                "events_per_second": float(db_state["events_per_second"]) if is_alive else 0.0,
                "active_fault": db_state.get("active_fault", "none") if is_alive else "none",
                "fault_started_at": in_proc.get("fault_started_at"),
                "fault_ended_at": in_proc.get("fault_ended_at"),
                "source_label": db_state.get("source_label", "local_synthetic_demo"),
                "events_received_total": int(db_state.get("events_received", 0)),
                "events_validated_total": int(db_state.get("events_validated", 0)),
                "events_rejected_total": int(db_state.get("events_rejected", 0)),
                "events_processed_total": int(db_state.get("events_processed", 0)),
                "events_failed_total": int(db_state.get("events_failed", 0)),
                "incidents_detected": int(db_state.get("incidents_detected", 0)),
                "current_revenue": round(float(db_state.get("total_revenue", 0.0)), 2),
                "processing_duration_ms": round(float(db_state.get("last_latency_ms", 0.0)), 2),
                "last_event_timestamp": db_state.get("last_event_timestamp"),
                "otlp_configured": bool(db_state.get("otlp_configured", bool(config.OTEL_EXPORTER_OTLP_ENDPOINT))),
                "otlp_last_error": db_state.get("otlp_last_error"),
                "recent_errors": json.loads(db_state.get("recent_errors_json") or "[]")[:5],
            }
        else:
            stream_info = {
                "pipeline_running": False,
                "source_connected": False,
                "status": "STOPPED",
                "events_per_second": 0.0,
                "active_fault": "none",
                "fault_started_at": in_proc.get("fault_started_at"),
                "fault_ended_at": in_proc.get("fault_ended_at"),
                "source_label": "local_synthetic_demo",
                "events_received_total": 0,
                "events_validated_total": 0,
                "events_rejected_total": 0,
                "events_processed_total": 0,
                "events_failed_total": 0,
                "incidents_detected": 0,
                "current_revenue": 0.0,
                "processing_duration_ms": 0.0,
                "last_event_timestamp": None,
                "otlp_configured": bool(config.OTEL_EXPORTER_OTLP_ENDPOINT),
                "otlp_last_error": None,
                "recent_errors": [],
            }

        received = max(1, stream_info["events_received_total"])
        avg_latency = (
            round(sum(h["avg_latency_ms"] for h in history) / len(history), 2)
            if history
            else stream_info["processing_duration_ms"]
        )
        max_latency = (
            round(max(h["avg_latency_ms"] for h in history), 2)
            if history
            else stream_info["processing_duration_ms"]
        )

        return {
            **stream_info,
            "stream_reconnects_total": 0,
            "current_throughput_eps": stream_info["events_per_second"] if stream_info["pipeline_running"] else 0.0,
            "avg_latency_ms": avg_latency,
            "max_latency_ms": max_latency,
            "rejection_rate": round(stream_info["events_rejected_total"] / received, 4) if stream_info["events_received_total"] > 0 else 0.0,
            "failure_rate": round(stream_info["events_failed_total"] / received, 4) if stream_info["events_received_total"] > 0 else 0.0,
            "historical_orders_count": persisted_orders_count,
            "historical_total_revenue": persisted_revenue,
            "recent_orders": recent_orders,
            "recent_rejections": recent_rejections,
            "history": history,
            "orders_db_available": self.orders_db_path.exists(),
        }

    def get_unified_incidents(self) -> list[dict[str, Any]]:
        """Combine Logistics SQLite incidents with Order Pipeline signal.json & diagnosis.json."""
        incidents: list[dict[str, Any]] = []
        diagnosis_json = _read_json_safe(config.DEFAULT_DIAGNOSIS_PATH)
        signal_json = _read_json_safe(config.DEFAULT_SIGNAL_PATH)

        if self.logistics_sim.db_path.exists():
            with get_connection(self.logistics_sim.db_path) as conn:
                rows = conn.execute("SELECT * FROM incidents ORDER BY timestamp DESC LIMIT 50").fetchall()
                for r in rows:
                    inc = dict(r)
                    inc_id = inc["incident_id"]
                    ev_cnt = conn.execute(
                        "SELECT COUNT(*) FROM incident_evidence WHERE incident_id = ?", (inc_id,)
                    ).fetchone()[0]
                    rep = conn.execute(
                        "SELECT report_json FROM investigation_reports WHERE incident_id = ? ORDER BY created_at DESC LIMIT 1",
                        (inc_id,),
                    ).fetchone()
                    rep_data = json.loads(rep["report_json"]) if rep else None
                    is_diag_match = diagnosis_json and diagnosis_json.get("incident_id") == inc_id

                    confidence = None
                    verification_status = "PENDING VERIFICATION"
                    investigation_status = "NOT INVESTIGATED"
                    failure_domain = "UNKNOWN"

                    if rep_data:
                        investigation_status = "INVESTIGATED"
                        confidence = rep_data.get("confidence")
                        verification_status = "VERIFIED" if rep_data.get("validation_passed") else "PENDING VERIFICATION"
                        failure_domain = rep_data.get("failure_domain", "UNKNOWN")
                    elif is_diag_match:
                        investigation_status = "INVESTIGATED"
                        confidence = diagnosis_json["root_cause"].get("confidence")
                        verification_status = (
                            "VERIFIED"
                            if diagnosis_json.get("validation", {}).get("is_valid")
                            else "PENDING VERIFICATION"
                        )
                        failure_domain = diagnosis_json.get("classification", {}).get("failure_domain", "UNKNOWN")

                    incidents.append(
                        {
                            "incident_id": inc_id,
                            "pipeline": "logistics_network",
                            "severity": inc["severity"],
                            "status": inc["status"],
                            "failure_domain": failure_domain,
                            "anomaly_type": inc["anomaly_type"],
                            "affected_hub": inc.get("affected_hub"),
                            "first_detected_at": inc["timestamp"],
                            "latest_occurrence": inc["timestamp"],
                            "evidence_count": ev_cnt,
                            "investigation_status": investigation_status,
                            "confidence": confidence,
                            "verification_status": verification_status,
                            "report_available": bool(rep_data),
                            "description": inc["description"],
                        }
                    )

        # Include latest Order Pipeline signal.json if not already in logistics incidents
        if signal_json and signal_json.get("incident_id"):
            sig_id = signal_json["incident_id"]
            if not any(i["incident_id"] == sig_id for i in incidents):
                is_diag = diagnosis_json and diagnosis_json.get("incident_id") == sig_id
                incidents.insert(
                    0,
                    {
                        "incident_id": sig_id,
                        "pipeline": signal_json.get("pipeline", config.PIPELINE_NAME),
                        "severity": signal_json.get("severity_hint", "HIGH"),
                        "status": signal_json.get("status", "OPEN"),
                        "failure_domain": diagnosis_json.get("classification", {}).get("failure_domain", "UNKNOWN") if is_diag else "UNKNOWN",
                        "anomaly_type": signal_json.get("anomaly_type", "ANOMALY"),
                        "affected_hub": signal_json.get("affected_component", signal_json.get("stage", "—")),
                        "first_detected_at": signal_json.get("timestamp"),
                        "latest_occurrence": signal_json.get("timestamp"),
                        "evidence_count": len(signal_json.get("observations", [])),
                        "investigation_status": "INVESTIGATED" if is_diag else "NOT INVESTIGATED",
                        "confidence": diagnosis_json["root_cause"].get("confidence") if is_diag else None,
                        "verification_status": (
                            "VERIFIED"
                            if is_diag and diagnosis_json.get("validation", {}).get("is_valid")
                            else "PENDING VERIFICATION"
                        ),
                        "report_available": False,
                        "description": signal_json.get("summary") or signal_json.get("description") or "Order pipeline anomaly signal.",
                    },
                )

        return incidents

    def get_command_center_overview(self) -> dict[str, Any]:
        """Return unified Command Center overview across Order Pipeline, Logistics, Incidents, and Health."""
        order_tel = self.get_order_telemetry()
        sim_status = self.logistics_sim.get_status()
        incidents = self.get_unified_incidents()

        with get_connection(self.logistics_sim.db_path) as conn:
            log_total = conn.execute("SELECT COUNT(*) FROM shipments").fetchone()[0]
            log_active = conn.execute(
                "SELECT COUNT(*) FROM shipments WHERE shipment_status IN ('PICKED_UP','IN_TRANSIT','ARRIVED_AT_HUB','SORTING','OUT_FOR_DELIVERY')"
            ).fetchone()[0]
            log_delivered = conn.execute("SELECT COUNT(*) FROM shipments WHERE shipment_status = 'DELIVERED'").fetchone()[0]
            log_failed = conn.execute("SELECT COUNT(*) FROM shipments WHERE shipment_status IN ('DELAYED','EXCEPTION')").fetchone()[0]
            log_open_inc = conn.execute("SELECT COUNT(*) FROM incidents WHERE status = 'OPEN'").fetchone()[0]
            latest_met = conn.execute("SELECT throughput, error_rate FROM pipeline_metrics ORDER BY id DESC LIMIT 1").fetchone()

        log_running = sim_status["status"] == "RUNNING"
        ord_running = order_tel["pipeline_running"]

        open_incidents = [i for i in incidents if i["status"] == "OPEN"]
        has_active_fault = order_tel["active_fault"] != "none" or (log_running and sim_status["scenario"] != "NORMAL_OPERATIONS")

        if has_active_fault or order_tel["events_failed_total"] > 0 or len(open_incidents) > 0 and (ord_running or log_running):
            overall_health = "INCIDENT DETECTED"
        elif order_tel["otlp_last_error"] or order_tel["rejection_rate"] > 0.05:
            overall_health = "WARNING"
        elif ord_running or log_running:
            overall_health = "HEALTHY"
        else:
            overall_health = "STOPPED"

        otel_status = "UNAVAILABLE"
        if order_tel["otlp_configured"]:
            otel_status = "ERROR" if order_tel["otlp_last_error"] else "HEALTHY"

        component_health = {
            "order_streaming": {
                "status": "RUNNING" if ord_running else "STOPPED",
                "detail": f"{order_tel['current_throughput_eps']:.1f} events/s ({order_tel['source_label']})" if ord_running else "Stopped",
            },
            "logistics_simulation": {
                "status": sim_status["status"],
                "detail": f"{sim_status['scenario']} ({sim_status['current_stage']})" if log_running else sim_status["status"],
            },
            "sqlite_storage": {
                "status": "HEALTHY" if self.logistics_sim.db_path.exists() else "UNAVAILABLE",
                "detail": f"orders.db={'OK' if order_tel['orders_db_available'] else 'NONE'} | logistics.db=OK",
            },
            "otel_exporter": {
                "status": otel_status,
                "detail": order_tel["otlp_last_error"] or ("Grafana Cloud OTLP active" if order_tel["otlp_configured"] else "OTLP endpoint not configured"),
            },
            "ai_investigation": {
                "status": "HEALTHY",
                "detail": "Person 2 InvestigationAgent & Person 3 ClaimValidator ready",
            },
            "dashboard_api": {
                "status": "HEALTHY",
                "detail": f"Updated {utc_now_iso()}",
            },
        }

        return {
            "timestamp": utc_now_iso(),
            "overall_health": overall_health,
            "order_pipeline": order_tel,
            "logistics_pipeline": {
                "status": sim_status["status"],
                "scenario": sim_status["scenario"],
                "run_id": sim_status["run_id"],
                "total_shipments_historical": log_total,
                "active_shipments": log_active,
                "delivered_shipments_historical": log_delivered,
                "failed_or_delayed_historical": log_failed,
                "active_logistics_incidents": log_open_inc,
                "current_throughput": round(float(latest_met["throughput"]), 2) if (log_running and latest_met) else 0.0,
                "historical_last_throughput": round(float(latest_met["throughput"]), 2) if latest_met else 0.0,
                "error_rate": round(float(latest_met["error_rate"]), 4) if (log_running and latest_met) else 0.0,
            },
            "recent_incidents": incidents[:8],
            "component_health": component_health,
        }