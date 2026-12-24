"""PERSON 2 MODULE: AI Agent Orchestrator with deterministic evidence fallback."""

from __future__ import annotations

import json
from typing import Any

import config
from app.agent.hypotheses import generate_hypotheses
from app.agent.llm_client import LLMClient
from app.investigation.diagnosis import build_diagnosis
from app.investigation.evidence_collector import collect_evidence
from app.investigation.timeline import build_timeline
from app.verification.claim_validator import validate_diagnosis_claims
from app.verification.evidence_store import EvidenceStore


class InvestigationAgent:
    """Orchestrates read-only evidence collection, hypothesis ranking, and diagnosis."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client or LLMClient()

    def investigate(self, signal: dict[str, Any]) -> dict[str, Any]:
        """Investigate an incident signal and return a validated diagnosis dictionary."""
        evidence = collect_evidence(signal)
        timeline = build_timeline(evidence)
        hypotheses = generate_hypotheses(signal, evidence)

        mode = "LLM_ASSISTED" if self.llm_client.is_configured() else "DETERMINISTIC_EVIDENCE_FALLBACK"
        diagnosis = build_diagnosis(
            signal=signal,
            evidence=evidence,
            hypotheses=hypotheses,
            timeline=timeline,
            investigation_mode=mode,
        )

        store = EvidenceStore(evidence)
        validation = validate_diagnosis_claims(diagnosis, store)
        diagnosis["validation"] = {
            "is_valid": validation.is_valid,
            "errors": validation.errors,
        }

        config.INCIDENTS_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        config.DEFAULT_EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        config.DEFAULT_DIAGNOSIS_PATH.write_text(json.dumps(diagnosis, indent=2), encoding="utf-8")
        return diagnosis
