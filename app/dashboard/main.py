"""FastAPI application entry point for the FedEx Pipeline Monitoring Dashboard.

Run with:
    uvicorn app.dashboard.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.dashboard.api.routes import create_api_router
from app.dashboard.services.event_bus import EventBus
from app.dashboard.services.simulation_manager import SimulationManager

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app() -> FastAPI:
    """Build and configure the FastAPI dashboard application."""
    app = FastAPI(
        title="FedEx Pipeline Monitoring Dashboard",
        description="Real-time observability, fault injection, and anomaly detection UI for Person 1's pipeline.",
        version="1.0.0",
    )

    event_bus = EventBus()
    sim_manager = SimulationManager(event_bus=event_bus)

    app.state.event_bus = event_bus
    app.state.sim_manager = sim_manager

    app.include_router(create_api_router(event_bus, sim_manager))

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
