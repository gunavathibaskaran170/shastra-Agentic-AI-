# AI Incident Intelligence & Self-Healing Platform

**IIT FedEx / SHAASTRA 2027 Hackathon — Level 1 & Level 2 (Observe → Detect → Diagnose → Impact & Advisory Remediation → Human Approval → Observable Reporting)**

A modular, safety-first AI Incident Intelligence Platform built by a 3-person engineering team. It simulates both an **Order & Revenue Data Pipeline** and a **Real-Time Logistics Network**, detects anomalies without leaking root-cause labels, performs evidence-grounded AI investigation with semantic claim verification, estimates unified operational impact, generates strictly **advisory-only** remediation plans, enforces **human-in-the-loop approval** with an immutable SQLite audit trail, and records full **LLM/tool observability and reports**.

---

## Key Capabilities

### Level 1 — Observe, Detect, Diagnose
- **Observe:** Multi-stage order/revenue simulator (`ingest → validate → transform → calculate_revenue → store`), continuous real-time streaming (`stream.py`) with optional OpenTelemetry/Grafana export, and a logistics shipment/hub/route simulator backed by SQLite (`orders.db`, `logistics.db`).
- **Detect:** Baseline learning (`app/detection/baseline.py`) and Z-score + floor anomaly detection (`app/detection/detector.py`) emitting root-cause-free `signal.json`.
- **Diagnose & Verify:** Read-only evidence collector (`logs`, `metrics`, `changes`, `dependencies`, `incidents`), hypothesis evaluation, optional Gemini-assisted ranking with deterministic offline fallback, PII/secret masking (`app/security/masking.py`), immutable `EvidenceStore` with deduplication & audit trail, semantic claim validator (`app/verification/claim_validator.py`), and evidence-weighted confidence scoring (`app/verification/confidence.py`).

### Level 2 — Impact, Remediation, Approval & Observability
- **Unified Impact Analyzer** (`app/impact/impact_analyzer.py`): Read-only impact across Order Pipeline, Revenue (separating processing disruption from confirmed monetary loss), and Logistics (affected hubs, shipments, SLA breaches), distinguishing confirmed `0` from `UNKNOWN` and `NOT_APPLICABLE`.
- **Advisory Remediation Engine** (`app/remediation/remediation.py`): Strictly `ADVISORY_ONLY` fault-specific steps, risks, validation checklists, and manual rollback considerations (`requires_human_action: true`).
- **Human-in-the-Loop Approval** (`app/logistics/database.py`, `app/dashboard/api/routes.py`, dashboard UI): Persistent workflow states (`PENDING_APPROVAL`, `APPROVED`, `REJECTED`, `SENT_BACK`) with validated transitions, required reviewer comments for reject/send-back, immutable `approval_audit_log`, and `HUMAN_DECISION_ONLY` execution posture.
- **Usage Tracking & Observable Reporting** (`app/agent/llm_client.py`, `app/agent/orchestrator.py`, `app/reporting/`): Captures Gemini `usageMetadata` (input/output/total tokens, `modelVersion`), counts investigation tool calls by source, records external services used, persists full reasoning traces under `outputs/traces/`, and generates masked Level 2 JSON (`report_version: "2.0"`) and Markdown reports.

---

## Architecture

```text
[Order/Revenue Simulator & Stream] ──┐
                                     ├─► JSONL / SQLite ─► [Anomaly Detector] ─► signal.json
[Logistics Network Simulator]      ──┘                                                │
                                                                                      ▼
[Read-Only Tools + Masking] ◄──► [Investigation Agent (Gemini + Offline Fallback)]
                                       │  ├─► outputs/traces/<incident_id>.json (+ usage)
                                       │  ├─► evidence.json + diagnosis.json
                                       │  └─► [EvidenceStore + Semantic Claim Validator + Confidence]
                                       ▼
                     [Unified Impact Analyzer] + [Advisory Remediation Engine]
                                       │
                                       ▼
            [Human Approval Workflow (SQLite + FastAPI + Command Center UI)]
                                       │
                                       ▼
              [Level 2 JSON & Markdown Reports (outputs/reports/)]
```

See [docs/design_document.md](docs/design_document.md) and [docs/architecture.md](docs/architecture.md) for details.

---

## Tech Stack

