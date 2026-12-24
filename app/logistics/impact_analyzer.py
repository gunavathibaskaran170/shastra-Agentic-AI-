"""Operational impact analysis and what-if recovery scenario modeling."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.logistics.database import LOGISTICS_DB_PATH, get_connection


def analyze_incident_impact(incident_id: str, db_path: Path = LOGISTICS_DB_PATH) -> dict[str, Any]:
    """Estimate operational impact and generate what-if recovery projections for an incident."""
    with get_connection(db_path) as conn:
        inc = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
        if not inc:
            raise ValueError(f"Incident '{incident_id}' not found")

        run_id = inc["run_id"]
        shipments = conn.execute("SELECT * FROM shipments WHERE run_id = ?", (run_id,)).fetchall()

    total_shipments = len(shipments)
    delayed = [s for s in shipments if s["shipment_status"] in ("DELAYED", "EXCEPTION") or s["delay_minutes"] > 0]
    sla_breaches = [s for s in shipments if s["delay_minutes"] >= 90 or s["shipment_status"] == "EXCEPTION"]
    total_delay_mins = sum(int(s["delay_minutes"]) for s in delayed)
    avg_delay = round(total_delay_mins / max(1, len(delayed)), 1) if delayed else 0.0

    affected_hubs = sorted({s["current_hub"] for s in delayed}) or ([inc["affected_hub"]] if inc["affected_hub"] else [])
    affected_routes = sorted({s["route"] for s in delayed})

    what_if_scenarios = [
        {
            "scenario_name": "Increase Affected Hub Sorting Capacity (+50%)",
            "projection_label": "ESTIMATE (Simulated Projection — Not Actual Outcome)",
            "current_affected_shipments": len(delayed),
            "projected_affected_shipments": max(0, round(len(delayed) * 0.45)),
            "current_avg_delay_minutes": avg_delay,
            "projected_avg_delay_minutes": round(avg_delay * 0.4, 1),
            "estimated_delay_reduction_pct": 60.0 if delayed else 0.0,
        },
        {
            "scenario_name": "Activate Alternate Corridor Rerouting + Backup Vehicle",
            "projection_label": "ESTIMATE (Simulated Projection — Not Actual Outcome)",
            "current_affected_shipments": len(delayed),
            "projected_affected_shipments": max(0, round(len(delayed) * 0.3)),
            "current_avg_delay_minutes": avg_delay,
            "projected_avg_delay_minutes": round(avg_delay * 0.35, 1),
            "estimated_delay_reduction_pct": 65.0 if delayed else 0.0,
        },
    ]

    return {
        "incident_id": incident_id,
        "run_id": run_id,
        "total_shipments_in_run": total_shipments,
        "affected_shipments": len(delayed),
        "at_risk_deliveries": len(delayed),
        "potential_sla_breaches": len(sla_breaches),
        "average_delay_minutes": avg_delay,
        "affected_hubs": affected_hubs,
        "affected_routes": affected_routes,
        "what_if_scenarios": what_if_scenarios,
    }
