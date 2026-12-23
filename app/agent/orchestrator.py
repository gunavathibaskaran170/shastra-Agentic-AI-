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

try:
    from app.security.masking import mask_record
except ImportError:
    mask_record = None


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class InvestigationAgent:
    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client if llm_client is not None else LLMClient()

    def investigate(self, signal: dict[str, Any]) -> dict[str, Any]:
        incident_id = signal.get("incident_id")
        if not isinstance(incident_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", incident_id):
            raise ValueError("A valid incident_id is required")
        trace: list[dict[str, Any]] = [{"step": "signal_received"}]
        hypotheses = generate_hypotheses(signal)
        trace.append({"step": "hypotheses_generated", "hypothesis_ids": [h["hypothesis_id"] for h in hypotheses]})
        evidence = collect_evidence(signal, trace)
        evaluated = evaluate_hypotheses(signal, evidence, hypotheses)
        trace.append({"step": "hypotheses_evaluated", "results": [
            {key: h[key] for key in ("hypothesis_id", "status", "supporting_evidence_ids", "contradicting_evidence_ids")}
            for h in evaluated
        ]})
        preferred: str | None = None
        llm_mode = "offline_fallback"
        if self.llm_client.is_configured() and mask_record is not None:
            try:
                prompt = build_investigation_prompt(mask_record(signal), mask_record(evidence))
                supported = [h for h in evaluated if h["status"] == "SUPPORTED"]
                prompt += "\n" + json.dumps(mask_record({"supported_hypotheses": supported}))
                result = self.llm_client.generate(SYSTEM_PROMPT, prompt)
                candidate = result.get("preferred_hypothesis_id")
                if result.get("mode") == "gemini" and (
                    candidate is None or any(h["hypothesis_id"] == candidate for h in supported)
                ):
                    llm_mode = "gemini"
                    preferred = candidate
            except Exception:
                pass
        trace.append({"step": "llm_ranking", "llm_mode": llm_mode})
        diagnosis = build_diagnosis(signal, evidence, hypotheses, build_timeline(evidence), preferred)
        trace.append({"step": "final_diagnosis", "status": diagnosis["root_cause"]["status"],
                      "evidence_ids": diagnosis["root_cause"]["evidence_ids"],
                      "missing_fact_count": len(diagnosis["missing_information"])})
        _write_json(config.DEFAULT_EVIDENCE_PATH, evidence)
        _write_json(config.DEFAULT_DIAGNOSIS_PATH, diagnosis)
        _write_json(config.TRACES_OUTPUT_DIR / f"{incident_id}.json", {
            "incident_id": incident_id, "llm_mode": llm_mode, "steps": trace
        })
        return diagnosis
