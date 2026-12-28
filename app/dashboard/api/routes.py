"""FastAPI REST and SSE endpoints for the Real-Time Logistics Incident Intelligence Platform."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import config
from app.agent.orchestrator import InvestigationAgent
from app.dashboard.services.command_center_service import CommandCenterService, _read_json_safe
from app.dashboard.services.event_bus import EventBus
from app.dashboard.services.order_stream_manager import OrderStreamManager
from app.dashboard.services.simulation_manager import SimulationManager
from app.detection.baseline import load_baseline
from app.impact.impact_analyzer import analyze_unified_impact
from app.investigation.evidence_collector import collect_evidence
from app.logistics.database import (
    LOGISTICS_DB_PATH,
    get_connection,
    get_incident_approval,
    record_approval_decision,
)
from app.logistics.impact_analyzer import analyze_incident_impact
from app.logistics.simulator import LogisticsSimulationEngine
from app.remediation.remediation import generate_remediation
from app.reporting.json_report import generate_json_report
from app.reporting.markdown_report import generate_markdown_report
from app.simulator.metrics_generator import read_records_jsonl, utc_now_iso


class LogisticsStartRequest(BaseModel):
    """Payload to start a continuous logistics simulation run."""

    scenario: str = Field(default="NORMAL_OPERATIONS")
    shipment_count: int = Field(default=25, ge=1, le=500)
    speed: float = Field(default=1.0, ge=0.25, le=10.0)
    seed: int = Field(default=42)
    fault_injection: str | None = Field(default=None)


class OrderStreamStartRequest(BaseModel):
    """Payload to start the continuous Order & Revenue streaming pipeline."""

    events_per_second: float = Field(default=1.0, ge=0.2, le=20.0)
    fault_type: str = Field(default="none")
    slow_delay_seconds: float = Field(default=0.65, ge=0.05, le=5.0)


class OrderFaultRequest(BaseModel):
    """Payload to switch the active fault on the running Order stream."""

    fault_type: str = Field(default="none")


class ApprovalDecisionRequest(BaseModel):
    """Payload to record a human approval decision (never auto-executes remediation)."""

    action: str = Field(...)
    reviewer: str = Field(...)
    comment: str = Field(default="")


def create_api_router(
    event_bus: EventBus,
    legacy_sim: SimulationManager,
    logistics_sim: LogisticsSimulationEngine,
    order_manager: OrderStreamManager | None = None,
) -> APIRouter:
    """Create unified FastAPI router for logistics control tower & observability."""
    resolved_order_mgr = order_manager or OrderStreamManager(event_bus=event_bus)
    command_center = CommandCenterService(logistics_sim=logistics_sim, order_manager=resolved_order_mgr)
    router = APIRouter(prefix="/api", tags=["logistics-platform"])

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "timestamp": utc_now_iso(),
            "platform": "Real-Time Logistics Incident Intelligence Platform",
            "database": str(LOGISTICS_DB_PATH.name),
        }

    @router.get("/dashboard/overview")
    def dashboard_overview() -> dict[str, Any]:
        sim_status = logistics_sim.get_status()
        with get_connection(logistics_sim.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM shipments").fetchone()[0]
            in_transit = conn.execute(
                "SELECT COUNT(*) FROM shipments WHERE shipment_status IN ('PICKED_UP','IN_TRANSIT','ARRIVED_AT_HUB','SORTING','OUT_FOR_DELIVERY')"
            ).fetchone()[0]
            delivered = conn.execute("SELECT COUNT(*) FROM shipments WHERE shipment_status = 'DELIVERED'").fetchone()[0]
            delayed = conn.execute("SELECT COUNT(*) FROM shipments WHERE shipment_status = 'DELAYED'").fetchone()[0]
            at_risk = conn.execute("SELECT COUNT(*) FROM shipments WHERE shipment_status IN ('DELAYED','EXCEPTION')").fetchone()[0]
            active_inc = conn.execute("SELECT COUNT(*) FROM incidents WHERE status = 'OPEN'").fetchone()[0]
            latest_met = conn.execute("SELECT throughput, error_rate FROM pipeline_metrics ORDER BY id DESC LIMIT 1").fetchone()
            hubs = [dict(r) for r in conn.execute("SELECT * FROM hubs").fetchall()]
            routes = [dict(r) for r in conn.execute("SELECT * FROM routes").fetchall()]

        is_running = sim_status["status"] == "RUNNING"
        return {
            "total_shipments": total,
            "in_transit": in_transit,
            "delivered": delivered,
            "delayed": delayed,
            "at_risk": at_risk,
            "active_incidents": active_inc,
            "simulation_status": sim_status["status"],
            "scenario": sim_status["scenario"],
            "run_id": sim_status["run_id"],
            "throughput": latest_met["throughput"] if (is_running and latest_met) else 0.0,
            "historical_last_throughput": latest_met["throughput"] if latest_met else 0.0,
            "error_rate": latest_met["error_rate"] if (is_running and latest_met) else 0.0,
            "hubs": hubs,
            "routes": routes,
        }

    @router.get("/shipments")
    def list_shipments(
        run_id: str | None = Query(default=None),
        status: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        query = "SELECT * FROM shipments WHERE 1=1"
        params: list[Any] = []
        if run_id:
            query += " AND run_id = ?"
            params.append(run_id)
        if status and status != "ALL":
            query += " AND shipment_status = ?"
            params.append(status)
        query += " ORDER BY shipment_created_at DESC LIMIT ?"
        params.append(limit)
        with get_connection(logistics_sim.db_path) as conn:
            rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        return {"count": len(rows), "shipments": rows}

    @router.get("/shipments/{shipment_id}")
    def get_shipment_detail(shipment_id: str) -> dict[str, Any]:
        with get_connection(logistics_sim.db_path) as conn:
            shp = conn.execute("SELECT * FROM shipments WHERE shipment_id = ?", (shipment_id,)).fetchone()
            if not shp:
                raise HTTPException(status_code=404, detail=f"Shipment {shipment_id} not found")
            events = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM shipment_events WHERE shipment_id = ? ORDER BY sequence_number ASC",
                    (shipment_id,),
                ).fetchall()
            ]
        return {"shipment": dict(shp), "events": events}

    @router.get("/simulation/status")
    def simulation_status() -> dict[str, Any]:
        return logistics_sim.get_status()

    @router.get("/simulation/runs")
    def simulation_runs(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
        with get_connection(logistics_sim.db_path) as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM simulation_runs ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            ]
        return {"count": len(rows), "runs": rows}

    @router.post("/simulation/start")
    def simulation_start(body: LogisticsStartRequest) -> dict[str, Any]:
        try:
            status = logistics_sim.start(
                scenario=body.scenario,
                shipment_count=body.shipment_count,
                speed=body.speed,
                seed=body.seed,
                fault_injection=body.fault_injection,
            )
            return {"started": True, "status": status}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/simulation/pause")
    def simulation_pause() -> dict[str, Any]:
        return {"paused": True, "status": logistics_sim.pause()}

    @router.post("/simulation/resume")
    def simulation_resume() -> dict[str, Any]:
        return {"resumed": True, "status": logistics_sim.resume()}

    @router.post("/simulation/stop")
    def simulation_stop() -> dict[str, Any]:
        return {"stopping": True, "status": logistics_sim.stop()}

    @router.get("/events")
    def get_events(
        run_id: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        with get_connection(logistics_sim.db_path) as conn:
            if run_id:
                rows = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM shipment_events WHERE run_id = ? ORDER BY sequence_number DESC LIMIT ?",
                        (run_id, limit),
                    ).fetchall()
                ]
            else:
                rows = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM shipment_events ORDER BY timestamp DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                ]
        return {"count": len(rows), "events": rows}

    @router.get("/metrics")
    def get_metrics(limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
        with get_connection(logistics_sim.db_path) as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM pipeline_metrics ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            ]
        rows.reverse()
        return {"count": len(rows), "metrics": rows}

    @router.get("/logs")
    def get_logs(
        limit: int = Query(default=150, ge=1, le=1000),
        level: str | None = Query(default=None),
    ) -> dict[str, Any]:
        logs_path = config.LOGS_DIR / "events.jsonl"
        if not logs_path.exists():
            logs_path = config.DEFAULT_LOGS_PATH
        records = read_records_jsonl(logs_path)
        if level and level != "ALL":
            target = level.strip().upper()
            records = [r for r in records if str(r.get("log_level", r.get("level", ""))).upper() == target]
        return {"count": len(records[-limit:]), "logs": records[-limit:]}

    @router.get("/incidents")
    def list_incidents(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        with get_connection(logistics_sim.db_path) as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM incidents ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            ]
        return {"count": len(rows), "incidents": rows}

    @router.get("/incidents/{incident_id}")
    def get_incident_detail(incident_id: str) -> dict[str, Any]:
        with get_connection(logistics_sim.db_path) as conn:
            inc = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            if not inc:
                raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
            evidence = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM incident_evidence WHERE incident_id = ? ORDER BY evidence_id ASC",
                    (incident_id,),
                ).fetchall()
            ]
            rep = conn.execute(
                "SELECT * FROM investigation_reports WHERE incident_id = ? ORDER BY created_at DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
        impact = analyze_incident_impact(incident_id, logistics_sim.db_path)
        return {
            "incident": dict(inc),
            "evidence": evidence,
            "report": json.loads(rep["report_json"]) if rep else None,
            "impact": impact,
        }

    @router.post("/incidents/{incident_id}/investigate")
    def investigate_incident(incident_id: str) -> dict[str, Any]:
        with get_connection(logistics_sim.db_path) as conn:
            inc = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            if not inc:
                raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
            inc_dict = dict(inc)

        signal = {
            "incident_id": inc_dict["incident_id"],
            "run_id": inc_dict["run_id"],
            "timestamp": inc_dict["timestamp"],
            "severity_hint": inc_dict["severity"],
            "anomaly_type": inc_dict["anomaly_type"],
            "pipeline_stage": inc_dict["affected_component"],
            "affected_hub": inc_dict["affected_hub"],
            "description": inc_dict["description"],
        }
        agent = InvestigationAgent()
        diagnosis = agent.investigate(signal)
        evidence = collect_evidence(signal)
        impact = analyze_incident_impact(incident_id, logistics_sim.db_path)
        report = generate_json_report(diagnosis, evidence=evidence, impact=impact)
        md_path = generate_markdown_report(diagnosis, report_data=report)
        event_bus.publish("investigation_completed", {"incident_id": incident_id, "report": report})
        return {"diagnosis": diagnosis, "report": report, "impact": impact, "markdown_path": str(md_path)}

    @router.get("/reports/{incident_id}")
    def get_report(incident_id: str) -> dict[str, Any]:
        with get_connection(logistics_sim.db_path) as conn:
            rep = conn.execute(
                "SELECT * FROM investigation_reports WHERE incident_id = ? ORDER BY created_at DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
            if not rep:
                raise HTTPException(status_code=404, detail=f"Report for {incident_id} not found. Run investigate first.")
        return {"report": json.loads(rep["report_json"]), "markdown_path": rep["markdown_path"]}

    def _resolve_incident_context(incident_id: str) -> dict[str, Any]:
        if not isinstance(incident_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", incident_id):
            raise HTTPException(status_code=400, detail="Invalid incident_id format.")

        inc_dict: dict[str, Any] | None = None
        rep_data: dict[str, Any] | None = None
        if logistics_sim.db_path.exists():
            with get_connection(logistics_sim.db_path) as conn:
                inc = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
                if inc:
                    inc_dict = dict(inc)
                rep = conn.execute(
                    "SELECT report_json FROM investigation_reports WHERE incident_id = ? ORDER BY created_at DESC LIMIT 1",
                    (incident_id,),
                ).fetchone()
                if rep:
                    rep_data = json.loads(rep["report_json"])

        signal = _read_json_safe(config.DEFAULT_SIGNAL_PATH)
        sig_match = signal if (signal and signal.get("incident_id") == incident_id) else None

        diag_raw = _read_json_safe(config.DEFAULT_DIAGNOSIS_PATH)
        diagnosis = diag_raw if (diag_raw and diag_raw.get("incident_id") == incident_id) else None
        if diagnosis is None and rep_data is not None:
            diagnosis = {
                "incident_id": incident_id,
                "classification": rep_data.get("classification", {}),
                "root_cause": rep_data.get("root_cause", {}),
                "hypotheses": rep_data.get("hypotheses", []),
                "timeline": rep_data.get("timeline", []),
                "missing_information": rep_data.get("missing_information", []),
                "validation": rep_data.get("validation", {}),
            }

        if inc_dict is None and sig_match is None and diagnosis is None:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found.")

        resolved_signal = sig_match
        if resolved_signal is None and inc_dict is not None:
            resolved_signal = {
                "incident_id": inc_dict["incident_id"],
                "run_id": inc_dict["run_id"],
                "timestamp": inc_dict["timestamp"],
                "severity_hint": inc_dict["severity"],
                "anomaly_type": inc_dict["anomaly_type"],
                "pipeline_stage": inc_dict["affected_component"],
                "affected_hub": inc_dict["affected_hub"],
                "description": inc_dict["description"],
            }

        evidence: list[dict[str, Any]] = []
        if (sig_match is not None or diag_raw is not None) and config.DEFAULT_EVIDENCE_PATH.exists():
            try:
                parsed_ev = json.loads(config.DEFAULT_EVIDENCE_PATH.read_text(encoding="utf-8"))
                if isinstance(parsed_ev, list):
                    evidence = parsed_ev
            except Exception:
                evidence = []
        if not evidence and resolved_signal is not None:
            try:
                evidence = collect_evidence(resolved_signal)
            except Exception:
                evidence = []

        return {
            "incident_id": incident_id,
            "incident": inc_dict,
            "signal": resolved_signal,
            "diagnosis": diagnosis,
            "evidence": evidence,
        }

    @router.get("/incidents/{incident_id}/impact")
    def get_incident_impact(incident_id: str) -> dict[str, Any]:
        ctx = _resolve_incident_context(incident_id)
        result = analyze_unified_impact(
            incident_id=incident_id,
            signal=ctx["signal"],
            diagnosis=ctx["diagnosis"],
            evidence=ctx["evidence"],
            db_path=logistics_sim.db_path,
            orders_db_path=command_center.orders_db_path,
        )
        return {
            **result,
            "overview": {
                "incident_id": incident_id,
                "category": result["impact"]["category"],
                "severity": result["impact"]["severity"],
                "status": (ctx["incident"] or {}).get("status") or (ctx["signal"] or {}).get("status") or "OPEN",
                "root_cause": ((ctx["diagnosis"] or {}).get("root_cause") or {}).get("claim"),
                "confidence": ((ctx["diagnosis"] or {}).get("root_cause") or {}).get("confidence"),
                "failed_stage": (result["impact"].get("affected_stages") or [None])[0],
                "diagnosis_available": ctx["diagnosis"] is not None,
            },
        }

    @router.post("/incidents/{incident_id}/analyze-impact")
    def analyze_incident_impact_endpoint(incident_id: str) -> dict[str, Any]:
        payload = get_incident_impact(incident_id)
        event_bus.publish("impact_analyzed", {"incident_id": incident_id, "impact": payload["impact"]})
        return payload

    @router.get("/incidents/{incident_id}/remediation")
    def get_incident_remediation(incident_id: str) -> dict[str, Any]:
        ctx = _resolve_incident_context(incident_id)
        impact_res = analyze_unified_impact(
            incident_id=incident_id,
            signal=ctx["signal"],
            diagnosis=ctx["diagnosis"],
            evidence=ctx["evidence"],
            db_path=logistics_sim.db_path,
            orders_db_path=command_center.orders_db_path,
        )
        diag = ctx["diagnosis"]
        confidence = ((diag or {}).get("root_cause") or {}).get("confidence")
        rem_res = generate_remediation(
            signal=ctx["signal"],
            diagnosis=diag,
            evidence=ctx["evidence"],
            confidence=confidence,
            impact=impact_res,
        )
        return {
            "overview": {
                "incident_id": incident_id,
                "category": impact_res["impact"]["category"],
                "severity": impact_res["impact"]["severity"],
                "status": (ctx["incident"] or {}).get("status") or (ctx["signal"] or {}).get("status") or "OPEN",
                "root_cause": ((diag or {}).get("root_cause") or {}).get("claim") or "Diagnosis not yet run.",
                "confidence": confidence,
                "failed_stage": (impact_res["impact"].get("affected_stages") or [None])[0],
                "diagnosis_available": diag is not None,
            },
            **impact_res,
            **rem_res,
        }

    @router.get("/incidents/{incident_id}/approval")
    def get_approval_status(incident_id: str) -> dict[str, Any]:
        """Return current human approval status and immutable audit trail for an incident."""
        _resolve_incident_context(incident_id)
        return get_incident_approval(incident_id, db_path=logistics_sim.db_path)

    @router.post("/incidents/{incident_id}/approval")
    def submit_approval_decision(incident_id: str, body: ApprovalDecisionRequest) -> dict[str, Any]:
        """Record a human APPROVE / REJECT / SEND_BACK decision without executing remediation."""
        _resolve_incident_context(incident_id)
        try:
            result = record_approval_decision(
                incident_id=incident_id,
                action=body.action,
                reviewer=body.reviewer,
                comment=body.comment,
                db_path=logistics_sim.db_path,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        event_bus.publish(
            "approval_updated",
            {
                "incident_id": incident_id,
                "approval_status": result["approval_status"],
                "reviewer": result["reviewer"],
                "updated_at": result["updated_at"],
                "executed": False,
                "execution_mode": "HUMAN_DECISION_ONLY",
            },
        )
        return result

    # Backward-compatible endpoints
    @router.get("/pipeline/status")
    def legacy_pipeline_status() -> dict[str, Any]:
        return legacy_sim.get_status()

    @router.get("/orders")
    def legacy_orders(limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
        orders = legacy_sim.get_recent_orders(limit=limit)
        return {"count": len(orders), "orders": orders}

    @router.get("/baseline")
    def get_baseline() -> dict[str, Any]:
        if not config.DEFAULT_BASELINE_PATH.exists():
            return {"available": False, "baseline": None}
        return {"available": True, "baseline": load_baseline(config.DEFAULT_BASELINE_PATH)}

    @router.get("/command-center/overview")
    def command_center_overview() -> dict[str, Any]:
        """Unified Command Center overview across Order Streaming, Logistics, Incidents, and Component Health."""
        return command_center.get_command_center_overview()

    @router.get("/orders/telemetry")
    def order_pipeline_telemetry() -> dict[str, Any]:
        """Live Order Streaming telemetry, revenue, rejections, and bounded history."""
        return command_center.get_order_telemetry()

    @router.post("/orders/stream/start")
    def order_stream_start(body: OrderStreamStartRequest) -> dict[str, Any]:
        """Start the continuous Order & Revenue streaming pipeline in background."""
        try:
            status = resolved_order_mgr.start(
                events_per_second=body.events_per_second,
                fault_type=body.fault_type,
                slow_delay_seconds=body.slow_delay_seconds,
            )
            return {"started": True, "status": status}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/orders/stream/stop")
    def order_stream_stop() -> dict[str, Any]:
        """Gracefully stop the in-process Order streaming pipeline."""
        return {"stopped": True, "status": resolved_order_mgr.stop()}

    @router.post("/orders/stream/fault")
    def order_stream_fault(body: OrderFaultRequest) -> dict[str, Any]:
        """Switch the active controlled fault on the Order streaming pipeline."""
        try:
            return {"updated": True, "status": resolved_order_mgr.set_fault(body.fault_type)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/command-center/incidents")
    def command_center_incidents() -> dict[str, Any]:
        """Unified incident list combining Logistics incidents and Order Pipeline signal.json."""
        items = command_center.get_unified_incidents()
        return {"count": len(items), "incidents": items}

    @router.post("/command-center/incidents/{incident_id}/investigate")
    def investigate_unified_incident(incident_id: str) -> dict[str, Any]:
        """Run Person 2 InvestigationAgent & Person 3 reporting on either a Logistics or Order incident."""
        with get_connection(logistics_sim.db_path) as conn:
            inc = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
        if inc:
            return investigate_incident(incident_id)

        signal = _read_json_safe(config.DEFAULT_SIGNAL_PATH)
        if signal and signal.get("incident_id") == incident_id:
            agent = InvestigationAgent()
            diagnosis = agent.investigate(signal)
            evidence = collect_evidence(signal)
            report = generate_json_report(diagnosis, evidence=evidence)
            md_path = generate_markdown_report(diagnosis, report_data=report)
            event_bus.publish("investigation_completed", {"incident_id": incident_id, "report": report})
            return {"diagnosis": diagnosis, "report": report, "impact": None, "markdown_path": str(md_path)}

        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")

    @router.get("/stream")
    async def stream_events(request: Request, run_id: str | None = Query(default=None)) -> StreamingResponse:
        loop = asyncio.get_running_loop()
        sub_id, queue, recent = event_bus.subscribe(loop)

        async def event_generator():
            try:
                init_payload = json.dumps(
                    {
                        "event_id": 0,
                        "event_type": "connected",
                        "timestamp": utc_now_iso(),
                        "data": {"status": logistics_sim.get_status()},
                    }
                )
                yield f"event: connected\ndata: {init_payload}\n\n"

                for hist_event in recent:
                    if run_id and hist_event.data.get("run_id") not in (None, run_id):
                        continue
                    yield hist_event.format_sse()

                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15.0)
                        if run_id and event.data.get("run_id") not in (None, run_id):
                            continue
                        yield event.format_sse()
                    except asyncio.TimeoutError:
                        yield f": heartbeat {utc_now_iso()}\n\n"
            finally:
                event_bus.unsubscribe(sub_id)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
        )

    return router
