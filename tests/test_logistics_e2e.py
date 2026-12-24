"""End-to-end tests for the Real-Time Logistics Incident Intelligence Platform."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.dashboard.main import create_app
from app.dashboard.services.event_bus import EventBus
from app.logistics.database import get_connection, init_logistics_db
from app.logistics.impact_analyzer import analyze_incident_impact
from app.logistics.models import generate_shipments, is_valid_transition
from app.logistics.simulator import LogisticsSimulationEngine
from app.logistics.anomaly_engine import LogisticsAnomalyEngine
from app.agent.orchestrator import InvestigationAgent
from app.reporting.json_report import generate_json_report
from app.reporting.markdown_report import generate_markdown_report


def test_shipment_generation_and_transitions() -> None:
    shipments = generate_shipments(run_id="RUN-TEST01", count=10, seed=7)
    assert len(shipments) == 10
    assert shipments[0]["shipment_status"] == "CREATED"
    assert is_valid_transition("CREATED", "PICKED_UP") is True
    assert is_valid_transition("DELIVERED", "IN_TRANSIT") is False


def test_event_bus_unique_ids_and_delivery() -> None:
    bus = EventBus()
    loop = asyncio.new_event_loop()
    try:
        sub_id, queue, _ = bus.subscribe(loop)
        e1 = bus.publish("test_event", {"seq": 1})
        e2 = bus.publish("test_event", {"seq": 2})
        assert e2.event_id > e1.event_id
        loop.run_until_complete(asyncio.sleep(0.01))
        assert queue.qsize() == 2
        bus.unsubscribe(sub_id)
    finally:
        loop.close()


def test_end_to_end_logistics_simulation_investigation_and_reporting(tmp_path: Path) -> None:
    db_path = tmp_path / "test_logistics.db"
    init_logistics_db(db_path)
    bus = EventBus()
    sim = LogisticsSimulationEngine(event_bus=bus, db_path=db_path)
    anom_engine = LogisticsAnomalyEngine(db_path=db_path)
    sim.register_hooks(anomaly_hook=anom_engine.evaluate_metric, incident_hook=anom_engine.record_incident)

    # 1. Normal run should produce 0 incidents
    sim.start(scenario="NORMAL_OPERATIONS", shipment_count=10, speed=10.0, seed=11)
    for _ in range(50):
        if sim.get_status()["status"] in ("COMPLETED", "ERROR"):
            break
        time.sleep(0.1)
    assert sim.get_status()["status"] == "COMPLETED"
    with get_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 0

    # 2. Fault run (HUB_CONGESTION) should create an incident and persist events
    fault_status = sim.start(scenario="HUB_CONGESTION", shipment_count=12, speed=10.0, seed=22)
    run_id = fault_status["run_id"]
    for _ in range(50):
        if sim.get_status()["status"] in ("COMPLETED", "ERROR"):
            break
        time.sleep(0.1)
    assert sim.get_status()["status"] == "COMPLETED"

    with get_connection(db_path) as conn:
        inc_row = conn.execute("SELECT * FROM incidents WHERE run_id = ? LIMIT 1", (run_id,)).fetchone()
        ev_count = conn.execute("SELECT COUNT(*) FROM shipment_events WHERE run_id = ?", (run_id,)).fetchone()[0]
    assert inc_row is not None
    assert ev_count > 0

    # 3. Investigate, validate, impact analysis, and generate reports
    signal = {
        "incident_id": inc_row["incident_id"],
        "run_id": run_id,
        "timestamp": inc_row["timestamp"],
        "severity_hint": inc_row["severity"],
        "anomaly_type": inc_row["anomaly_type"],
        "description": inc_row["description"],
    }
    diagnosis = InvestigationAgent().investigate(signal)
    assert diagnosis["validation"]["is_valid"] is True
    impact = analyze_incident_impact(inc_row["incident_id"], db_path=db_path)
    assert impact["affected_shipments"] > 0
    assert len(impact["what_if_scenarios"]) >= 2

    rep = generate_json_report(diagnosis, output_path=tmp_path / "rep.json", impact=impact)
    md_path = generate_markdown_report(diagnosis, output_path=tmp_path / "rep.md", report_data=rep)
    assert (tmp_path / "rep.json").exists()
    assert md_path.exists()


def test_dashboard_api_endpoints() -> None:
    app = create_app()
    client = TestClient(app)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/dashboard/overview").status_code == 200
    assert client.get("/api/shipments").status_code == 200
    assert client.get("/api/incidents").status_code == 200
    assert client.get("/api/simulation/runs").status_code == 200
