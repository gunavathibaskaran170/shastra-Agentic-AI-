"""PERSON 3 MODULE (Interface + Core Evidence Store): Evidence Registry.

Stores retrieved evidence items, enforces deduplication/immutability, records an
audit trail (in-memory and optionally persisted as JSONL), and validates
evidence IDs against retrieved records.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _fingerprint(item: dict[str, Any]) -> str:
    key = (
        str(item.get("source_type", "")),
        str(item.get("source_record_id", "")),
        str(item.get("observation", "")),
    )
    return sha256("|".join(key).encode("utf-8")).hexdigest()[:16]


class EvidenceStore:
    """Registry of retrieved evidence items with deduplication and audit trail."""

    def __init__(
        self,
        items: list[dict[str, Any]] | None = None,
        audit_path: Path | None = None,
    ) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        self._fingerprints: dict[str, str] = {}
        self._audit_log: list[dict[str, Any]] = []
        self._audit_path: Path | None = Path(audit_path) if audit_path is not None else None
        if items:
            self.add_many(items)

    def _record_audit(self, action: str, evidence_id: str, details: str = "") -> None:
        entry = {
            "timestamp": _utc_now_iso(),
            "action": action,
            "evidence_id": evidence_id,
            "details": details,
        }
        self._audit_log.append(entry)
        if self._audit_path is not None:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self._audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def add(self, item: dict[str, Any]) -> None:
        """Add a single evidence item after checking required fields and deduplication."""
        ev_id = item.get("evidence_id")
        if not ev_id or not isinstance(ev_id, str):
            raise ValueError("Evidence item must include a non-empty string 'evidence_id'")
        if not item.get("retrieved", False):
            raise ValueError(f"Evidence '{ev_id}' must have retrieved=True to be stored")

        # Preserve immutability: never overwrite an already-registered evidence ID.
        if ev_id in self._items:
            self._record_audit("DUPLICATE_ID_IGNORED", ev_id, "Retained original stored record")
            return

        fp = _fingerprint(item)
        if item.get("source_record_id") and fp in self._fingerprints:
            existing_id = self._fingerprints[fp]
            self._record_audit(
                "DUPLICATE_CONTENT_IGNORED",
                ev_id,
                f"Matches existing record '{existing_id}'",
            )
            return

        stored = dict(item)
        self._items[ev_id] = stored
        self._fingerprints[fp] = ev_id
        self._record_audit(
            "ADDED",
            ev_id,
            f"source_type={stored.get('source_type', 'UNKNOWN')}",
        )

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

    def audit_trail(self) -> list[dict[str, Any]]:
        """Return a copy of the in-memory audit trail."""
        return [dict(entry) for entry in self._audit_log]

    @classmethod
    def from_json_file(cls, path: Path, audit_path: Path | None = None) -> "EvidenceStore":
        """Load evidence items from a JSON file."""
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Evidence JSON must be a list of evidence objects")
        return cls(data, audit_path=audit_path)
