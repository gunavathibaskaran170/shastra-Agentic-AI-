# Windows 11 Demo Guide (Levels 1 & 2)

## 1. CLI End-to-End Demo (Order Pipeline + Full Level 2 Report)
```powershell
cd C:\IITM\shastra-Agentic-AI-
python scripts/setup_demo.py

# Normal run (0 incidents expected)
python run.py --fault none --orders 100

# Fault injection run (missing_column -> SCHEMA diagnosis + Level 2 report)
python run.py --fault missing_column --orders 100 --incident-id INC-2026-001
```
Inspect the generated artifacts:
- `outputs/incidents/diagnosis.json` (root cause, confidence + explanation, validation, `usage`)
- `outputs/traces/INC-2026-001.json` (reasoning steps, token usage, tool call counts, external services)
- `outputs/reports/incident_report.json` (`report_version: "2.0"`)
- `outputs/reports/incident_report.md` (readable report including Impact, Remediation, Approval, Usage)

## 2. Start the Unified Command Center
```powershell
cd C:\IITM\shastra-Agentic-AI-
python -m uvicorn app.dashboard.main:app --host 127.0.0.1 --port 8000
```
Open **`http://127.0.0.1:8000`** in your browser. Confirm the top-right SSE badge shows **`CONNECTED`**.

## 3. Normal Operations Demo
1. Select **`NORMAL_OPERATIONS`**, `25` shipments, `1.0x` speed, and click **Start**.
2. Watch shipments move across the **Simulated Logistics Network Topology** map and **Shipment Explorer**.
3. Confirm **Active Incidents** stays `0` for this run.

## 4. Fault Scenario 1: `HUB_CONGESTION`
1. Select **`HUB_CONGESTION (Bengaluru Sorting)`** and click **Start**.
2. Observe delayed shipments on the map and an incident created in **Incidents, AI Investigation & Impact**.
3. Click **Investigate** to run evidence collection, claim validation, report generation, and **What-If Recovery** projections.

## 5. Fault Scenario 2: `API_OUTAGE`
1. Select **`API_OUTAGE (Customs/Routing 504)`** and click **Start**.
2. Observe `VALIDATION` stage failures, `EXCEPTION` shipments, and a `CRITICAL` incident created and investigated.

## 6. Level 2 Impact, Remediation & Human Approval Demo
1. Open the incident's **Impact & Remediation** panel to review affected orders/revenue/hubs/shipments, `ADVISORY_ONLY` steps, risks, validation checks, and manual rollback steps.
2. In the **Approval Package** section, enter a reviewer name and comment, then test:
   - **Send Back** (requires comment) → status becomes `SENT_BACK`
   - **Reject** (requires comment) → status becomes `REJECTED`
   - **Approve** → status becomes `APPROVED` (`executed: false`, `HUMAN_DECISION_ONLY`)
3. Confirm the immutable **Approval Audit History** logs every transition with timestamp, reviewer, and comment.

## 7. Run Automated Verification
```powershell
python -m pytest -v tests
```
Confirm all tests pass across pipeline, detection, streaming/OTel, agent, verification, impact, remediation, approval, and reporting.
