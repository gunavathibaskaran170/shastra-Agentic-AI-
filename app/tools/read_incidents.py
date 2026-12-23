"""PERSON 2 PLACEHOLDER: Read-only tool to inspect past incidents."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import config


def read_past_incidents(past_incidents_dir: Path = config.PAST_INCIDENTS_DIR) -> list[dict[str, Any]]:
    """Read-only tool to retrieve historical incident records.

    TODO (Person 2): Implement past incident lookup from data/past_incidents/.
    """
    raise NotImplementedError("Person 2 TODO: read_past_incidents() is not implemented yet.")
