# System Architecture — Real-Time Logistics Incident Intelligence Platform

## Overview

The platform combines four decoupled layers:
1. **Logistics Simulation & Telemetry (`app/logistics/simulator.py`, `app/simulator/`)**:
   - Generates reproducible shipments across hubs, vehicles, and routes, transitioning them through valid lifecycle states (`CREATED -> PICKED_UP -> IN_TRANSIT -> ARRIVED_AT_HUB -> SORTING -> OUT_FOR_DELIVERY -> DELIVERED`, plus `DELAYED` / `EXCEPTION`).
   - Persists state to normalized SQLite (`data/raw/logistics.db`) and appends JSONL telemetry to `data/logs/events.jsonl` and `data/metrics/metrics.jsonl`.
2. **Real-Time Streaming & API (`app/dashboard/`)**:
   - FastAPI REST API + thread-safe `EventBus` delivering Server-Sent Events (SSE) over `/api/stream` with heartbeats and automatic client reconnection.
3. **Anomaly Detection & Impact Analysis (`app/logistics/anomaly_engine.py`, `impact_analyzer.py`)**:
   - Detects latency spikes, error-rate spikes, delay spikes, and throughput drops while deduplicating downstream symptoms per `run_id`.
   - Quantifies affected shipments, SLA breaches, and what-if recovery projections.
4. **AI Investigation & Verified Reporting (`app/agent/`, `app/tools/`, `app/investigation/`, `app/verification/`, `app/reporting/`)**:
   - Person 2 gathers read-only evidence and ranks root-cause hypotheses (with deterministic fallback when no LLM API key is configured).
   - Person 3 validates every cited `evidence_id`, calculates evidence-weighted confidence, and generates JSON + Markdown reports.
