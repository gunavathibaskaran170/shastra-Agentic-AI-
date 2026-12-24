"""Continuous logistics scenario simulation engine with pause/resume/speed/stop."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import config
from app.dashboard.services.event_bus import EventBus
from app.logistics.database import LOGISTICS_DB_PATH, get_connection, init_logistics_db
from app.logistics.models import SCENARIOS, generate_shipments, is_valid_transition
from app.simulator.metrics_generator import utc_now_iso, write_records_jsonl


class LogisticsSimulationEngine:
    """Continuous progressive logistics simulation engine backed by SQLite + EventBus."""

    def __init__(self, event_bus: EventBus, db_path: Path = LOGISTICS_DB_PATH) -> None:
        self.event_bus = event_bus
        self.db_path = db_path
        init_logistics_db(self.db_path)

        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = not paused
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None

        self._state: dict[str, Any] = {
            "run_id": None,
            "status": "IDLE",
            "scenario": "NORMAL_OPERATIONS",
            "speed": 1.0,
            "shipment_count": 25,
            "generated_event_count": 0,
            "started_at": None,
            "ended_at": None,
            "active_fault": None,
            "current_stage": "IDLE",
            "stages": {
                "INGESTION": {"status": "IDLE", "events": 0, "failures": 0, "latency_ms": 0.0},
                "VALIDATION": {"status": "IDLE", "events": 0, "failures": 0, "latency_ms": 0.0},
                "TRANSFORMATION": {"status": "IDLE", "events": 0, "failures": 0, "latency_ms": 0.0},
                "PROCESSING": {"status": "IDLE", "events": 0, "failures": 0, "latency_ms": 0.0},
                "STORAGE": {"status": "IDLE", "events": 0, "failures": 0, "latency_ms": 0.0},
            },
        }
        self._anomaly_hook: Any = None
        self._incident_hook: Any = None

    def register_hooks(self, anomaly_hook: Any = None, incident_hook: Any = None) -> None:
        """Attach anomaly detection and incident creation callbacks."""
        self._anomaly_hook = anomaly_hook
        self._incident_hook = incident_hook

    def get_status(self) -> dict[str, Any]:
        with self._state_lock:
            return json.loads(json.dumps(self._state))

    def start(
        self,
        scenario: str = "NORMAL_OPERATIONS",
        shipment_count: int = 25,
        speed: float = 1.0,
        seed: int = 42,
        fault_injection: str | None = None,
    ) -> dict[str, Any]:
        """Start a new continuous simulation run."""
        if scenario not in SCENARIOS:
            raise ValueError(f"Unsupported scenario '{scenario}'. Must be one of {SCENARIOS}")
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError("A simulation is already active. Pause, stop, or wait for completion.")

        run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
        started_at = utc_now_iso()
        self._stop_event.clear()
        self._pause_event.set()

        with self._state_lock:
            self._state.update(
                {
                    "run_id": run_id,
                    "status": "RUNNING",
                    "scenario": scenario,
                    "speed": float(speed),
                    "shipment_count": int(shipment_count),
                    "generated_event_count": 0,
                    "started_at": started_at,
                    "ended_at": None,
                    "active_fault": fault_injection or (None if scenario == "NORMAL_OPERATIONS" else scenario),
                    "current_stage": "INGESTION",
                }
            )
            for stg in self._state["stages"].values():
                stg.update({"status": "PENDING", "events": 0, "failures": 0, "latency_ms": 0.0})

        with get_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO simulation_runs (run_id, started_at, status, scenario, speed, shipment_count, generated_event_count)
                VALUES (?, ?, 'RUNNING', ?, ?, ?, 0)
                """,
                (run_id, started_at, scenario, float(speed), int(shipment_count)),
            )
            conn.commit()

        self.event_bus.publish("simulation_started", self.get_status())
        self._worker = threading.Thread(
            target=self._run_loop,
            args=(run_id, scenario, int(shipment_count), float(speed), seed, fault_injection),
            daemon=True,
        )
        self._worker.start()
        return self.get_status()

    def pause(self) -> dict[str, Any]:
        self._pause_event.clear()
        with self._state_lock:
            if self._state["status"] == "RUNNING":
                self._state["status"] = "PAUSED"
        self.event_bus.publish("simulation_paused", self.get_status())
        return self.get_status()

    def resume(self) -> dict[str, Any]:
        self._pause_event.set()
        with self._state_lock:
            if self._state["status"] == "PAUSED":
                self._state["status"] = "RUNNING"
        self.event_bus.publish("simulation_resumed", self.get_status())
        return self.get_status()

    def stop(self) -> dict[str, Any]:
        self._stop_event.set()
        self._pause_event.set()
        with self._state_lock:
            if self._state["status"] in ("RUNNING", "PAUSED"):
                self._state["status"] = "STOPPING"
        self.event_bus.publish("simulation_stopping", self.get_status())
        return self.get_status()

    def set_speed(self, speed: float) -> dict[str, Any]:
        with self._state_lock:
            self._state["speed"] = max(0.25, min(10.0, float(speed)))
        return self.get_status()

    def _emit_event(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        seq: int,
        event_type: str,
        stage: str,
        status: str,
        payload: dict[str, Any],
        shipment_id: str | None = None,
        hub_id: str | None = None,
    ) -> dict[str, Any]:
        ts = utc_now_iso()
        event_id = f"EVT-{run_id[-6:]}-{seq:05d}"
        conn.execute(
            """
            INSERT OR IGNORE INTO shipment_events
            (event_id, run_id, sequence_number, timestamp, event_type, shipment_id, hub_id, stage, status, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (event_id, run_id, seq, ts, event_type, shipment_id, hub_id, stage, status, json.dumps(payload)),
        )
        record = {
            "event_id": event_id,
            "run_id": run_id,
            "sequence_number": seq,
            "timestamp": ts,
            "event_type": event_type,
            "shipment_id": shipment_id,
            "hub_id": hub_id,
            "stage": stage,
            "status": status,
            "payload": payload,
        }
        write_records_jsonl(config.LOGS_DIR / "events.jsonl", [
            {
                "event_id": event_id,
                "timestamp": ts,
                "pipeline_name": "logistics_network",
                "processing_stage": stage,
                "event_type": event_type,
                "log_level": "ERROR" if status in ("FAILED", "EXCEPTION") else ("WARNING" if status == "DELAYED" else "INFO"),
                "description": payload.get("message", event_type),
                "service": f"logistics-{stage.lower()}",
                "level": "ERROR" if status in ("FAILED", "EXCEPTION") else ("WARNING" if status == "DELAYED" else "INFO"),
                "message": payload.get("message", event_type),
                "run_id": run_id,
                "shipment_id": shipment_id,
                "hub_id": hub_id,
            }
        ], append=True)
        self.event_bus.publish("shipment_event", record)
        return record

    def _run_loop(
        self,
        run_id: str,
        scenario: str,
        shipment_count: int,
        speed: float,
        seed: int,
        fault_injection: str | None,
    ) -> None:
        seq = 0
        final_status = "COMPLETED"
        try:
            active_scenario = fault_injection or scenario
            effective_count = int(shipment_count * 1.5) if active_scenario == "DEMAND_SPIKE" else shipment_count
            shipments = generate_shipments(run_id=run_id, count=effective_count, seed=seed)

            with get_connection(self.db_path) as conn:
                for s in shipments:
                    conn.execute(
                        """
                        INSERT INTO shipments (
                            shipment_id, run_id, customer_id, origin_hub, destination_hub,
                            current_hub, route, vehicle_id, shipment_created_at, expected_delivery_at,
                            actual_delivery_at, shipment_status, service_level, priority,
                            package_weight, package_category, delay_minutes, last_updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            s["shipment_id"], run_id, s["customer_id"], s["origin_hub"], s["destination_hub"],
                            s["current_hub"], s["route"], s["vehicle_id"], s["shipment_created_at"], s["expected_delivery_at"],
                            None, s["shipment_status"], s["service_level"], s["priority"],
                            s["package_weight"], s["package_category"], 0, s["last_updated_at"],
                        ),
                    )
                conn.commit()

            # Progressive lifecycle ticks
            lifecycle_steps = (
                ("PICKED_UP", "INGESTION"),
                ("IN_TRANSIT", "VALIDATION"),
                ("ARRIVED_AT_HUB", "TRANSFORMATION"),
                ("SORTING", "PROCESSING"),
                ("OUT_FOR_DELIVERY", "PROCESSING"),
                ("DELIVERED", "STORAGE"),
            )

            for step_idx, (target_status, stage) in enumerate(lifecycle_steps):
                self._pause_event.wait()
                if self._stop_event.is_set():
                    final_status = "STOPPED"
                    break

                tick_start = time.perf_counter()
                failures = 0
                delayed = 0

                with self._state_lock:
                    self._state["current_stage"] = stage
                    self._state["stages"][stage]["status"] = "RUNNING"

                with get_connection(self.db_path) as conn:
                    for idx, shp in enumerate(shipments):
                        if self._stop_event.is_set():
                            break
                        cur = shp["shipment_status"]
                        if cur == "DELIVERED":
                            continue

                        next_st = target_status
                        delay_add = 0
                        msg = f"Shipment {shp['shipment_id']} transitioned {cur} -> {next_st}"

                        if active_scenario == "HUB_CONGESTION" and stage in ("TRANSFORMATION", "PROCESSING") and idx % 2 == 0:
                            next_st = "DELAYED"
                            delay_add = 95
                            delayed += 1
                            msg = f"Hub congestion at HUB-BLR-SORT delayed {shp['shipment_id']} (+95m)"
                        elif active_scenario == "VEHICLE_BREAKDOWN" and shp["vehicle_id"] == "VEH-101" and step_idx >= 1:
                            next_st = "DELAYED"
                            delay_add = 140
                            delayed += 1
                            msg = f"Vehicle VEH-101 breakdown impacted {shp['shipment_id']} (+140m)"
                        elif active_scenario == "API_OUTAGE" and stage == "VALIDATION":
                            next_st = "EXCEPTION"
                            failures += 1
                            msg = f"External customs/routing API timeout (HTTP 504) for {shp['shipment_id']}"
                        elif active_scenario == "INVALID_SHIPMENT_DATA" and stage == "VALIDATION" and idx % 3 == 0:
                            next_st = "EXCEPTION"
                            failures += 1
                            msg = f"Invalid shipment weight/hub payload for {shp['shipment_id']}"
                        elif active_scenario == "ROUTE_DELAY" and step_idx >= 2:
                            next_st = "DELAYED"
                            delay_add = 65
                            delayed += 1
                            msg = f"Route weather delay on {shp['route']} for {shp['shipment_id']}"

                        if is_valid_transition(cur, next_st):
                            shp["shipment_status"] = next_st
                            shp["delay_minutes"] += delay_add
                            hops = shp["hops"]
                            if next_st in ("ARRIVED_AT_HUB", "SORTING") and len(hops) > 1:
                                shp["current_hub"] = hops[min(1, len(hops) - 1)]
                            elif next_st in ("OUT_FOR_DELIVERY", "DELIVERED"):
                                shp["current_hub"] = hops[-1]
                            now_ts = utc_now_iso()
                            actual_dlv = now_ts if next_st == "DELIVERED" else None
                            conn.execute(
                                """
                                UPDATE shipments
                                SET shipment_status = ?, current_hub = ?, delay_minutes = ?,
                                    actual_delivery_at = COALESCE(?, actual_delivery_at), last_updated_at = ?
                                WHERE shipment_id = ?
                                """,
                                (next_st, shp["current_hub"], shp["delay_minutes"], actual_dlv, now_ts, shp["shipment_id"]),
                            )
                            seq += 1
                            self._emit_event(
                                conn,
                                run_id,
                                seq,
                                event_type=f"SHIPMENT_{next_st}",
                                stage=stage,
                                status=next_st,
                                payload={"message": msg, "delay_minutes": shp["delay_minutes"], "vehicle_id": shp["vehicle_id"]},
                                shipment_id=shp["shipment_id"],
                                hub_id=shp["current_hub"],
                            )

                    tick_ms = (time.perf_counter() - tick_start) * 1000.0
                    per_shipment_db_ms = round(tick_ms / max(1, len(shipments)), 2)
                    if active_scenario == "HUB_CONGESTION":
                        base_latency = 980.0
                        db_latency = round(per_shipment_db_ms + 18.0, 2)
                    elif active_scenario == "DEMAND_SPIKE":
                        base_latency = 640.0
                        db_latency = round(per_shipment_db_ms + 14.0, 2)
                    else:
                        base_latency = 35.0
                        db_latency = per_shipment_db_ms
                    proc_latency = round(base_latency + db_latency, 2)
                    err_rate = round(failures / max(1, len(shipments)), 4)
                    throughput = round(len(shipments) / max(0.1, proc_latency / 1000.0), 2)
                    ts_now = utc_now_iso()

                    conn.execute(
                        """
                        INSERT INTO pipeline_metrics
                        (run_id, timestamp, stage, throughput, processing_latency_ms, database_latency_ms, error_rate, failed_events, delayed_shipments)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (run_id, ts_now, stage, throughput, proc_latency, db_latency, err_rate, failures, delayed),
                    )
                    conn.execute(
                        "UPDATE simulation_runs SET generated_event_count = ? WHERE run_id = ?",
                        (seq, run_id),
                    )
                    conn.commit()

                metric_payload = {
                    "run_id": run_id,
                    "timestamp": ts_now,
                    "stage": stage,
                    "throughput": throughput,
                    "processing_latency_ms": proc_latency,
                    "database_latency_ms": db_latency,
                    "error_rate": err_rate,
                    "failed_events": failures,
                    "delayed_shipments": delayed,
                }
                self.event_bus.publish("metric_updated", metric_payload)

                with self._state_lock:
                    self._state["generated_event_count"] = seq
                    self._state["stages"][stage].update(
                        {
                            "status": "FAILED" if failures > 0 else ("DELAYED" if delayed > 0 else "SUCCESS"),
                            "events": len(shipments),
                            "failures": failures,
                            "latency_ms": proc_latency,
                        }
                    )

                # Run anomaly detection hook if registered
                if self._anomaly_hook is not None:
                    anomalies = self._anomaly_hook(run_id, active_scenario, metric_payload)
                    for anom in anomalies:
                        self.event_bus.publish("anomaly_detected", anom)
                        if self._incident_hook is not None:
                            inc = self._incident_hook(run_id, anom)
                            if inc is not None:
                                self.event_bus.publish("incident_created", inc)

                # Progressive pacing respecting simulation speed
                cur_speed = self.get_status()["speed"]
                time.sleep(max(0.05, 0.35 / cur_speed))

        except Exception as exc:
            final_status = "ERROR"
            self.event_bus.publish("simulation_error", {"run_id": run_id, "error": str(exc)})
        finally:
            ended_at = utc_now_iso()
            with get_connection(self.db_path) as conn:
                conn.execute(
                    "UPDATE simulation_runs SET status = ?, ended_at = ?, generated_event_count = ? WHERE run_id = ?",
                    (final_status, ended_at, seq, run_id),
                )
                conn.commit()
            with self._state_lock:
                self._state["status"] = final_status
                self._state["ended_at"] = ended_at
                self._state["current_stage"] = final_status
            self.event_bus.publish("simulation_completed", self.get_status())
            self._run_lock.release()
