"""AI Agent Orchestrator with deterministic evidence fallback and trace logging."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import config
from app.agent.hypotheses import generate_hypotheses
from app.agent.llm_client import LLMClient
from app.agent.prompts import SYSTEM_PROMPT, build_investigation_prompt
from app.investigation.diagnosis import build_diagnosis, evaluate_hypotheses
from app.investigation.evidence_collector import collect_evidence
from app.investigation.timeline import build_timeline
from app.verification.claim_validator import validate_diagnosis_claims
from app.verification.evidence_store import EvidenceStore

try:
    from app.security.masking import mask_record
except ImportError:
    mask_record = None


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class InvestigationAgent:
    """Orchestrates read-only evidence collection, hypothesis ranking, and diagnosis."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client if llm_client is not None else LLMClient()

    def investigate(self, signal: dict[str, Any]) -> dict[str, Any]:
        """Investigate an incident signal and return a validated diagnosis dictionary."""
        incident_id = signal.get("incident_id")
        if not isinstance(incident_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", incident_id):
            raise ValueError("A valid incident_id is required")

        trace: list[dict[str, Any]] = [{"step": "signal_received"}]
        evidence = collect_evidence(signal, trace)
        timeline = build_timeline(evidence)
        hypotheses = generate_hypotheses(signal, evidence)
        trace.append({"step": "hypotheses_generated", "hypothesis_ids": [h["hypothesis_id"] for h in hypotheses]})

        preferred: str | None = None
        llm_mode = "offline_fallback"
        investigation_mode = "DETERMINISTIC_EVIDENCE_FALLBACK"

        if self.llm_client.is_configured() and mask_record is not None:
            try:
                evaluated_for_llm = evaluate_hypotheses(signal, evidence, hypotheses)
                supported = [h for h in evaluated_for_llm if h.get("status") == "SUPPORTED"]
                prompt = build_investigation_prompt(mask_record(signal), mask_record(evidence))
                prompt += "\n" + json.dumps(mask_record({"supported_hypotheses": supported}))
                result = self.llm_client.generate(SYSTEM_PROMPT, prompt)
                candidate = result.get("preferred_hypothesis_id")
                if result.get("mode") == "gemini" and (
                    candidate is None or any(h["hypothesis_id"] == candidate for h in supported)
                ):
                    llm_mode = "gemini"
                    investigation_mode = "LLM_ASSISTED"
                    preferred = candidate
            except Exception:
                pass
        trace.append({"step": "llm_ranking", "llm_mode": llm_mode})

        diagnosis = build_diagnosis(
            signal=signal,
            evidence=evidence,
            hypotheses=hypotheses,
            timeline=timeline,
            investigation_mode=investigation_mode,
            preferred_hypothesis_id=preferred,
        )

        store = EvidenceStore(evidence)
        validation = validate_diagnosis_claims(diagnosis, store)
        diagnosis["validation"] = {
            "is_valid": validation.is_valid,
            "errors": validation.errors,
        }

        trace.append({
            "step": "final_diagnosis",
            "status": diagnosis["root_cause"]["status"],
            "evidence_ids": diagnosis["root_cause"]["evidence_ids"],
            "missing_fact_count": len(diagnosis["missing_information"]),
        })

        _write_json(config.DEFAULT_EVIDENCE_PATH, evidence)
        _write_json(config.DEFAULT_DIAGNOSIS_PATH, diagnosis)
        _write_json(config.TRACES_OUTPUT_DIR / f"{incident_id}.json", {
            "incident_id": incident_id,
            "llm_mode": llm_mode,
            "steps": trace,
        })
        return diagnosis
