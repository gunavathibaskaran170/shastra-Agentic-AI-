"""PERSON 2 PLACEHOLDER: Read-only tool to inspect service dependencies."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import config


def read_dependencies(dependencies_dir: Path = config.DEPENDENCIES_DIR) -> dict[str, Any]:
    """Read-only tool to retrieve service dependency graphs.

    TODO (Person 2): Implement dependency graph loading from data/dependencies/.
    """
    raise NotImplementedError("Person 2 TODO: read_dependencies() is not implemented yet.")
