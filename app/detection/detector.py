"""Anomaly detector comparing current pipeline metrics against normal baselines.

Produces a Person 1 -> Person 2 incident signal JSON without embedding any
predetermined root cause.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import config
from app.simulator.metrics_generator import utc_now_iso

REQUIRED_STAGES: tuple[str, ...] = ("ingest", "validate", "transform", "calculate_revenue", "store")


@dataclass(frozen=True)
class DetectionResult:
    """Result of running anomaly detection on a set of stage metrics."""

    is_anomaly: bool
    signal: dict[str, Any] | None
    anomalous_stages: list[str]
    summary: str


class AnomalyDetector:
    """Detects abnormal pipeline behaviour while filtering out minor normal jitter."""

    def __init__(self, baseline: dict[str, Any], z_threshold: float = config.ANOMALY_Z_THRESHOLD) -> None:
        self.baseline = baseline
        self.z_threshold = z_threshold

    def detect(
        self,
        current_metrics: list[dict[str, Any]],
        incident_id: str = "INC-2026-001",
    ) -> DetectionResult:
        """Compare current metrics against baseline and return DetectionResult."""
        baseline_stages: dict[str, Any] = self.baseline.get("stages", {})
        pipeline_name = self.baseline.get("pipeline", config.PIPELINE_NAME)

        observed_by_stage = {str(m.get("stage")): m for m in current_metrics}
        stage_anomalies: list[tuple[str, list[dict[str, Any]], str]] = []

        # 1. Check for missing required pipeline output/stages
        for req_stage in REQUIRED_STAGES:
            if req_stage in baseline_stages and req_stage not in observed_by_stage:
                expected_rows = baseline_stages[req_stage].get("rows_processed", {}).get("mean", 0)
                stage_anomalies.append(
                    (
                        req_stage,
                        [
                            {
                                "metric": "rows_processed",
                                "observed_value": 0,
                                "expected_value": expected_rows,
                            }
                        ],
                        "HIGH",
                    )
                )

        # 2. Check each observed stage against baseline ranges
        for stage, record in observed_by_stage.items():
            if stage not in baseline_stages:
                continue

            stage_base = baseline_stages[stage]
            observations: list[dict[str, Any]] = []
            severity = "LOW"

            # Check rows_processed drop (with false-positive tolerance)
            if "rows_processed" in stage_base:
                exp_rows = float(stage_base["rows_processed"]["mean"])
                std_rows = float(stage_base["rows_processed"]["std"])
                obs_rows = float(record.get("rows_processed", 0))
                drop_floor = max(0.0, min(exp_rows * 0.75, exp_rows - self.z_threshold * max(std_rows, 2.0)))
                if exp_rows > 0 and (obs_rows == 0 or obs_rows < drop_floor):
                    observations.append(
                        {
                            "metric": "rows_processed",
                            "observed_value": int(obs_rows),
                            "expected_value": round(exp_rows, 2),
                        }
                    )
                    severity = "CRITICAL" if obs_rows == 0 else "HIGH"

            # Check error_rate spike (tolerance prevents 1-2% noise from triggering)
            if "error_rate" in stage_base:
                exp_err = float(stage_base["error_rate"]["mean"])
                std_err = float(stage_base["error_rate"]["std"])
                obs_err = float(record.get("error_rate", 0.0))
                err_ceiling = max(exp_err + 0.15, exp_err + self.z_threshold * max(std_err, 0.02))
                if obs_err > err_ceiling:
                    observations.append(
                        {
                            "metric": "error_rate",
                            "observed_value": round(obs_err, 4),
                            "expected_value": round(exp_err, 4),
                        }
                    )
                    severity = "CRITICAL" if obs_err >= 0.8 else "HIGH"

            # Check duration_seconds spike (tolerance prevents normal jitter from triggering)
            if "duration_seconds" in stage_base:
                exp_dur = float(stage_base["duration_seconds"]["mean"])
                std_dur = float(stage_base["duration_seconds"]["std"])
                obs_dur = float(record.get("duration_seconds", 0.0))
                dur_ceiling = max(exp_dur * 2.5, exp_dur + self.z_threshold * max(std_dur, 0.35), exp_dur + 1.5)
                if obs_dur > dur_ceiling:
                    observations.append(
                        {
                            "metric": "duration_seconds",
                            "observed_value": round(obs_dur, 4),
                            "expected_value": round(exp_dur, 4),
                        }
                    )
                    if severity == "LOW":
                        severity = "MEDIUM"

            if observations:
                stage_anomalies.append((stage, observations, severity))

        if not stage_anomalies:
            return DetectionResult(
                is_anomaly=False,
                signal=None,
                anomalous_stages=[],
                summary="All pipeline stages within normal baseline ranges.",
            )

        # Pick the earliest / highest-severity stage as primary signal stage
        severity_rank = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1, "UNKNOWN": 0}
        primary_stage, primary_obs, primary_sev = max(
            stage_anomalies,
            key=lambda item: severity_rank.get(item[2], 0),
        )

        # Merge observations if multiple stages failed, keeping primary stage prominent
        all_observations = list(primary_obs)
        if len(stage_anomalies) > 1:
            for stg, obs_list, _ in stage_anomalies:
                if stg != primary_stage:
                    for obs in obs_list:
                        if len(all_observations) < 5:
                            all_observations.append(
                                {
                                    "metric": f"{stg}.{obs['metric']}",
                                    "observed_value": obs["observed_value"],
                                    "expected_value": obs["expected_value"],
                                }
                            )

        signal = {
            "incident_id": incident_id,
            "timestamp": utc_now_iso(),
            "source": "monitoring",
            "pipeline": pipeline_name,
            "stage": primary_stage,
            "signal_type": "anomaly",
            "observations": all_observations,
            "severity_hint": primary_sev,
            "related_sources": ["logs", "metrics", "changes", "dependencies"],
        }

        anomalous_stages = [item[0] for item in stage_anomalies]
        return DetectionResult(
            is_anomaly=True,
            signal=signal,
            anomalous_stages=anomalous_stages,
            summary=f"Anomaly detected in stage(s): {', '.join(anomalous_stages)} (severity_hint={primary_sev})",
        )


def write_signal(signal: dict[str, Any], path: Path = config.DEFAULT_SIGNAL_PATH) -> None:
    """Persist an incident signal JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(signal, handle, indent=2)
