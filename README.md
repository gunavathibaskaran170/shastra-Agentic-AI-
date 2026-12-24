# AI Incident Intelligence Framework

**IIT FedEx / SHAASTRA 2027 Hackathon — Self-Healing Platform (Level 1: Observe, Detect, Diagnose)**

A modular, read-only AI Incident Intelligence Framework designed for a 3-person engineering team. It simulates an operational order-and-revenue data pipeline, injects realistic faults, learns normal operating baselines, detects anomalies, and provides clean data contracts and interfaces for AI-driven root-cause investigation, claim verification, and reporting.

---

## Problem Statement

Modern data and microservice pipelines fail silently or emit noisy alerts. Engineers waste critical time manually correlating logs, metrics, recent deployments, and service dependencies—while naive AI tools risk hallucinating root causes or taking unsafe automated actions.

## Solution

This framework implements **Level 1 Incident Intelligence** (`Observe -> Detect -> Diagnose`) with strict read-only safety boundaries:
1. **Observe**: Simulates a multi-stage order-and-revenue pipeline (`ingest -> validate -> transform -> calculate_revenue -> store`) using Python + SQLite, emitting structured JSONL logs and metrics.
2. **Detect**: Learns normal operating ranges (`baseline.py`) and flags genuine anomalies (`detector.py`) while filtering out minor normal jitter. Emits a root-cause-free `signal.json`.
3. **Diagnose (Interface Ready)**: Provides modular contracts and placeholders for Person 2 (AI Agent & Read-Only Tools) and Person 3 (Security Masking, Evidence Validation, Confidence Scoring & Reporting).

---

## Architecture

```text
[Order & Revenue Simulator] --> JSONL Logs & Metrics --> [Baseline & Anomaly Detector]
                                                                  |
                                                          outputs/incidents/signal.json
                                                                  |
                                                                  v
[Read-Only Tools & Security Masking] <--> [Person 2: AI Investigation Agent]
                                                                  |
                                                 evidence.json + diagnosis.json
                                                                  |
                                                                  v
                                          [Person 3: Claim Validator & Reporting]
```

See [docs/architecture.md](docs/architecture.md) for detailed data flow.

---

## Technology Stack

- **Language**: Python 3.11+
- **Local Storage**: SQLite (`sqlite3` standard library)
- **Data Exchange**: JSON & JSONL
- **Configuration**: `python-dotenv` (optional)
- **Testing**: `pytest`
- **LLM API**: Optional & configurable (simulator and detector run 100% offline without an API key)

---

## Installation

```bash
git clone <your-repo-url>
cd incident-intelligence-agent
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

---

## How to Run the Demo

### 1. Initialize Baseline & Sample Context
```bash
python scripts/setup_demo.py
```

### 2. Run Normal Mode (No Incident Expected)
```bash
python run.py --fault none --orders 100
```

### 3. Inject Faults
Supported fault scenarios:
- `missing_column` (schema mismatch: drops `customer_region`)
- `db_connection_failure` (SQLite storage failure)
- `api_timeout` (external tax API 504 timeout)
- `slow_processing` (high transform/calculation latency)
- `invalid_input` (negative quantities, null IDs, invalid currencies)

Example:
```bash
python run.py --fault missing_column --orders 100 --incident-id INC-2026-001
```

### 4. Validate Generated Data Contracts
```bash
python scripts/validate_data.py
```

### 5. Run Continuous Real-Time Order Streaming + OpenTelemetry
```bash
python stream.py --rate 2
```
Inject a controlled fault:
```bash
python stream.py --rate 2 --fault slow_processing
```

### 6. Launch the Unified Incident Intelligence Command Center
```bash
python -m uvicorn app.dashboard.main:app --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** to view:
1. Command Center Overview (Overall Health, Order + Logistics KPIs, Component Health)
2. Real-Time Order Stream (`orders.db` + OpenTelemetry metrics)
3. Logistics Monitoring (Network Map, Shipment Explorer, 6-step Timeline, Stages)
4. Performance & Data Quality (7 labeled charts)
5. Incident Management (Person 2 & Person 3 AI Investigation + Verification)
6. Fault Injection Control Center

### 7. Run Tests
```bash
python -m pytest -v
```

---

## Expected Output

Running `python run.py --fault missing_column --orders 100`:
- Writes JSONL logs to `data/logs/pipeline_logs.jsonl`
- Writes JSONL metrics to `data/metrics/pipeline_metrics.jsonl`
- Writes `outputs/incidents/signal.json` with `severity_hint: "CRITICAL"` (or `"HIGH"`) and stage observations, without any hardcoded root cause
- Prints an informative message that Person 2's AI Investigation module is currently a placeholder

---

## Team Responsibilities

| Team Member | Ownership | Status |
| :--- | :--- | :--- |
| **Person 1** | `app/simulator/`, `app/detection/`, `data/`, `scripts/` | **Implemented & Tested** |
| **Person 2** | `app/agent/`, `app/tools/`, `app/investigation/` | **Interfaces & Placeholders Ready** |
| **Person 3** | `app/security/`, `app/verification/`, `app/reporting/` | **Core Masking/Validation Ready; Reporting Placeholders** |

---

## Current Limitations

- Person 2 (AI Agent, read-only tools, hypothesis generation) and Person 3 (confidence calibration, Markdown/JSON report templates) are scaffolded as placeholders for independent team development.
- No automatic remediation is implemented (Level 1 read-only scope by design).
"# shastra-Agentic-AI-" 
