# Database Schema (`data/raw/logistics.db`)

Initialized automatically by `app/logistics/database.py` (`init_logistics_db()`):

1. `hubs` (`hub_id PK`, `name`, `city`, `hub_type`, `lat`, `lon`, `capacity`)
2. `vehicles` (`vehicle_id PK`, `vehicle_type`, `home_hub FK`, `status`)
3. `routes` (`route_id PK`, `name`, `origin_hub FK`, `destination_hub FK`, `hops_json`, `expected_hours`)
4. `simulation_runs` (`run_id PK`, `started_at`, `ended_at`, `status`, `scenario`, `speed`, `shipment_count`, `generated_event_count`)
5. `shipments` (`shipment_id PK`, `run_id FK`, `customer_id`, `origin_hub FK`, `destination_hub FK`, `current_hub FK`, `route`, `vehicle_id FK`, `shipment_created_at`, `expected_delivery_at`, `actual_delivery_at`, `shipment_status`, `service_level`, `priority`, `package_weight`, `package_category`, `delay_minutes`, `last_updated_at`)
6. `shipment_events` (`event_id PK`, `run_id FK`, `sequence_number`, `timestamp`, `event_type`, `shipment_id FK`, `hub_id FK`, `stage`, `status`, `payload_json`)
7. `pipeline_metrics` (`id PK`, `run_id FK`, `timestamp`, `stage`, `throughput`, `processing_latency_ms`, `database_latency_ms`, `error_rate`, `failed_events`, `delayed_shipments`)
8. `incidents` (`incident_id PK`, `run_id FK`, `anomaly_id`, `timestamp`, `status`, `severity`, `anomaly_type`, `affected_component`, `affected_hub`, `observed_value`, `expected_value`, `threshold`, `description`, `supporting_event_ids_json`)
9. `incident_evidence` (`(evidence_id, incident_id) PK`, `source_type`, `source_record_id`, `timestamp`, `observation`, `relevance`, `retrieved`)
10. `investigation_reports` (`report_id PK`, `incident_id FK`, `created_at`, `failure_domain`, `root_cause_claim`, `confidence`, `status`, `report_json`, `markdown_path`)

*(Legacy order-revenue table `processed_orders` remains preserved in `data/raw/orders.db`.)*
