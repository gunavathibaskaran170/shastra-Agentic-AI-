# Data Contracts

## 1. Logs JSONL (`data/logs/pipeline_logs.jsonl`)

Each line is a valid JSON object:
```json
{
  "event_id": "LOG0001",
  "timestamp": "2026-12-23T10:01:00Z",
  "service": "order-transformer",
  "level": "ERROR",
  "message": "Transform stage errors (100): Order ORD-00001: Column customer_region not found"
}
```

## 2. Metrics JSONL (`data/metrics/pipeline_metrics.jsonl`)

Each line is a valid JSON object (`0.0 <= error_rate <= 1.0`, ISO 8601 UTC timestamp):
```json
{
  "timestamp": "2026-12-23T10:01:00Z",
  "pipeline": "revenue_pipeline",
  "stage": "transform",
  "rows_processed": 0,
  "error_rate": 1.0,
  "duration_seconds": 0.2512
}
```

## 3. Person 1 -> Person 2: Incident Signal (`outputs/incidents/signal.json`)

Must NOT contain a predetermined root cause:
```json
{
  "incident_id": "INC-2026-001",
  "timestamp": "2026-12-23T10:02:00Z",
  "source": "monitoring",
  "pipeline": "revenue_pipeline",
  "stage": "transform",
  "signal_type": "anomaly",
  "observations": [
    {
      "metric": "rows_processed",
      "observed_value": 0,
      "expected_value": 100
    }
  ],
  "severity_hint": "CRITICAL",
  "related_sources": ["logs", "metrics", "changes", "dependencies"]
}
```

## 4. Person 2 -> Person 3: Evidence & Diagnosis

- `outputs/incidents/evidence.json`: List of evidence objects with `evidence_id`, `incident_id`, `source_type`, `source_record_id`, `timestamp`, `observation`, `relevance`, `retrieved`.
- `outputs/incidents/diagnosis.json`: Contains `classification`, `hypotheses`, `timeline`, `root_cause`, and `missing_information` using allowed enums from `config.py`.
