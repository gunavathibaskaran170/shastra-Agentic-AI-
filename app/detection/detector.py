"""Anomaly detector and atomic incident signal writer (Person 1).

Compares current pipeline metrics against learned normal baselines, applies
false-positive tolerance and severity classification, and writes an atomic,
relative-path-safe incident signal JSON for Person 2.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import config
from app.simulator.fault_injector import canonical_fault_name
from app.simulator.metrics_generator import utc_now_iso

REQUIRED_STAGES: tuple[str, ...] = ("ingest", "validate", "transform", "calculate_revenue", "store")

STAGE_TO_PIPELINE_STAGE: dict[str, str] = {
    "ingest": "INGESTION",
    "validate": "VALIDATION",
    "transform": "TRANSFORMATION",
    "calculate_revenue": "REVENUE_CALCULATION",
    "store": "STORAGE",
}


@dataclass(frozen=True)
class DetectionResult:
    """Structured result of running anomaly detection on stage metrics."""

    is_anomaly: bool
    signal: dict[str, Any] | None
    anomalous_stages: list[str]
    summary: str
    anomaly_type: str = "NORMAL"
    affected_metric: str = ""
    observed_value: float = 0.0
    baseline_value: float = 0.0
    threshold: float = 0.0
    severity: str = "NORMAL"
    explanation: str = ""
    timestamp: str = ""

    @property
    def anomaly_detected(self) -> bool:
        """Alias matching Stage 4 specification field name."""
        return self.is_anomaly


class AnomalyDetector:
    """Detects abnormal pipeline behaviour while filtering out minor normal jitter."""

    def __init__(
        self,
        baseline: dict[str, Any],
        z_threshold: float = config.ANOMALY_Z_THRESHOLD,
        consecutive_required: int = 1,
    ) -> None:
        self.baseline = baseline
        self.z_threshold = z_threshold
        self.consecutive_required = max(1, consecutive_required)
        self._consecutive_hits = 0

    def detect(
        self,
        current_metrics: list[dict[str, Any]],
        incident_id: str | None = None,
    ) -> DetectionResult:
        """Compare current metrics against baseline and return DetectionResult."""
        now_iso = utc_now_iso()
        baseline_stages: dict[str, Any] = self.baseline.get("stages", {})
        pipeline_name = self.baseline.get("pipeline", config.PIPELINE_NAME)
        resolved_incident_id = incident_id or f"INC-2026-{uuid.uuid4().hex[:6].upper()}"

        if not current_metrics:
            return DetectionResult(
                is_anomaly=False,
                signal=None,
                anomalous_stages=[],
                summary="No metrics provided for anomaly detection.",
                explanation="No metrics provided.",
                timestamp=now_iso,
            )

        observed_by_stage = {str(m.get("stage")): m for m in current_metrics}
        stage_findings: list[dict[str, Any]] = []

        # 1. Check for missing required pipeline stages
        for req_stage in REQUIRED_STAGES:
            if req_stage in baseline_stages and req_stage not in observed_by_stage:
                expected_rows = float(
                    baseline_stages[req_stage].get("rows_processed", {}).get("mean", 0.0)
                )
                stage_findings.append(
                    {
                        "stage": req_stage,
                        "anomaly_type": "MISSING_PIPELINE_OUTPUT",
                        "affected_metric": "rows_processed",
                        "observed_value": 0,
                        "baseline_value": round(expected_rows, 2),
                        "threshold": round(expected_rows * 0.5, 2),
                        "severity": "CRITICAL",
                        "severity_hint": "HIGH",
                        "explanation": f"Expected stage '{req_stage}' is missing from pipeline metrics.",
                    }
                )

        # 2. Check each observed stage against baseline ranges
        for stage, record in observed_by_stage.items():
            if stage not in baseline_stages:
                continue

            stage_base = baseline_stages[stage]

            # 2a. Throughput / rows_processed drop
            if "rows_processed" in stage_base:
                exp_rows = float(stage_base["rows_processed"]["mean"])
                std_rows = float(stage_base["rows_processed"]["std"])
                obs_rows = float(record.get("rows_processed", 0))
                drop_floor = max(
                    0.0,
                    min(exp_rows * 0.75, exp_rows - self.z_threshold * max(std_rows, 2.0)),
                )
                if exp_rows > 0 and (obs_rows == 0 or obs_rows < drop_floor):
                    sev = "CRITICAL" if obs_rows == 0 else "ANOMALY"
                    sev_hint = "CRITICAL" if obs_rows == 0 else "HIGH"
                    stage_findings.append(
                        {
                            "stage": stage,
                            "anomaly_type": "THROUGHPUT_DROP",
                            "affected_metric": "rows_processed",
                            "observed_value": int(obs_rows),
                            "baseline_value": round(exp_rows, 2),
                            "threshold": round(drop_floor, 2),
                            "severity": sev,
                            "severity_hint": sev_hint,
                            "explanation": (
                                f"Stage '{stage}' processed {int(obs_rows)} rows, below baseline "
                                f"{round(exp_rows, 2)} (threshold={round(drop_floor, 2)})."
                            ),
                        }
                    )

            # 2b. Error rate spike (tolerance prevents small noise from triggering)
            if "error_rate" in stage_base:
                exp_err = float(stage_base["error_rate"]["mean"])
                std_err = float(stage_base["error_rate"]["std"])
                obs_err = float(record.get("error_rate", 0.0))
                err_ceiling = max(exp_err + 0.15, exp_err + self.z_threshold * max(std_err, 0.02))
                if obs_err > err_ceiling:
                    sev = "CRITICAL" if obs_err >= 0.8 else "ANOMALY"
                    sev_hint = "CRITICAL" if obs_err >= 0.8 else "HIGH"
                    stage_findings.append(
                        {
                            "stage": stage,
                            "anomaly_type": "ERROR_RATE_SPIKE",
                            "affected_metric": "error_rate",
                            "observed_value": round(obs_err, 4),
                            "baseline_value": round(exp_err, 4),
                            "threshold": round(err_ceiling, 4),
                            "severity": sev,
                            "severity_hint": sev_hint,
                            "explanation": (
                                f"Stage '{stage}' error_rate={round(obs_err, 4)} exceeded "
                                f"threshold={round(err_ceiling, 4)} (baseline={round(exp_err, 4)})."
                            ),
                        }
                    )

            # 2c. Processing latency anomaly (duration_seconds / processing_latency_ms)
            if "duration_seconds" in stage_base:
                exp_dur = float(stage_base["duration_seconds"]["mean"])
                std_dur = float(stage_base["duration_seconds"]["std"])
                obs_dur = float(record.get("duration_seconds", 0.0))
                dur_ceiling = max(
                    exp_dur * 2.5,
                    exp_dur + self.z_threshold * max(std_dur, 0.35),
                    exp_dur + 1.5,
                )
                if obs_dur > dur_ceiling:
                    stage_findings.append(
                        {
                            "stage": stage,
                            "anomaly_type": "PROCESSING_LATENCY",
                            "affected_metric": "processing_latency_ms",
                            "observed_value": round(obs_dur * 1000.0, 2),
                            "baseline_value": round(exp_dur * 1000.0, 2),
                            "threshold": round(dur_ceiling * 1000.0, 2),
                            "severity": "ANOMALY",
                            "severity_hint": "MEDIUM",
                            "explanation": (
                                f"Stage '{stage}' latency {round(obs_dur * 1000.0, 2)}ms exceeded "
                                f"threshold {round(dur_ceiling * 1000.0, 2)}ms."
                            ),
                        }
                    )

            # 2d. Database write latency anomaly
            if stage == "store" and "database_write_latency_ms" in stage_base:
                exp_db = float(stage_base["database_write_latency_ms"]["mean"])
                std_db = float(stage_base["database_write_latency_ms"]["std"])
                obs_db = float(record.get("database_write_latency_ms", 0.0))
                db_ceiling = max(exp_db * 3.0, exp_db + self.z_threshold * max(std_db, 100.0), 1500.0)
                if obs_db > db_ceiling:
                    stage_findings.append(
                        {
                            "stage": stage,
                            "anomaly_type": "DATABASE_LATENCY",
                            "affected_metric": "database_write_latency_ms",
                            "observed_value": round(obs_db, 2),
                            "baseline_value": round(exp_db, 2),
                            "threshold": round(db_ceiling, 2),
                            "severity": "WARNING",
                            "severity_hint": "MEDIUM",
                            "explanation": (
                                f"Database write latency {round(obs_db, 2)}ms exceeded "
                                f"threshold {round(db_ceiling, 2)}ms."
                            ),
                        }
                    )

        if not stage_findings:
            self._consecutive_hits = 0
            return DetectionResult(
                is_anomaly=False,
                signal=None,
                anomalous_stages=[],
                summary="All pipeline stages within normal baseline ranges.",
                severity="NORMAL",
                explanation="All observed metrics are within normal baseline tolerance.",
                timestamp=now_iso,
            )

        self._consecutive_hits += 1
        if self._consecutive_hits < self.consecutive_required:
            return DetectionResult(
                is_anomaly=False,
                signal=None,
                anomalous_stages=[],
                summary="Observation flagged as WARNING; awaiting consecutive confirmation.",
                severity="WARNING",
                explanation=(
                    f"Consecutive abnormal checks: {self._consecutive_hits}/{self.consecutive_required}."
                ),
                timestamp=now_iso,
            )

        severity_rank = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1, "UNKNOWN": 0}
        primary = max(stage_findings, key=lambda item: severity_rank.get(item["severity_hint"], 0))
        anomalous_stages = list(dict.fromkeys(item["stage"] for item in stage_findings))

        observations: list[dict[str, Any]] = []
        for item in stage_findings[:5]:
            metric_label = (
                item["affected_metric"]
                if item["stage"] == primary["stage"]
                else f"{item['stage']}.{item['affected_metric']}"
            )
            observations.append(
                {
                    "metric": metric_label,
                    "observed_value": item["observed_value"],
                    "expected_value": item["baseline_value"],
                }
            )

        raw_fault = next(
            (m.get("fault_type") for m in current_metrics if m.get("fault_type") not in (None, "none", "NORMAL")),
            "none",
        )
        fault_enum = canonical_fault_name(raw_fault) if raw_fault != "none" else "UNKNOWN"

        signal: dict[str, Any] = {
            "schema_version": "1.0",
            "incident_id": resolved_incident_id,
            "timestamp": now_iso,
            "status": "OPEN",
            "source": "monitoring",
            "pipeline": pipeline_name,
            "stage": primary["stage"],
            "pipeline_stage": STAGE_TO_PIPELINE_STAGE.get(primary["stage"], primary["stage"].upper()),
            "signal_type": "anomaly",
            "anomaly_type": primary["anomaly_type"],
            "severity_hint": primary["severity_hint"],
            "description": primary["explanation"],
            "affected_metric": primary["affected_metric"],
            "observed_value": primary["observed_value"],
            "baseline_value": primary["baseline_value"],
            "threshold": primary["threshold"],
            "fault_type": fault_enum,
            "observations": observations,
            "evidence": {
                "logs": "data/logs/events.jsonl",
                "metrics": "data/metrics/metrics.jsonl",
            },
            "data_sources": [
                "data/logs/events.jsonl",
                "data/metrics/metrics.jsonl",
            ],
            "related_sources": ["logs", "metrics", "changes", "dependencies"],
        }

        return DetectionResult(
            is_anomaly=True,
            signal=signal,
            anomalous_stages=anomalous_stages,
            summary=f"Anomaly detected in stage(s): {', '.join(anomalous_stages)} (severity_hint={primary['severity_hint']})",
            anomaly_type=primary["anomaly_type"],
            affected_metric=primary["affected_metric"],
            observed_value=float(primary["observed_value"]),
            baseline_value=float(primary["baseline_value"]),
            threshold=float(primary["threshold"]),
            severity=primary["severity"],
            explanation=primary["explanation"],
            timestamp=now_iso,
        )


def write_signal(signal: dict[str, Any], path: Path = config.DEFAULT_SIGNAL_PATH) -> None:
    """Atomically write an incident signal JSON file to avoid partial reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".signal_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(signal, handle, indent=2)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
