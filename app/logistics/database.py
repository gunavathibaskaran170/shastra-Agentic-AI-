"""Normalized SQLite database schema and persistence for the Logistics Platform."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config

APPROVAL_STATUSES: tuple[str, ...] = ("PENDING_APPROVAL", "APPROVED", "REJECTED", "SENT_BACK")
APPROVAL_ACTION_TO_STATUS: dict[str, str] = {
    "APPROVE": "APPROVED",
    "REJECT": "REJECTED",
    "SEND_BACK": "SENT_BACK",
}
ALLOWED_APPROVAL_TRANSITIONS: dict[str, set[str]] = {
    "PENDING_APPROVAL": {"APPROVE", "REJECT", "SEND_BACK"},
    "SENT_BACK": {"APPROVE", "REJECT", "SEND_BACK"},
    "APPROVED": {"REJECT", "SEND_BACK"},
    "REJECTED": {"APPROVE", "SEND_BACK"},
}

LOGISTICS_DB_PATH: Path = config.RAW_DATA_DIR / "logistics.db"

SEED_HUBS: tuple[dict[str, Any], ...] = (
    {"hub_id": "HUB-MAA", "name": "Chennai Hub", "city": "Chennai", "hub_type": "ORIGIN", "lat": 13.0827, "lon": 80.2707, "capacity": 500},
    {"hub_id": "HUB-BLR-SORT", "name": "Bengaluru Sorting Facility", "city": "Bengaluru", "hub_type": "SORTING", "lat": 12.9716, "lon": 77.5946, "capacity": 350},
    {"hub_id": "HUB-BLR-DLV", "name": "Bengaluru Delivery Hub", "city": "Bengaluru", "hub_type": "DELIVERY", "lat": 13.0358, "lon": 77.5970, "capacity": 400},
    {"hub_id": "HUB-HYD", "name": "Hyderabad Hub", "city": "Hyderabad", "hub_type": "SORTING", "lat": 17.3850, "lon": 78.4867, "capacity": 420},
    {"hub_id": "HUB-BOM", "name": "Mumbai Gateway Hub", "city": "Mumbai", "hub_type": "ORIGIN", "lat": 19.0760, "lon": 72.8777, "capacity": 600},
    {"hub_id": "HUB-DEL", "name": "Delhi NCR Hub", "city": "New Delhi", "hub_type": "DELIVERY", "lat": 28.6139, "lon": 77.2090, "capacity": 550},
)

SEED_VEHICLES: tuple[dict[str, Any], ...] = (
    {"vehicle_id": "VEH-101", "vehicle_type": "LINEHAUL_TRUCK", "home_hub": "HUB-MAA", "status": "ACTIVE"},
    {"vehicle_id": "VEH-102", "vehicle_type": "LINEHAUL_TRUCK", "home_hub": "HUB-BLR-SORT", "status": "ACTIVE"},
    {"vehicle_id": "VEH-103", "vehicle_type": "DELIVERY_VAN", "home_hub": "HUB-BLR-DLV", "status": "ACTIVE"},
    {"vehicle_id": "VEH-104", "vehicle_type": "LINEHAUL_TRUCK", "home_hub": "HUB-BOM", "status": "ACTIVE"},
    {"vehicle_id": "VEH-105", "vehicle_type": "AIR_CARGO", "home_hub": "HUB-HYD", "status": "ACTIVE"},
    {"vehicle_id": "VEH-106", "vehicle_type": "DELIVERY_VAN", "home_hub": "HUB-DEL", "status": "ACTIVE"},
)

SEED_ROUTES: tuple[dict[str, Any], ...] = (
    {
        "route_id": "RTE-MAA-BLR",
        "name": "Chennai Hub -> Bengaluru Sorting Facility -> Bengaluru Delivery Hub",
        "origin_hub": "HUB-MAA",
        "destination_hub": "HUB-BLR-DLV",
        "hops_json": json.dumps(["HUB-MAA", "HUB-BLR-SORT", "HUB-BLR-DLV"]),
        "expected_hours": 12.0,
    },
    {
        "route_id": "RTE-BOM-DEL",
        "name": "Mumbai Gateway Hub -> Hyderabad Hub -> Delhi NCR Hub",
        "origin_hub": "HUB-BOM",
        "destination_hub": "HUB-DEL",
        "hops_json": json.dumps(["HUB-BOM", "HUB-HYD", "HUB-DEL"]),
        "expected_hours": 18.0,
    },
    {
        "route_id": "RTE-MAA-HYD",
        "name": "Chennai Hub -> Hyderabad Hub -> Delhi NCR Hub",
        "origin_hub": "HUB-MAA",
        "destination_hub": "HUB-DEL",
        "hops_json": json.dumps(["HUB-MAA", "HUB-HYD", "HUB-DEL"]),
        "expected_hours": 20.0,
    },
)


def get_connection(db_path: Path = LOGISTICS_DB_PATH) -> sqlite3.Connection:
    """Return a SQLite connection with foreign keys and Row factory enabled."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_logistics_db(db_path: Path = LOGISTICS_DB_PATH) -> None:
    """Initialize all 10 normalized logistics tables, indexes, and seed data."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS hubs (
                hub_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                city TEXT NOT NULL,
                hub_type TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                capacity INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vehicles (
                vehicle_id TEXT PRIMARY KEY,
                vehicle_type TEXT NOT NULL,
                home_hub TEXT NOT NULL REFERENCES hubs(hub_id),
                status TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS routes (
                route_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                origin_hub TEXT NOT NULL REFERENCES hubs(hub_id),
                destination_hub TEXT NOT NULL REFERENCES hubs(hub_id),
                hops_json TEXT NOT NULL,
                expected_hours REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS simulation_runs (
                run_id TEXT PRIMARY KEY,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                status TEXT NOT NULL,
                scenario TEXT NOT NULL,
                speed REAL NOT NULL,
                shipment_count INTEGER NOT NULL,
                generated_event_count INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS shipments (
                shipment_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES simulation_runs(run_id),
                customer_id TEXT NOT NULL,
                origin_hub TEXT NOT NULL REFERENCES hubs(hub_id),
                destination_hub TEXT NOT NULL REFERENCES hubs(hub_id),
                current_hub TEXT NOT NULL REFERENCES hubs(hub_id),
                route TEXT NOT NULL,
                vehicle_id TEXT NOT NULL REFERENCES vehicles(vehicle_id),
                shipment_created_at TEXT NOT NULL,
                expected_delivery_at TEXT NOT NULL,
                actual_delivery_at TEXT,
                shipment_status TEXT NOT NULL,
                service_level TEXT NOT NULL,
                priority TEXT NOT NULL,
                package_weight REAL NOT NULL,
                package_category TEXT NOT NULL,
                delay_minutes INTEGER NOT NULL DEFAULT 0,
                last_updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS shipment_events (
                event_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES simulation_runs(run_id),
                sequence_number INTEGER NOT NULL,
                timestamp TEXT NOT NULL,
                event_type TEXT NOT NULL,
                shipment_id TEXT REFERENCES shipments(shipment_id),
                hub_id TEXT REFERENCES hubs(hub_id),
                stage TEXT NOT NULL,
                status TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pipeline_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL REFERENCES simulation_runs(run_id),
                timestamp TEXT NOT NULL,
                stage TEXT NOT NULL,
                throughput REAL NOT NULL,
                processing_latency_ms REAL NOT NULL,
                database_latency_ms REAL NOT NULL,
                error_rate REAL NOT NULL,
                failed_events INTEGER NOT NULL,
                delayed_shipments INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS incidents (
                incident_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES simulation_runs(run_id),
                anomaly_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                status TEXT NOT NULL,
                severity TEXT NOT NULL,
                anomaly_type TEXT NOT NULL,
                affected_component TEXT NOT NULL,
                affected_hub TEXT,
                observed_value REAL NOT NULL,
                expected_value REAL NOT NULL,
                threshold REAL NOT NULL,
                description TEXT NOT NULL,
                supporting_event_ids_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS incident_evidence (
                evidence_id TEXT NOT NULL,
                incident_id TEXT NOT NULL REFERENCES incidents(incident_id),
                source_type TEXT NOT NULL,
                source_record_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                observation TEXT NOT NULL,
                relevance TEXT NOT NULL,
                retrieved INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (evidence_id, incident_id)
            );

            CREATE TABLE IF NOT EXISTS investigation_reports (
                report_id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL REFERENCES incidents(incident_id),
                created_at TEXT NOT NULL,
                failure_domain TEXT NOT NULL,
                root_cause_claim TEXT NOT NULL,
                confidence INTEGER NOT NULL,
                status TEXT NOT NULL,
                report_json TEXT NOT NULL,
                markdown_path TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_shipments_run ON shipments(run_id);
            CREATE INDEX IF NOT EXISTS idx_events_run_seq ON shipment_events(run_id, sequence_number);
            CREATE INDEX IF NOT EXISTS idx_events_shipment ON shipment_events(shipment_id);
            CREATE INDEX IF NOT EXISTS idx_events_ts ON shipment_events(timestamp);
            CREATE INDEX IF NOT EXISTS idx_metrics_run_ts ON pipeline_metrics(run_id, timestamp);
            CREATE INDEX IF NOT EXISTS idx_incidents_run_ts ON incidents(run_id, timestamp);
            """
        )

        conn.executemany(
            """
            INSERT OR IGNORE INTO hubs (hub_id, name, city, hub_type, lat, lon, capacity)
            VALUES (:hub_id, :name, :city, :hub_type, :lat, :lon, :capacity)
            """,
            SEED_HUBS,
        )
        conn.executemany(
            """
            INSERT OR IGNORE INTO vehicles (vehicle_id, vehicle_type, home_hub, status)
            VALUES (:vehicle_id, :vehicle_type, :home_hub, :status)
            """,
            SEED_VEHICLES,
        )
        conn.executemany(
            """
            INSERT OR IGNORE INTO routes (route_id, name, origin_hub, destination_hub, hops_json, expected_hours)
            VALUES (:route_id, :name, :origin_hub, :destination_hub, :hops_json, :expected_hours)
            """,
            SEED_ROUTES,
        )
        conn.commit()
    init_approval_tables(db_path)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def init_approval_tables(db_path: Path = LOGISTICS_DB_PATH) -> None:
    """Create persistent approval state and immutable audit trail tables."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS incident_approvals (
                incident_id TEXT PRIMARY KEY,
                approval_status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                reviewer TEXT,
                decision_comment TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS approval_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL,
                action TEXT NOT NULL,
                previous_status TEXT NOT NULL,
                new_status TEXT NOT NULL,
                reviewer TEXT NOT NULL,
                comment TEXT NOT NULL,
                timestamp TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_approval_audit_incident
                ON approval_audit_log(incident_id, id);
            """
        )
        conn.commit()


