# AI Incident Intelligence & Self-Healing Platform

**IIT FedEx / SHAASTRA 2027 Hackathon — Level 1 & Level 2**  
*Safety-first, evidence-grounded incident detection, AI diagnosis, operational impact analysis, advisory remediation, and human-in-the-loop approval.*

---

## Why This Platform?

Production incident response often fails in three ways: AI tools hallucinate root causes, remediation scripts mutate live systems without oversight, and teams lack an audit trail of what the AI used or decided.

This platform solves all three across two simulated operational domains—an **Order & Revenue Data Pipeline** and a **Real-Time Logistics Network**:
- **Zero Root-Cause Leakage:** Faults produce realistic symptoms only; `signal.json` never embeds the root cause.
- **Evidence-Grounded & Masked:** Every claim is verified against masked, retrieved evidence (`EV###`) with deterministic confidence scoring.
- **Strictly Advisory & Human-Approved:** Remediation is locked to `ADVISORY_ONLY`, and execution decisions require explicit human approval (`PENDING_APPROVAL` → `APPROVED` / `REJECTED` / `SENT_BACK`) recorded in an immutable SQLite audit log.
- **100% Functional Offline:** Runs deterministically with zero external API keys, while optionally supporting **Google Gemini** (`usageMetadata` token tracking) and **OpenTelemetry / Grafana**.

---

## System Architecture

```mermaid
flowchart TB
    subgraph L1_Obs["1. Observe (Simulators & Telemetry)"]
        O1["Order & Revenue Pipeline<br/>ingest → validate → transform → calculate_revenue → store"]
        O2["Continuous Stream + OTel<br/>stream.py → orders.db / Grafana"]
        O3["Logistics Network Simulator<br/>hubs, vehicles, routes, shipments → logistics.db"]
    end

    subgraph L1_Det["2. Detect (Root-Cause-Free)"]
        D1["Baseline Learner & Anomaly Detector<br/>app/detection/baseline.py, detector.py"]
        D2["outputs/incidents/signal.json"]
        D1 --> D2
    end

    subgraph L1_Diag["3. Diagnose & Verify (Read-Only)"]
        A1["Investigation Agent<br/>app/agent/orchestrator.py"]
        A2["Read-Only Tools + PII/Secret Masking<br/>app/tools/, app/security/masking.py"]
        A3["Optional Gemini LLM + Offline Fallback<br/>app/agent/llm_client.py"]
        V1["EvidenceStore + Claim Validator + Confidence<br/>app/verification/"]
        A1 <--> A2
        A1 <--> A3
        A1 --> V1
    end

    subgraph L2_Imp["4. Assess Impact & Advise (Level 2)"]
        I1["Unified Impact Analyzer<br/>app/impact/impact_analyzer.py"]
        R1["Advisory Remediation Engine<br/>app/remediation/remediation.py<br/>mode: ADVISORY_ONLY"]
    end

    subgraph L2_App["5. Human Approval & Command Center"]
        H1["Approval State Machine (SQLite)<br/>PENDING_APPROVAL | APPROVED | REJECTED | SENT_BACK"]
        U1["FastAPI + SSE Command Center UI<br/>app/dashboard/"]
        H1 <--> U1
    end

    subgraph L2_Rep["6. Observable Outputs & Reports"]
        P1["outputs/traces/&lt;incident_id&gt;.json<br/>tokens, model, tool calls, external services"]
        P2["outputs/reports/incident_report.json & .md<br/>report_version: 2.0"]
    end

    O1 & O2 & O3 --> D1
    D2 --> A1
    V1 --> I1 & R1
    I1 & R1 --> H1
    V1 & I1 & R1 & H1 --> P1 & P2
```

