"""Logistics domain models, state machine transitions, and reproducible shipment generator."""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from typing import Any

from app.logistics.database import SEED_ROUTES, SEED_VEHICLES
from app.simulator.metrics_generator import utc_now_iso

SHIPMENT_STATUSES: tuple[str, ...] = (
    "CREATED",
    "PICKED_UP",
    "IN_TRANSIT",
    "ARRIVED_AT_HUB",
    "SORTING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "DELAYED",
    "EXCEPTION",
)

VALID_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "CREATED": ("PICKED_UP", "DELAYED", "EXCEPTION"),
    "PICKED_UP": ("IN_TRANSIT", "DELAYED", "EXCEPTION"),
    "IN_TRANSIT": ("ARRIVED_AT_HUB", "DELAYED", "EXCEPTION"),
    "ARRIVED_AT_HUB": ("SORTING", "DELAYED", "EXCEPTION"),
    "SORTING": ("OUT_FOR_DELIVERY", "IN_TRANSIT", "DELAYED", "EXCEPTION"),
    "OUT_FOR_DELIVERY": ("DELIVERED", "DELAYED", "EXCEPTION"),
    "DELAYED": ("IN_TRANSIT", "SORTING", "OUT_FOR_DELIVERY", "DELIVERED", "EXCEPTION"),
    "EXCEPTION": ("SORTING", "DELAYED"),
    "DELIVERED": (),
}

SERVICE_LEVELS: tuple[str, ...] = ("PRIORITY_OVERNIGHT", "EXPRESS_SAVERS", "STANDARD_GROUND")
PRIORITIES: tuple[str, ...] = ("HIGH", "MEDIUM", "LOW")
CATEGORIES: tuple[str, ...] = ("ELECTRONICS", "PHARMA", "DOCUMENTS", "RETAIL", "AUTOMOTIVE")

SCENARIOS: tuple[str, ...] = (
    "NORMAL_OPERATIONS",
    "HUB_CONGESTION",
    "VEHICLE_BREAKDOWN",
    "API_OUTAGE",
    "DEMAND_SPIKE",
    "INVALID_SHIPMENT_DATA",
    "ROUTE_DELAY",
)


def is_valid_transition(current_status: str, next_status: str) -> bool:
    """Validate shipment status transition against business rules."""
    return next_status in VALID_TRANSITIONS.get(current_status, ())


def generate_shipments(
    run_id: str,
    count: int = 25,
    seed: int | None = 42,
    base_time: datetime | None = None,
) -> list[dict[str, Any]]:
    """Generate reproducible logistics shipment records."""
    if count < 1:
        raise ValueError("Shipment count must be at least 1")

    rng = random.Random(seed)
    start_dt = base_time or datetime.now(timezone.utc)
    shipments: list[dict[str, Any]] = []

    for idx in range(1, count + 1):
        route = rng.choice(SEED_ROUTES)
        hops = json.loads(route["hops_json"])
        vehicle = rng.choice(SEED_VEHICLES)
        created_dt = start_dt + timedelta(seconds=idx)
        expected_dt = created_dt + timedelta(hours=float(route["expected_hours"]))
        created_iso = utc_now_iso(created_dt)

        shipments.append(
            {
                "shipment_id": f"SHP-{run_id[-6:]}-{idx:04d}",
                "run_id": run_id,
                "customer_id": f"CUST-{rng.randint(1000, 9999)}",
                "origin_hub": route["origin_hub"],
                "destination_hub": route["destination_hub"],
                "current_hub": hops[0],
                "route": route["name"],
                "hops": hops,
                "hop_index": 0,
                "vehicle_id": vehicle["vehicle_id"],
                "shipment_created_at": created_iso,
                "expected_delivery_at": utc_now_iso(expected_dt),
                "actual_delivery_at": None,
                "shipment_status": "CREATED",
                "service_level": rng.choice(SERVICE_LEVELS),
                "priority": rng.choice(PRIORITIES),
                "package_weight": round(rng.uniform(0.5, 45.0), 2),
                "package_category": rng.choice(CATEGORIES),
                "delay_minutes": 0,
                "last_updated_at": created_iso,
            }
        )
    return shipments