- **Language:** Python 3.11+
- **Backend / API:** FastAPI + Uvicorn + Server-Sent Events (SSE)
- **Storage:** SQLite (`data/raw/orders.db`, `data/raw/logistics.db`) + JSON/JSONL
- **Frontend:** Vanilla HTML/CSS/JS Command Center (`app/dashboard/static/`)
- **Observability:** OpenTelemetry (optional OTLP/Grafana Cloud), Gemini `usageMetadata` tracking, JSON reasoning traces
- **LLM (Optional):** Google Gemini REST API (`gemini-2.5-flash` default); 100% functional offline without an API key
- **Testing:** `pytest`

---

## Installation

```powershell
git clone https://github.com/gunavathibaskaran170/shastra-Agentic-AI-.git
cd shastra-Agentic-AI-
python -m venv .venv
.venv\Scripts\Activate.ps1    # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
Copy-Item .env.example .env   # macOS/Linux: cp .env.example .env
```

Optional environment variables in `.env`:
- `GEMINI_API_KEY` (or `GOOGLE_API_KEY`): Enables live Gemini hypothesis ranking + token usage capture.
- `GEMINI_MODEL`: Defaults to `gemini-2.5-flash`.
- `OTEL_EXPORTER_OTLP_ENDPOINT`: Optional Grafana Cloud / OTLP export.

---

## How to Run

### 1. Initialize Baseline
```powershell
python scripts/setup_demo.py
```

### 2. Run CLI End-to-End Pipeline (Level 1 + Level 2 Reports)
```powershell
# Normal mode (no incident expected)
python run.py --fault none --orders 100

# Fault injection (generates signal, evidence, diagnosis, impact, remediation, approval state, usage, JSON & MD reports)
python run.py --fault missing_column --orders 100 --incident-id INC-2026-001
```
Supported faults: `missing_column`, `db_connection_failure`, `api_timeout`, `slow_processing`, `invalid_input`.

Generated outputs:
- `outputs/incidents/signal.json`, `evidence.json`, `diagnosis.json`
- `outputs/traces/<incident_id>.json` (includes `usage`, token counts, tool calls, external services)
- `outputs/reports/incident_report.json` (`report_version: "2.0"`)
- `outputs/reports/incident_report.md`

### 3. Run Continuous Streaming
```powershell
python stream.py --rate 2
python stream.py --rate 2 --fault slow_processing
```

### 4. Launch the Unified Command Center UI
```powershell
python -m uvicorn app.dashboard.main:app --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** (see [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) for the step-by-step live demo).

Key Level 2 API endpoints:
- `GET /api/incidents/{incident_id}/impact`
- `POST /api/incidents/{incident_id}/analyze-impact`
- `GET /api/incidents/{incident_id}/remediation`
- `GET /api/incidents/{incident_id}/approval`
- `POST /api/incidents/{incident_id}/approval` (`action`: `APPROVE` | `REJECT` | `SEND_BACK`, `reviewer`, `comment`)

### 5. Run Tests
```powershell
python -m pytest -v tests
```

---

## Team Ownership

| Role | Scope | Key Modules |
| :--- | :--- | :--- |
| **Person 1** | Simulation, Detection, Unified Impact & Advisory Remediation | `app/simulator/`, `app/detection/`, `app/impact/impact_analyzer.py`, `app/remediation/remediation.py` |
| **Person 2** | AI Agent, Read-Only Tools, Human Approval Workflow & Command Center UI | `app/agent/`, `app/tools/`, `app/logistics/database.py`, `app/dashboard/` |
| **Person 3** | Security Masking, Verification, Confidence, Usage Tracking, Reporting & Docs | `app/security/masking.py`, `app/verification/`, `app/agent/llm_client.py` (usage), `app/agent/orchestrator.py` (usage), `app/reporting/`, `README.md`, `docs/` |

---

## Safety & Current Limitations

- **Strictly read-only / advisory:** Neither the AI agent nor the approval endpoint executes production code changes, restarts, or shipment reroutes (`execution_mode: "ADVISORY_ONLY"` / `"HUMAN_DECISION_ONLY"`).
- **Offline fallback:** Without `GEMINI_API_KEY`, the system runs deterministically with `llm_mode: "offline_fallback"` and `0` token usage.
- **Simulated infrastructure:** Local SQLite (`orders.db`, `logistics.db`) stands in for production warehouses and telemetry stores.
- **Report wiring in dashboard API:** `run.py` attaches impact, remediation, and approval directly into generated reports; dashboard `/investigate` endpoints can pass `remediation` and `approval` into `generate_json_report()` as a final cross-role hook.
