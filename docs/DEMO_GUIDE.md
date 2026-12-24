# Windows 11 Demo Guide

## 1. Start the Control Tower
```powershell
cd "d:\IIT FedEx\incident-intelligence-agent"
python -m uvicorn app.dashboard.main:app --host 127.0.0.1 --port 8000
```
Open **`http://127.0.0.1:8000`** in your browser. Confirm the top-right SSE badge shows **`CONNECTED`**.

## 2. Normal Operations Demo
1. Select **`NORMAL_OPERATIONS`**, `25` shipments, `1.0x` speed, and click **Start**.
2. Watch shipments move across the **Simulated Logistics Network Topology** map and **Shipment Explorer**.
3. Confirm **Active Incidents** stays `0` for this run.

## 3. Fault Scenario 1: `HUB_CONGESTION`
1. Select **`HUB_CONGESTION (Bengaluru Sorting)`** and click **Start**.
2. Observe delayed shipments on the map (Bengaluru Sorting Facility turns pink) and an incident created in **Incidents, AI Investigation & Impact**.
3. Click **Investigate** to run Person 2's evidence-based root-cause analysis, Person 3's claim validation & report generation, and **What-If Recovery** projections.

## 4. Fault Scenario 2: `API_OUTAGE`
1. Select **`API_OUTAGE (Customs/Routing 504)`** and click **Start**.
2. Observe `VALIDATION` stage failures, `EXCEPTION` shipments, and a `CRITICAL` incident created and investigated.