def get_incident_approval(
    incident_id: str,
    db_path: Path = LOGISTICS_DB_PATH,
) -> dict[str, Any]:
    """Return current approval state and immutable audit history for an incident."""
    init_approval_tables(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT incident_id, approval_status, reviewer, decision_comment, updated_at
            FROM incident_approvals
            WHERE incident_id = ?
            """,
            (incident_id,),
        ).fetchone()
        audit_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, incident_id, action, previous_status, new_status, reviewer, comment, timestamp
                FROM approval_audit_log
                WHERE incident_id = ?
                ORDER BY id DESC
                """,
                (incident_id,),
            ).fetchall()
        ]

    if row is None:
        return {
            "incident_id": incident_id,
            "approval_status": "PENDING_APPROVAL",
            "reviewer": None,
            "decision_comment": None,
            "updated_at": None,
            "audit_history": audit_rows,
            "executed": False,
            "execution_mode": "HUMAN_DECISION_ONLY",
        }

    return {
        "incident_id": row["incident_id"],
        "approval_status": row["approval_status"],
        "reviewer": row["reviewer"],
        "decision_comment": row["decision_comment"],
        "updated_at": row["updated_at"],
        "audit_history": audit_rows,
        "executed": False,
        "execution_mode": "HUMAN_DECISION_ONLY",
    }


