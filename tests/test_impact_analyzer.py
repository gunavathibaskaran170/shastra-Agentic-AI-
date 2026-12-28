"""Tests for the Unified Operational Impact Analyzer (Phases 1 & 6)."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from app.impact.impact_analyzer import analyze_unified_impact
from app.logistics.database import get_connection, init_logistics_db


def test_missing_column_order_impact(tmp_path: Path) -> None:
    signal = {
        "incident_id": "INC-MISS-COL",
        "severity_hint": "CRITICAL",
        "anomaly_type": "THROUGHPUT_DROP",
        "pipeline_stage": "transform",
    }
    diagnosis = {
        "incident_id": "INC-MISS-COL",
        "classification": {"failure_domain": "SCHEMA", "severity": "CRITICAL"},
        "root_cause": {"claim": "Missing column customer_region", "status": "PROVISIONAL", "confidence": 85},
    }
    evidence = [
        {
            "evidence_id": "EV-1",
            "source_type": "metrics",
            "retrieved": True,
            "record": {"stage": "ingest", "rows_processed": 100, "failed_orders": 100},
        },
        {
            "evidence_id": "EV-2",
            "source_type": "logs",
            "retrieved": True,
            "record": {"processing_stage": "transform", "log_level": "ERROR", "message": "Column customer_region not found"},
        },
    ]

    res = analyze_unified_impact(
        "INC-MISS-COL",
        signal=signal,
        diagnosis=diagnosis,
        evidence=evidence,
        db_path=tmp_path / "no_log.db",
        orders_db_path=tmp_path / "no_ord.db",
    )
    imp = res["impact"]
    assert imp["category"] == "ORDER_PIPELINE"
    assert imp["affected_orders"]["value"] == 100
    assert imp["affected_orders"]["status"] == "CONFIRMED"
    assert "transform" in imp["affected_stages"]
    assert imp["evidence"] == ["EV-1", "EV-2"]


def test_invalid_data_order_impact(tmp_path: Path) -> None:
    signal = {"incident_id": "INC-INV-01", "severity_hint": "HIGH", "pipeline_stage": "validate"}
    diagnosis = {
        "incident_id": "INC-INV-01",
        "classification": {"failure_domain": "DATA_QUALITY", "severity": "HIGH"},
        "root_cause": {"claim": "Validation failed for negative quantities", "status": "PROVISIONAL", "confidence": 80},
    }
    evidence = [
        {
            "evidence_id": "EV-10",
            "source_type": "metrics",
            "retrieved": True,
            "record": {"stage": "validate", "rows_processed": 50, "rejected_orders": 12, "failed_orders": 0},
        }
    ]

    res = analyze_unified_impact(
        "INC-INV-01",
        signal=signal,
        diagnosis=diagnosis,
        evidence=evidence,
        db_path=tmp_path / "no_log.db",
        orders_db_path=tmp_path / "no_ord.db",
    )
    imp = res["impact"]
    assert imp["category"] == "ORDER_PIPELINE"
    assert imp["affected_orders"]["value"] == 12
    assert imp["order_pipeline_details"]["orders_rejected"] == 12


def test_pipeline_failure_impact(tmp_path: Path) -> None:
    signal = {"incident_id": "INC-PIPE-01", "severity_hint": "CRITICAL", "pipeline_stage": "store"}
    diagnosis = {
        "incident_id": "INC-PIPE-01",
        "classification": {"failure_domain": "SQL", "severity": "CRITICAL"},
        "root_cause": {"claim": "Database connection failed during store", "status": "PROVISIONAL", "confidence": 90},
    }
    evidence = [
        {
            "evidence_id": "EV-20",
            "source_type": "logs",
            "retrieved": True,
            "record": {"processing_stage": "store", "log_level": "CRITICAL", "message": "Database connection failed"},
        },
        {
            "evidence_id": "EV-21",
            "source_type": "metrics",
            "retrieved": True,
            "record": {"stage": "store", "rows_processed": 0, "failed_orders": 40},
        },
    ]

    res = analyze_unified_impact(
        "INC-PIPE-01",
        signal=signal,
        diagnosis=diagnosis,
        evidence=evidence,
        db_path=tmp_path / "no_log.db",
        orders_db_path=tmp_path / "no_ord.db",
    )
    imp = res["impact"]
    assert imp["affected_orders"]["value"] == 40
    assert imp["order_pipeline_details"]["storage_failures"] == 1
    assert "store" in imp["affected_stages"]


def test_revenue_failure_distinguishes_disruption_from_loss(tmp_path: Path) -> None:
    signal = {"incident_id": "INC-REV-01", "severity_hint": "CRITICAL", "pipeline_stage": "calculate_revenue"}
    diagnosis = {
        "incident_id": "INC-REV-01",
        "classification": {"failure_domain": "API", "severity": "CRITICAL"},
        "root_cause": {"claim": "Tax API timeout during calculate_revenue", "status": "PROVISIONAL", "confidence": 85},
    }
    evidence = [
        {
            "evidence_id": "EV-30",
            "source_type": "metrics",
            "retrieved": True,
            "record": {"stage": "calculate_revenue", "rows_processed": 0, "failed_orders": 25},
        }
    ]

    res = analyze_unified_impact(
        "INC-REV-01",
        signal=signal,
        diagnosis=diagnosis,
        evidence=evidence,
        db_path=tmp_path / "no_log.db",
        orders_db_path=tmp_path / "no_ord.db",
    )
    imp = res["impact"]
    assert imp["category"] == "REVENUE"
    assert imp["revenue_impact"]["disruption_detected"] is True
    assert imp["revenue_impact"]["value"] is None
    assert imp["revenue_impact"]["status"] == "UNKNOWN"
    assert any("Monetary revenue loss is UNKNOWN" in lim for lim in imp["limitations"])


def test_logistics_failure_impact_from_db(tmp_path: Path) -> None:
    db_path = tmp_path / "logistics.db"
    init_logistics_db(db_path)
    with get_connection(db_path) as conn:
        hub_rows = conn.execute("SELECT hub_id FROM hubs LIMIT 2").fetchall()
        origin_hub = hub_rows[0]["hub_id"]
        dest_hub = hub_rows[1]["hub_id"]
        veh_id = conn.execute("SELECT vehicle_id FROM vehicles LIMIT 1").fetchone()["vehicle_id"]
        conn.execute(
            """
            INSERT INTO simulation_runs (run_id, started_at, status, scenario, speed, shipment_count)
            VALUES ('RUN-1', '2026-01-01T00:00:00Z', 'RUNNING', 'HUB_CONGESTION', 1.0, 2)
            """
        )
        conn.execute(
            """
            INSERT INTO shipments (
                shipment_id, run_id, customer_id, origin_hub, destination_hub, current_hub,
                route, vehicle_id, shipment_created_at, expected_delivery_at, shipment_status,
                service_level, priority, package_weight, package_category, delay_minutes, last_updated_at
            ) VALUES (
                'SHP-1', 'RUN-1', 'CUST-1', ?, ?, ?,
                ?, ?, '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z',
                'DELAYED', 'EXPRESS', 'HIGH', 4.5, 'ELECTRONICS', 120, '2026-01-01T02:00:00Z'
            )
            """,
            (origin_hub, dest_hub, origin_hub, f"{origin_hub}-{dest_hub}", veh_id),
        )
        conn.execute(
            """
            INSERT INTO incidents (
                incident_id, run_id, anomaly_id, timestamp, status, severity, anomaly_type,
                affected_component, affected_hub, observed_value, expected_value, threshold,
                description, supporting_event_ids_json
            ) VALUES (
                'INC-LOG-1', 'RUN-1', 'ANOM-1', '2026-01-01T02:00:00Z', 'OPEN', 'HIGH',
                'HUB_CONGESTION', 'sorting', ?, 120.0, 15.0, 30.0, 'Hub congested', '[]'
            )
            """,
            (origin_hub,),
        )
        conn.commit()

    res = analyze_unified_impact("INC-LOG-1", db_path=db_path, orders_db_path=tmp_path / "no_ord.db")
    imp = res["impact"]
    assert imp["category"] == "LOGISTICS"
    assert imp["affected_hubs"] == [origin_hub]
    assert imp["affected_shipments"]["value"] == 1
    assert imp["affected_shipments"]["status"] == "CONFIRMED"


def test_insufficient_evidence_remains_unknown(tmp_path: Path) -> None:
    res = analyze_unified_impact(
        "INC-EMPTY",
        signal={"incident_id": "INC-EMPTY"},
        diagnosis=None,
        evidence=[],
        db_path=tmp_path / "no_log.db",
        orders_db_path=tmp_path / "no_ord.db",
    )
    imp = res["impact"]
    assert imp["affected_orders"]["value"] is None
    assert imp["affected_orders"]["status"] == "UNKNOWN"
    assert imp["revenue_impact"]["value"] is None
    assert imp["revenue_impact"]["status"] == "UNKNOWN"
    assert len(imp["limitations"]) >= 2


def test_stale_order_stream_state_does_not_overwrite_inc_int_001(tmp_path: Path) -> None:
    orders_db = tmp_path / "orders.db"
    with sqlite3.connect(orders_db) as conn:
        conn.execute(
            """
            CREATE TABLE order_stream_state (
                id INTEGER PRIMARY KEY,
                running INTEGER NOT NULL,
                active_fault TEXT,
                events_received INTEGER NOT NULL,
                events_processed INTEGER NOT NULL,
                events_failed INTEGER NOT NULL,
                events_rejected INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO order_stream_state (
                id, running, active_fault, events_received, events_processed, events_failed, events_rejected
            ) VALUES (1, 0, 'invalid_input', 6, 3, 0, 3)
            """
        )
        conn.commit()

    signal = {
        "incident_id": "INC-INT-001",
        "severity_hint": "CRITICAL",
        "anomaly_type": "THROUGHPUT_DROP",
        "pipeline_stage": "transform",
    }
    diagnosis = {
        "incident_id": "INC-INT-001",
        "classification": {"failure_domain": "SCHEMA", "severity": "CRITICAL"},
        "root_cause": {"claim": "Missing column customer_region", "status": "PROVISIONAL", "confidence": 85},
    }
    evidence = [
        {
            "evidence_id": "EV006",
            "source_type": "metrics",
            "retrieved": True,
            "record": {
                "stage": "transform",
                "rows_processed": 0,
                "total_orders_received": 100,
                "total_orders_processed": 0,
                "failed_orders": 100,
            },
        }
    ]

    res = analyze_unified_impact(
        "INC-INT-001",
        signal=signal,
        diagnosis=diagnosis,
        evidence=evidence,
        db_path=tmp_path / "no_log.db",
        orders_db_path=orders_db,
    )
    imp = res["impact"]
    assert imp["affected_orders"]["value"] == 100
    assert imp["affected_orders"]["status"] == "CONFIRMED"
    assert imp["affected_orders"]["received"] == 100
    assert imp["affected_orders"]["processed"] == 0
    assert imp["affected_orders"]["failed"] == 100
    assert imp["affected_orders"]["rejected"] is None

    # Also verify stopped stream state is ignored when evidence is empty for non-stream incidents
    res_empty = analyze_unified_impact(
        "INC-INT-001",
        signal=signal,
        diagnosis=diagnosis,
        evidence=[],
        db_path=tmp_path / "no_log.db",
        orders_db_path=orders_db,
    )
    assert res_empty["impact"]["affected_orders"]["value"] is None
    assert res_empty["impact"]["affected_orders"]["status"] == "UNKNOWN"
