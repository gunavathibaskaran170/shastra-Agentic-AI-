# Design Document — AI Incident Intelligence & Self-Healing Platform (Levels 1 & 2)

**IIT FedEx / SHAASTRA 2027 Hackathon**

---

## 1. System Overview & Architecture

The platform implements a safety-bounded, observable incident management lifecycle across two simulated operational domains (**Order & Revenue Pipeline** and **Real-Time Logistics Network**):

```text
Observe (Simulators + Stream + SQLite)
  -> Detect (Baseline + Anomaly Detector -> root-cause-free signal.json)
  -> Diagnose (Read-only tools + Masking + Evaluation + Optional Gemini)
  -> Verify (EvidenceStore + Semantic Claim Validator + Confidence Scoring)
  -> Assess Impact & Advise (Unified Impact Analyzer + ADVISORY_ONLY Remediation)
  -> Human Approval (PENDING_APPROVAL / APPROVED / REJECTED / SENT_BACK + Audit Log)
  -> Observable Reporting (Usage/Token Tracking + Traces + JSON/Markdown Reports)
```

---

## 2. Key Architectural Decisions

1. **Offline-First & Deterministic Fallback**
   - Simulators, anomaly detection, evidence collection, verification, confidence scoring, impact analysis, remediation generation, approval workflow, and reporting all operate with zero external API keys.
   - Gemini (`gemini-2.5-flash` default) is optional and strictly constrained to ranking already evidence-supported hypotheses (`temperature: 0`, JSON output).

2. **Root-Cause Independence**
   - Fault injection introduces realistic symptoms (dropped `customer_region`, 504 timeouts, DB failures, congestion) without writing root-cause labels into `signal.json`.

3. **Security & Privacy by Default**
   - `app/security/masking.py` redacts emails, phone numbers, bearer tokens, API keys (`sk-...`), JSON-quoted credentials, and sensitive dictionary keys (`api_key`, `token`, `secret`, `password`, `authorization`) before prompts, evidence storage, and final report output.

4. **Evidence Immutability & Semantic Verification**
   - `EvidenceStore` rejects unretrieved records (`retrieved != True`), deduplicates by `evidence_id` and content fingerprint without overwriting original records, and maintains an audit trail (in-memory + optional JSONL file).
   - `claim_validator.py` checks enums, evidence ID existence across both `*_evidence` and `*_evidence_ids` keys, semantic alignment between claim/domain and cited evidence observations, and rejects `CONFIRMED` claims that have contradicting evidence.

5. **Evidence-Weighted Confidence Scoring**
   - `confidence.py` separates direct runtime observations (`+15` each) from indirect downstream symptoms and historical/topology context (`+5` each, capped at `+10`; indirect-only base `20`).
   - Six correlated zero-order downstream logs score `30/100` rather than saturating confidence at `85`/`100`.
   - `UNKNOWN` or zero-evidence diagnoses receive `0`; `PROVISIONAL` diagnoses cap at `85`; contradicting evidence penalizes `-20`.
   - Every diagnosis includes a plain-language `confidence_explanation`.

6. **Advisory-Only Impact & Remediation**
   - `app/impact/impact_analyzer.py` unifies Order Pipeline, Revenue, and Logistics impacts while distinguishing confirmed `0` from `UNKNOWN` and `NOT_APPLICABLE`, and never conflates processing disruption with confirmed monetary loss.
   - `app/remediation/remediation.py` emits structured steps, risks, validation checks, and manual rollback plans with `execution_mode: "ADVISORY_ONLY"` and `requires_human_action: True`.

7. **Human-in-the-Loop Approval State Machine**
   - Stored in SQLite tables `incident_approvals` and append-only `approval_audit_log`.
   - States: `PENDING_APPROVAL`, `APPROVED`, `REJECTED`, `SENT_BACK`.
   - `REJECT` and `SEND_BACK` require non-empty reviewer comments. All decisions persist atomically (`BEGIN IMMEDIATE`) with `executed: False` and `execution_mode: "HUMAN_DECISION_ONLY"`.

8. **Usage Tracking & Observability**
   - `LLMClient` captures Gemini `usageMetadata` (`promptTokenCount`, `candidatesTokenCount`, `totalTokenCount`) and `modelVersion`, returning zeroed structured usage offline.
   - `InvestigationAgent` aggregates LLM usage, deterministic `tool_calls_count` / `tool_calls_by_source`, and `external_services_used` into both `diagnosis["usage"]` and `outputs/traces/<incident_id>.json`.
   - JSON reports (`report_version: "2.0"`) and Markdown reports surface all sections: Summary, Root Cause, Hypotheses, Confirmed Observations, Timeline, Recommended Next Steps, Missing Information, Impact Analysis, Advisory Remediation, Human Approval & Audit History, and Usage & Observability Summary.

---

## 3. Data Contracts & Storage

| Artifact / Table | Purpose |
| :--- | :--- |
| `outputs/incidents/signal.json` | Root-cause-free anomaly signal |
| `outputs/incidents/evidence.json` | Masked, retrieved evidence records (`EV###`) |
| `outputs/incidents/diagnosis.json` | Evaluated hypotheses, root cause, confidence, validation, usage |
| `outputs/traces/<incident_id>.json` | Ordered reasoning steps + token/tool/service usage |
| `outputs/reports/incident_report.json` / `.md` | Version 2.0 masked incident report |
| `data/raw/orders.db` | Order pipeline state, processed orders, rejections |
| `data/raw/logistics.db` | Hubs, vehicles, routes, shipments, events, metrics, incidents, evidence, reports, `incident_approvals`, `approval_audit_log` |

---

## 4. Assumptions & Limitations

- Local SQLite stands in for production warehouses and operational databases.
- Heuristic confidence scores (`0–100`) are evidence-weighted indicators, **not** calibrated statistical probabilities.
- Token counts are exact when returned by Gemini's `usageMetadata` and `0` in deterministic offline mode.
- The system is strictly read-only / advisory; automated execution of remediation actions is out of scope by design.
- In `app/dashboard/api/routes.py`, `/investigate` currently passes `diagnosis`, `evidence`, and `impact` into report generation; attaching `remediation` and `approval` there is documented for final cross-role integration.

---

## 5. Future Improvements

- Wire `remediation`, `approval`, and `analyze_unified_impact()` into dashboard `/investigate` routes and avoid duplicate `collect_evidence()` calls.
- Add embedding/NLI-based semantic alignment alongside deterministic regex/topic checks.
- Export token/tool usage metrics to OpenTelemetry/Grafana dashboards alongside pipeline latency metrics.
- Integrate enterprise RBAC/SSO authentication for human reviewers in the approval workflow.
