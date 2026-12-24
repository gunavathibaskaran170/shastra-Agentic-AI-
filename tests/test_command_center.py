"""Integration tests for the Unified Incident Intelligence Command Center (Scenarios A-I)."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.dashboard.main import create_app
from app.dashboard.services.command_center_service import CommandCenterService
from app.dashboard.services.event_bus import EventBus
from app.dashboard.services.order_stream_manager import OrderStreamManager
from app.logistics.simulator import LogisticsSimulationEngine


def test_command_center_stopped_state_and_favicon(tmp_path: Path) -> None:
    app = create_app()
    client = TestClient(app)

    fav = client.get("/favicon.ico")
    assert fav.status_code == 200

    # Test isolated CommandCenterService when no external stream.py is writing to orders_db_path
    bus = EventBus()
    log_sim = LogisticsSimulationEngine(event_bus=bus, db_path=tmp_path / "logistics.db")
    ord_mgr = OrderStreamManager(event_bus=bus)
    svc = CommandCenterService(logistics_sim=log_sim, order_manager=ord_mgr, orders_db_path=tmp_path / "orders.db")
    body = svc.get_command_center_overview()
    assert body["order_pipeline"]["status"] == "STOPPED"
    assert body["order_pipeline"]["current_throughput_eps"] == 0.0
    assert body["logistics_pipeline"]["current_throughput"] == 0.0
    assert "component_health" in body
    assert body["component_health"]["dashboard_api"]["status"] == "HEALTHY"


def test_order_stream_start_fault_switch_and_stop_via_api() -> None:
    app = create_app()
    client = TestClient(app)

    start_res = client.post(
        "/api/orders/stream/start",
        json={"events_per_second": 5.0, "fault_type": "none"},
    )
    assert start_res.status_code == 200
    assert start_res.json()["started"] is True

    time.sleep(0.55)
    tel = client.get("/api/orders/telemetry").json()
    assert tel["pipeline_running"] is True
    assert tel["events_received_total"] >= 2
    assert tel["events_processed_total"] >= 1

    # Switch to invalid_input fault dynamically
    fault_res = client.post("/api/orders/stream/fault", json={"fault_type": "invalid_input"})
    assert fault_res.status_code == 200
    time.sleep(0.5)

    tel_fault = client.get("/api/orders/telemetry").json()
    assert tel_fault["active_fault"] == "invalid_input"
    assert tel_fault["events_rejected_total"] >= 1

    stop_res = client.post("/api/orders/stream/stop")
    assert stop_res.status_code == 200
    tel_stopped = client.get("/api/orders/telemetry").json()
    assert tel_stopped["pipeline_running"] is False
    assert tel_stopped["current_throughput_eps"] == 0.0


def test_command_center_incidents_endpoint() -> None:
    app = create_app()
    client = TestClient(app)
    res = client.get("/api/command-center/incidents")
    assert res.status_code == 200
    assert "incidents" in res.json()