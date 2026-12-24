# API Documentation

Base URL: `http://127.0.0.1:8000`

- `GET /api/health`: Service health and database status.
- `GET /api/dashboard/overview`: Live shipment KPIs, simulation status, hubs, and routes.
- `GET /api/shipments?run_id=&status=&limit=100`: List persisted shipments.
- `GET /api/shipments/{shipment_id}`: Shipment details + ordered event timeline.
- `GET /api/simulation/status`: Current simulation run state and stage counters.
- `GET /api/simulation/runs`: Historical simulation runs.
- `POST /api/simulation/start`: Body `{ "scenario": "NORMAL_OPERATIONS", "shipment_count": 25, "speed": 1.0, "seed": 42 }`.
- `POST /api/simulation/pause`: Pause active simulation.
- `POST /api/simulation/resume`: Resume paused simulation.
- `POST /api/simulation/stop`: Stop active simulation.
- `GET /api/events?run_id=&limit=100`: Persisted shipment events.
- `GET /api/metrics?limit=100`: Persisted pipeline stage metrics.
- `GET /api/logs?limit=150&level=`: Masked JSONL logs.
- `GET /api/incidents`: List persisted incidents.
- `GET /api/incidents/{incident_id}`: Incident detail, evidence, report, and impact analysis.
- `POST /api/incidents/{incident_id}/investigate`: Run Person 2 AI investigation, Person 3 validation/reporting, and impact/what-if analysis.
- `GET /api/reports/{incident_id}`: Retrieve generated JSON/Markdown report metadata.
- `GET /api/stream?run_id=`: Server-Sent Events (SSE) stream with heartbeats.
