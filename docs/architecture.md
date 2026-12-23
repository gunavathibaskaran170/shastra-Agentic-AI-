# Architecture & Data Flow

## Overview

The AI Incident Intelligence Framework separates **observation/detection** (Person 1), **investigation** (Person 2), and **verification/reporting** (Person 3) using strict file-based JSON/JSONL contracts.

## Data Flow

1. **Simulation (`app/simulator/pipeline.py`)**
   - Generates >= 100 synthetic orders.
   - Runs 5 modular stages: `ingest` -> `validate` -> `transform` -> `calculate_revenue` -> `store`.
   - Applies optional faults via `app/simulator/fault_injector.py`.
   - Writes processed records to SQLite (`data/raw/orders.db`) and telemetry to `data/logs/pipeline_logs.jsonl` and `data/metrics/pipeline_metrics.jsonl`.

2. **Baseline & Anomaly Detection (`app/detection/`)**
   - `baseline.py` computes per-stage `mean`, `std`, `min`, `max` from normal runs (`data/metrics/baseline.json`).
   - `detector.py` compares current stage metrics against the baseline, filters out minor jitter, and writes `outputs/incidents/signal.json` when an anomaly is detected.

3. **AI Investigation (`app/agent/`, `app/tools/`, `app/investigation/`) — Person 2**
   - Reads `signal.json` and queries logs, metrics, changes, dependencies, and past incidents via read-only tools.
   - Produces `outputs/incidents/evidence.json` and `outputs/incidents/diagnosis.json`.

4. **Security, Verification & Reporting (`app/security/`, `app/verification/`, `app/reporting/`) — Person 3**
   - Masks secrets/PII before sharing data with LLMs or reports.
   - Validates that every root-cause claim cites valid retrieved `evidence_id`s.
   - Generates final JSON and Markdown incident reports.
