"""PERSON 2 PLACEHOLDER: Final diagnosis assembly."""

from __future__ import annotations

from typing import Any


def build_diagnosis(
    signal: dict[str, Any],
    evidence: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble diagnosis JSON matching the Person 2 -> Person 3 contract.

    TODO (Person 2): Classify failure_domain & severity, select root_cause, list missing_information.
    """
    raise NotImplementedError("Person 2 TODO: build_diagnosis() is not implemented yet.")
