"""Tests verifying Person 2 placeholder interfaces and safe LLM defaults."""

from __future__ import annotations

import pytest

from app.agent.llm_client import LLMClient
from app.agent.orchestrator import InvestigationAgent
from app.tools.read_logs import read_logs


def test_person2_placeholders_raise_not_implemented() -> None:
    agent = InvestigationAgent()
    with pytest.raises(NotImplementedError):
        agent.investigate({"incident_id": "INC-2026-001"})

    with pytest.raises(NotImplementedError):
        read_logs()


def test_llm_client_optional_by_default() -> None:
    client = LLMClient(provider="none")
    assert client.is_configured() is False
