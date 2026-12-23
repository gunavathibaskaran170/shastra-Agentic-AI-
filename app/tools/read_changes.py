"""PERSON 2 PLACEHOLDER: Read-only tool to inspect recent system changes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import config


def read_changes(changes_dir: Path = config.CHANGES_DIR) -> list[dict[str, Any]]:
    """Read-only tool to retrieve recent deployments or config changes.

    TODO (Person 2): Implement change log reading from data/changes/.
    """
    raise NotImplementedError("Person 2 TODO: read_changes() is not implemented yet.")
