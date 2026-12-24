"""FastAPI application entry point for the Real-Time Logistics Incident Intelligence Platform.

Run with:
    python -m uvicorn app.dashboard.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.dashboard.api.routes import create_api_router
from app.dashboard.services.event_bus import EventBus
from app.dashboard.services.order_stream_manager import OrderStreamManager
from app.dashboard.services.simulation_manager import SimulationManager
from app.logistics.anomaly_engine import LogisticsAnomalyEngine
from app.logistics.simulator import LogisticsSimulationEngine

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app() -> FastAPI:
    """Build and configure the FastAPI Logistics Control Tower application."""
    app = FastAPI(
        title="Incident Intelligence Command Center",
        description="Unified Real-Time Order Streaming, Logistics Simulation, OpenTelemetry & AI Investigation Platform.",
        version="2.1.0",
        telemetry={"auto_configure": False},
    )

    event_bus = EventBus()
    legacy_sim = SimulationManager(event_bus=event_bus)
    logistics_sim = LogisticsSimulationEngine(event_bus=event_bus)
    order_manager = OrderStreamManager(event_bus=event_bus)
    anomaly_engine = LogisticsAnomalyEngine(db_path=logistics_sim.db_path)
    logistics_sim.register_hooks(
        anomaly_hook=anomaly_engine.evaluate_metric,
        incident_hook=anomaly_engine.record_incident,
    )

    app.state.event_bus = event_bus
    app.state.sim_manager = legacy_sim
    app.state.logistics_sim = logistics_sim
    app.state.order_manager = order_manager
    app.state.anomaly_engine = anomaly_engine

    app.include_router(create_api_router(event_bus, legacy_sim, logistics_sim, order_manager))

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="6" fill="#F52F78"/><text x="16" y="21" font-family="sans-serif" font-size="14" font-weight="bold" fill="#fff" text-anchor="middle">IC</text></svg>'
        return Response(content=svg, media_type="image/svg+xml")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
