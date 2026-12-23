"""PERSON 3 MODULE (Interface + Core Evidence Store): Evidence Registry.

Stores retrieved evidence items and validates evidence IDs against retrieved records.
TODO (Person 3): Add persistent audit trail and deduplication rules.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class EvidenceStore:
    """In-memory registry of retrieved evidence items for an incident."""

    def __init__(self, items: list[dict[str, Any]] | None = None) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        if items:
            self.add_many(items)

    def add(self, item: dict[str, Any]) -> None:
        """Add a single evidence item after checking required fields."""
        ev_id = item.get("evidence_id")
        if not ev_id or not isinstance(ev_id, str):
            raise ValueError("Evidence item must include a non-empty string 'evidence_id'")
        if not item.get("retrieved", False):
            raise ValueError(f"Evidence '{ev_id}' must have retrieved=True to be stored")
        self._items[ev_id] = dict(item)

    def add_many(self, items: list[dict[str, Any]]) -> None:
        """Register multiple evidence items."""
        for item in items:
            self.add(item)

    def exists(self, evidence_id: str) -> bool:
        """Return True if evidence_id was actually retrieved and stored."""
        return evidence_id in self._items

    def validate_ids(self, evidence_ids: list[str]) -> tuple[bool, list[str]]:
        """Validate a list of evidence IDs; returns (all_valid, missing_ids)."""
        missing = [ev_id for ev_id in evidence_ids if not self.exists(ev_id)]
        return len(missing) == 0, missing

    def all_items(self) -> list[dict[str, Any]]:
        """Return all stored evidence items."""
        return list(self._items.values())

    @classmethod
    def from_json_file(cls, path: Path) -> "EvidenceStore":
        """Load evidence items from a JSON file."""
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Evidence JSON must be a list of evidence objects")
        return cls(data)
