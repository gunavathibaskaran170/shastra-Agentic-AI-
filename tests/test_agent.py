"""Tests for Person 2 AI investigation agent, read-only tools, and optional LLM defaults."""

from __future__ import annotations

from app.agent.llm_client import LLMClient
from app.agent.orchestrator import InvestigationAgent
from app.tools.read_logs import read_logs


def test_person2_investigation_and_read_only_tools() -> None:
    logs = read_logs(limit=10)
    assert isinstance(logs, list)

    agent = InvestigationAgent()
    diagnosis = agent.investigate(
        {
            "incident_id": "INC-TEST-AGENT",
            "timestamp": "2026-12-23T12:00:00Z",
            "severity_hint": "HIGH",
            "anomaly_type": "HUB_CONGESTION_LATENCY",
            "description": "Sorting latency spike detected",
        }
    )
    assert diagnosis["incident_id"] == "INC-TEST-AGENT"
    assert diagnosis["investigation_mode"] == "DETERMINISTIC_EVIDENCE_FALLBACK"
    assert "root_cause" in diagnosis
    assert "validation" in diagnosis


def test_llm_client_optional_by_default() -> None:
    client = LLMClient(provider="none")
    assert client.is_configured() is False