def record_approval_decision(
    incident_id: str,
    action: str,
    reviewer: str,
    comment: str = "",
    db_path: Path = LOGISTICS_DB_PATH,
) -> dict[str, Any]:
    """Atomically validate and record a human approval decision and audit entry.

    Never executes any production remediation. Only persists decision state.
    """
    normalized_action = str(action or "").strip().upper()
    if normalized_action not in APPROVAL_ACTION_TO_STATUS:
        allowed = ", ".join(sorted(APPROVAL_ACTION_TO_STATUS))
        raise ValueError(f"Invalid action '{action}'. Must be one of: {allowed}.")

    clean_reviewer = str(reviewer or "").strip()
    if not clean_reviewer:
        raise ValueError("Reviewer name is required.")

    clean_comment = str(comment or "").strip()
    if normalized_action in {"REJECT", "SEND_BACK"} and not clean_comment:
        raise ValueError(f"A non-empty comment is required when action is {normalized_action}.")

    new_status = APPROVAL_ACTION_TO_STATUS[normalized_action]
    now_ts = _utc_now_iso()
    init_approval_tables(db_path)

    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT approval_status FROM incident_approvals WHERE incident_id = ?",
            (incident_id,),
        ).fetchone()
        previous_status = existing["approval_status"] if existing else "PENDING_APPROVAL"

        allowed_next = ALLOWED_APPROVAL_TRANSITIONS.get(previous_status, set())
        if normalized_action not in allowed_next:
            conn.rollback()
            raise ValueError(
                f"Invalid state transition: cannot apply '{normalized_action}' when status is '{previous_status}'."
            )

        conn.execute(
            """
            INSERT INTO incident_approvals (incident_id, approval_status, reviewer, decision_comment, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET
                approval_status = excluded.approval_status,
                reviewer = excluded.reviewer,
                decision_comment = excluded.decision_comment,
                updated_at = excluded.updated_at
            """,
            (incident_id, new_status, clean_reviewer, clean_comment, now_ts),
        )
        conn.execute(
            """
            INSERT INTO approval_audit_log (incident_id, action, previous_status, new_status, reviewer, comment, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (incident_id, normalized_action, previous_status, new_status, clean_reviewer, clean_comment, now_ts),
        )
        conn.commit()

    return get_incident_approval(incident_id, db_path=db_path)
