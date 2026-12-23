"""FastAPI REST and Server-Sent Events (SSE) endpoints for the Monitoring Dashboard."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import config
from app.dashboard.services.event_bus import EventBus
from app.dashboard.services.simulation_manager import SimulationManager
from app.detection.baseline import load_baseline
from app.simulator.fault_injector import validate_fault_type
from app.simulator.metrics_generator import read_records_jsonl, utc_now_iso


class SimulationStartRequest(BaseModel):
    """Payload to start a normal or fault-injected simulation."""

    order_count: int = Field(default=100, ge=1, le=2000)
    fault_type: str = Field(default="none")
    stage_delay: float = Field(default=0.25, ge=0.0, le=2.0)


class FaultRequest(BaseModel):
    """Payload to inject a specific fault and start a simulation."""

    fault_type: str
    order_count: int = Field(default=100, ge=1, le=2000)
    stage_delay: float = Field(default=0.25, ge=0.0, le=2.0)


def create_api_router(event_bus: EventBus, sim_manager: SimulationManager) -> APIRouter:
    """Create FastAPI router bound to EventBus and SimulationManager."""
    router = APIRouter(prefix="/api", tags=["dashboard"])

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "timestamp": utc_now_iso(),
            "pipeline": config.PIPELINE_NAME,
            "person2_status": "PLACEHOLDER_NOT_IMPLEMENTED",
        }

    @router.get("/pipeline/status")
    def pipeline_status() -> dict[str, Any]:
        status = sim_manager.get_status()
        status["latest_detection"] = sim_manager.get_latest_detection()
        return status

    @router.get("/orders")
    def get_orders(limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
        orders = sim_manager.get_recent_orders(limit=limit)
        return {"count": len(orders), "orders": orders}

    @router.get("/metrics")
    def get_metrics(limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
        metrics_path = config.METRICS_DIR / "metrics.jsonl"
        if not metrics_path.exists():
            metrics_path = config.DEFAULT_METRICS_PATH
        records = read_records_jsonl(metrics_path)
        return {"count": len(records[-limit:]), "metrics": records[-limit:]}

    @router.get("/logs")
    def get_logs(
        limit: int = Query(default=200, ge=1, le=1000),
        level: str | None = Query(default=None),
    ) -> dict[str, Any]:
        logs_path = config.LOGS_DIR / "events.jsonl"
        if not logs_path.exists():
            logs_path = config.DEFAULT_LOGS_PATH
        records = read_records_jsonl(logs_path)
        if level:
            target = level.strip().upper()
            records = [r for r in records if str(r.get("log_level", r.get("level", ""))).upper() == target]
        return {"count": len(records[-limit:]), "logs": records[-limit:]}

    @router.get("/incidents")
    def get_incidents() -> dict[str, Any]:
        signal: dict[str, Any] | None = None
        if config.DEFAULT_SIGNAL_PATH.exists():
            signal = json.loads(config.DEFAULT_SIGNAL_PATH.read_text(encoding="utf-8"))
        return {
            "has_incident": signal is not None,
            "signal": signal,
            "latest_detection": sim_manager.get_latest_detection(),
            "person2_investigation": {
                "implemented": False,
                "owner": "Person 2",
                "note": "AI root-cause investigation belongs to Person 2 and is not yet implemented.",
            },
        }

    @router.get("/baseline")
    def get_baseline() -> dict[str, Any]:
        if not config.DEFAULT_BASELINE_PATH.exists():
            return {"available": False, "baseline": None}
        return {"available": True, "baseline": load_baseline(config.DEFAULT_BASELINE_PATH)}

    @router.post("/simulation/start")
    def start_simulation(body: SimulationStartRequest) -> dict[str, Any]:
        try:
            validate_fault_type(body.fault_type)
            status = sim_manager.start_simulation(
                order_count=body.order_count,
                fault_type=body.fault_type,
                stage_delay=body.stage_delay,
            )
            return {"started": True, "status": status}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/simulation/fault")
    def inject_fault(body: FaultRequest) -> dict[str, Any]:
        try:
            normalized = validate_fault_type(body.fault_type)
            status = sim_manager.start_simulation(
                order_count=body.order_count,
                fault_type=normalized,
                stage_delay=body.stage_delay,
            )
            return {"started": True, "fault_type": normalized, "status": status}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/simulation/stop")
    def stop_simulation() -> dict[str, Any]:
        status = sim_manager.stop_simulation()
        return {"stopping": True, "status": status}

    @router.get("/stream")
    async def stream_events(request: Request) -> StreamingResponse:
        loop = asyncio.get_running_loop()
        sub_id, queue, recent = event_bus.subscribe(loop)

        async def event_generator():
            try:
                # Initial snapshot event on connect
                init_payload = json.dumps(
                    {
                        "event_id": 0,
                        "event_type": "connected",
                        "timestamp": utc_now_iso(),
                        "data": {"status": sim_manager.get_status()},
                    }
                )
                yield f"event: connected\ndata: {init_payload}\n\n"

                for hist_event in recent:
                    yield hist_event.format_sse()

                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15.0)
                        yield event.format_sse()
                    except asyncio.TimeoutError:
                        # Keep-alive heartbeat
                        yield f": heartbeat {utc_now_iso()}\n\n"
            finally:
                event_bus.unsubscribe(sub_id)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return router
