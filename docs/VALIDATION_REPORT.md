# Validation Report

**Date:** 2026-12-23  
**Test Command:** `python -m pytest -v`  
**Result:** **24 passed in 9.55s**

## Test Coverage Verified

- **Person 1 Order Pipeline & Detection (18 tests)**:
  - `test_pipeline.py`: Order generation, validation, normal SQLite persistence, and all 5 fault-injection modes.
  - `test_detection.py`: Baseline calculation, false-positive suppression, and anomaly detection across all 5 faults.
  - `test_integration.py`: End-to-end CLI `run.py` normal and fault runs.
- **Person 2 AI Investigation & Read-Only Tools (2 tests)**:
  - `test_agent.py`: Read-only `read_logs()`, `InvestigationAgent.investigate()` deterministic evidence-based fallback, and optional LLM config default.
- **Person 3 Security & Claim Validation (2 tests)**:
  - `test_verification.py`: Secret/email masking, `EvidenceStore` ID validation, and unsupported root-cause claim rejection.
- **Logistics Platform End-to-End (4 tests)**:
  - `test_logistics_e2e.py`: Shipment generation & state machine transitions, `EventBus` unique IDs & SSE delivery, normal vs `HUB_CONGESTION` simulation -> anomaly detection -> incident persistence -> AI investigation -> evidence validation -> impact/what-if analysis -> JSON & Markdown report generation, and FastAPI `TestClient` API integration.
