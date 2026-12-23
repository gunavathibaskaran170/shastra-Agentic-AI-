"""End-to-end integration tests for CLI workflow and data contract validation."""

from __future__ import annotations

import json

import config
import run as cli_run
from scripts.validate_data import validate_logs_jsonl, validate_metrics_jsonl, validate_signal_json


def test_end_to_end_normal_and_fault_run() -> None:
    # 1. Run normal mode with baseline setup
    exit_code_normal = cli_run.main(["--setup-baseline", "--fault", "none", "--orders", "100"])
    assert exit_code_normal == 0
    assert validate_logs_jsonl(config.DEFAULT_LOGS_PATH) == []
    assert validate_metrics_jsonl(config.DEFAULT_METRICS_PATH) == []

    # 2. Run fault-injection mode (missing_column)
    exit_code_fault = cli_run.main(
        ["--fault", "missing_column", "--orders", "100", "--incident-id", "INC-INT-001"]
    )
    assert exit_code_fault == 0
    assert config.DEFAULT_SIGNAL_PATH.exists()
    assert validate_signal_json(config.DEFAULT_SIGNAL_PATH) == []

    signal = json.loads(config.DEFAULT_SIGNAL_PATH.read_text(encoding="utf-8"))
    assert signal["incident_id"] == "INC-INT-001"
    assert signal["pipeline"] == config.PIPELINE_NAME
    assert "root_cause" not in signal