### End-to-End Lifecycle
1. **Observe:** Simulates 5-stage order/revenue processing (`orders.db`, JSONL logs/metrics) and real-time logistics shipments (`logistics.db`), with optional OpenTelemetry export (`dashboards/grafana_incident_intelligence_dashboard.json`, 21 panels).
2. **Detect:** Learns normal baselines (`app/detection/baseline.py`) and flags Z-score + floor anomalies (`app/detection/detector.py`) into `outputs/incidents/signal.json` without root-cause hints.
3. **Diagnose & Verify:** Collects read-only evidence (`logs`, `metrics`, `changes`, `dependencies`, `incidents`), masks PII/credentials (`app/security/masking.py`), ranks hypotheses (Gemini or offline fallback), validates claims (`app/verification/claim_validator.py`), and computes an evidence-weighted confidence score (`0–100`) with a plain-language explanation (`app/verification/confidence.py`).
4. **Impact & Advisory Remediation:** Unifies Order Pipeline, Revenue (separating processing disruption from confirmed monetary loss), and Logistics impact (`app/impact/impact_analyzer.py`), distinguishing confirmed `0` from `UNKNOWN` and `NOT_APPLICABLE`. Generates fault-specific steps, risks, validation checks, and manual rollback plans (`app/remediation/remediation.py`).
5. **Human Approval:** Persists reviewer decisions, comments, and timestamps in `incident_approvals` and append-only `approval_audit_log` tables (`app/logistics/database.py`), exposed via FastAPI and the Command Center UI (`HUMAN_DECISION_ONLY`).
6. **Observable Reporting:** Captures Gemini `usageMetadata` (input/output/total tokens, `modelVersion`), deterministic tool call counts, and external services used into `outputs/traces/<incident_id>.json` and masked Level 2 JSON/Markdown reports (`outputs/reports/`).

---

## Repository Structure

```text
incident-intelligence-agent/
├── run.py                          # CLI end-to-end runner (Level 1 + Level 2)
├── stream.py                       # Continuous real-time order stream + OTel exporter
├── config.py                       # Project-root-safe paths & environment config
├── app/
│   ├── simulator/                  # Order/revenue & streaming simulators
│   ├── logistics/                  # Logistics network simulator, SQLite DB & approval tables
│   ├── detection/                  # Baseline learning & anomaly detection
│   ├── agent/                      # Orchestrator, hypothesis generator & LLM client (usageMetadata)
│   ├── tools/                      # Strictly read-only investigation tools
│   ├── security/                   # PII, token, API key & credential masking
│   ├── verification/               # EvidenceStore, semantic claim validator & confidence scoring
│   ├── impact/                     # Unified Order, Revenue & Logistics impact analyzer
│   ├── remediation/                # ADVISORY_ONLY remediation engine
│   ├── approval/                   # Human approval state machine & validation
│   ├── reporting/                  # Level 2 JSON (v2.0) & Markdown report generators
│   ├── observability/              # OpenTelemetry metrics & telemetry helpers
│   └── dashboard/                  # FastAPI backend, SSE event bus & Vanilla JS Command Center UI
├── dashboards/                     # Grafana dashboard JSON (21 panels, implemented metrics only)
├── docs/                           # design_document.md, DEMO_GUIDE.md, architecture & API docs
├── scripts/                        # setup_demo.py baseline initializer
└── tests/                          # 62 automated pytest tests across all modules
```

---

## Quick Start (Evaluator Setup — Under 2 Minutes)

```powershell
git clone https://github.com/gunavathibaskaran170/shastra-Agentic-AI-.git
cd shastra-Agentic-AI-
python -m venv .venv
.venv\Scripts\Activate.ps1        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
Copy-Item .env.example .env       # macOS/Linux: cp .env.example .env
```

Optional `.env` variables (not required for offline mode):
- `GEMINI_API_KEY` (or `GOOGLE_API_KEY`): Enables live Gemini hypothesis ranking + token usage capture.
- `GEMINI_MODEL`: Defaults to `gemini-2.5-flash`.
- `OTEL_EXPORTER_OTLP_ENDPOINT`: Optional Grafana Cloud / OTLP metrics export.

---

## How to Run & Verify

### 1. Run Automated Test Suite (62 Tests)
```powershell
python -m pytest -v
```
Verifies pipeline simulation, anomaly detection, streaming/OTel, Grafana dashboard metrics, security masking, claim validation, confidence scoring, unified impact, advisory remediation, human approval state transitions, usage tracking, and Level 2 reports.

