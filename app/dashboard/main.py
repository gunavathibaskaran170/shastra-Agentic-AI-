"""FastAPI application entry point for the Real-Time Logistics Incident Intelligence Platform.

Run with:
    python -m uvicorn app.dashboard.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.dashboard.api.routes import create_api_router
from app.dashboard.services.event_bus import EventBus
from app.dashboard.services.simulation_manager import SimulationManager
from app.logistics.anomaly_engine import LogisticsAnomalyEngine
from app.logistics.simulator import LogisticsSimulationEngine

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app() -> FastAPI:
    """Build and configure the FastAPI Logistics Control Tower application."""
    app = FastAPI(
        title="Real-Time Logistics Incident Intelligence Platform",
        description="End-to-end logistics simulation, anomaly detection, AI investigation, and impact analysis.",
        version="2.0.0",
    )

    event_bus = EventBus()
    legacy_sim = SimulationManager(event_bus=event_bus)
    logistics_sim = LogisticsSimulationEngine(event_bus=event_bus)
    anomaly_engine = LogisticsAnomalyEngine(db_path=logistics_sim.db_path)
    logistics_sim.register_hooks(
        anomaly_hook=anomaly_engine.evaluate_metric,
        incident_hook=anomaly_engine.record_incident,
    )

    app.state.event_bus = event_bus
    app.state.sim_manager = legacy_sim
    app.state.logistics_sim = logistics_sim
    app.state.anomaly_engine = anomaly_engine

    app.include_router(create_api_router(event_bus, legacy_sim, logistics_sim))

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
