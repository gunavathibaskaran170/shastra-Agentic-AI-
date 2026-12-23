# Design Document

## Key Implementation Decisions

1. **Offline-First Core**:
   - Person 1's simulator, SQLite storage, baseline learner, and anomaly detector use only the Python standard library + `python-dotenv` (optional), so the core demo works without paid cloud services or an LLM API key.
2. **Clean Team Boundaries**:
   - Person 1, Person 2, and Person 3 own distinct packages under `app/` and communicate via versioned JSON/JSONL contracts in `data/` and `outputs/incidents/`.
3. **False-Positive Tolerance**:
   - `AnomalyDetector` combines relative drop/spike floors with Z-score thresholds (`ANOMALY_Z_THRESHOLD`) so minor timing jitter in normal runs does not trigger false incidents.
4. **Root-Cause Independence**:
   - `FaultInjector` injects symptoms (e.g., dropping `customer_region`, raising a 504 timeout) without writing root-cause labels into `signal.json`.

## Assumptions & Limitations

- Local SQLite (`orders.db`) stands in for a production warehouse.
- Person 2 AI investigation and Person 3 reporting modules are currently placeholders raising `NotImplementedError` until implemented by their owners.

## Future Improvements

- Add Person 2 LLM-assisted hypothesis ranking and timeline builder.
- Add Person 3 weighted confidence calibration and automated Markdown/JSON report generation.
- Support streaming/multi-pipeline telemetry ingestion.