### 2. Run CLI End-to-End Pipeline
```powershell
# Initialize baseline
python scripts/setup_demo.py

# Normal run (0 incidents expected)
python run.py --fault none --orders 100

# Fault injection run (generates full Level 1 + Level 2 artifacts)
python run.py --fault missing_column --orders 100 --incident-id INC-2026-001
```
Supported faults: `missing_column`, `db_connection_failure`, `api_timeout`, `slow_processing`, `invalid_input`.

**Inspect generated outputs:**
- `outputs/incidents/signal.json` — Root-cause-free anomaly signal
- `outputs/incidents/evidence.json` — Masked, retrieved evidence (`EV###`)
- `outputs/incidents/diagnosis.json` — Root cause, confidence + explanation, validation, `usage`
- `outputs/traces/INC-2026-001.json` — Reasoning steps, token counts, tool calls, external services
- `outputs/reports/incident_report.json` (`report_version: "2.0"`) & `outputs/reports/incident_report.md`

### 3. Launch the Live Command Center UI
```powershell
python -m uvicorn app.dashboard.main:app --host 127.0.0.1 --port 8000
```
Open **`http://127.0.0.1:8000`** (see [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) for the step-by-step walkthrough):
1. Confirm the top-right SSE badge shows **`CONNECTED`**.
2. Run **`NORMAL_OPERATIONS`** (`0` incidents), then inject **`HUB_CONGESTION`** or **`API_OUTAGE`**.
3. Click **Investigate** → inspect **Impact Analysis & Remediation Center** (`ADVISORY_ONLY`).
4. Test **Approval Package**: **Send Back** / **Reject** (comment required) → **Approve** (`executed: false`, `HUMAN_DECISION_ONLY`) and verify the **Approval Audit History**.

### 4. Key Level 2 API Endpoints
- `GET /api/incidents/{incident_id}/impact`
- `POST /api/incidents/{incident_id}/analyze-impact`
- `GET /api/incidents/{incident_id}/remediation`
- `GET /api/incidents/{incident_id}/approval`
- `POST /api/incidents/{incident_id}/approval` (`action`: `APPROVE` | `REJECT` | `SEND_BACK`, `reviewer`, `comment`)

---

## Tech Stack

- **Language:** Python 3.11+
- **Backend / API:** FastAPI + Uvicorn + Server-Sent Events (SSE)
- **Storage:** SQLite (`data/raw/orders.db`, `data/raw/logistics.db`) + JSON/JSONL
- **Frontend:** Vanilla HTML/CSS/JS Command Center (`app/dashboard/static/`)
- **Observability:** OpenTelemetry (OTLP/Grafana), Gemini `usageMetadata`, JSON reasoning traces
- **LLM (Optional):** Google Gemini REST API (`gemini-2.5-flash` default) with deterministic offline fallback
- **Testing:** `pytest`

---

## Team Ownership

| Role | Scope | Key Modules |
| :--- | :--- | :--- |
| **Person 1** | Simulation, Detection, Unified Impact & Advisory Remediation | `app/simulator/`, `app/detection/`, `app/impact/impact_analyzer.py`, `app/remediation/remediation.py` |
| **Person 2** | AI Agent, Read-Only Tools, Human Approval Workflow & Command Center UI | `app/agent/`, `app/tools/`, `app/logistics/database.py`, `app/approval/`, `app/dashboard/` |
| **Person 3** | Security Masking, Verification, Confidence, Usage Tracking, Reporting & Docs | `app/security/masking.py`, `app/verification/`, `app/agent/llm_client.py` (usage), `app/agent/orchestrator.py` (usage), `app/reporting/`, `README.md`, `docs/` |

---

## Safety & Current Limitations

- **Strictly read-only / advisory:** Neither the AI agent nor the approval endpoint executes production code changes, restarts, or shipment reroutes (`execution_mode: "ADVISORY_ONLY"` / `"HUMAN_DECISION_ONLY"`).
- **Offline fallback:** Without `GEMINI_API_KEY`, the system runs deterministically with `llm_mode: "offline_fallback"` and `0` token usage.
- **Simulated infrastructure:** Local SQLite (`orders.db`, `logistics.db`) stands in for production warehouses and telemetry stores.
- **Documentation:** See [docs/design_document.md](docs/design_document.md) and [docs/architecture.md](docs/architecture.md) for deeper technical details.
