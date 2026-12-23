"""PERSON 2 PLACEHOLDER: AI Agent Orchestrator.

Responsibilities (Person 2):
- Read incident signals from outputs/incidents/signal.json.
- Invoke read-only tools to gather evidence.
- Generate and evaluate root-cause hypotheses.
- Produce evidence.json and diagnosis.json matching the Person 2 -> Person 3 contract.
"""

from __future__ import annotations

from typing import Any


class InvestigationAgent:
    """Placeholder orchestrator for Person 2 AI incident investigation."""

    def __init__(self, llm_client: Any | None = None) -> None:
        self.llm_client = llm_client

    def investigate(self, signal: dict[str, Any]) -> dict[str, Any]:
        """Investigate an incident signal and return a diagnosis dictionary.

        TODO (Person 2): Implement multi-step read-only investigation workflow.
        """
        raise NotImplementedError(
            "Person 2 TODO: InvestigationAgent.investigate() is not implemented yet. "
            f"Received signal for incident_id={signal.get('incident_id')}."
        )
