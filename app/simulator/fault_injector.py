"""Fault injection utilities for the simulated order and revenue pipeline (Person 1).

Supports normal mode and five realistic fault scenarios (accepting both
snake_case and UPPER_CASE names):
1. missing_column / MISSING_COLUMN
2. db_connection_failure / DATABASE_CONNECTION_FAILURE
3. api_timeout / API_TIMEOUT
4. slow_processing / SLOW_PROCESSING
5. invalid_input / UNEXPECTED_INPUT
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SUPPORTED_FAULTS: tuple[str, ...] = (
    "missing_column",
    "db_connection_failure",
    "api_timeout",
    "slow_processing",
    "invalid_input",
)

FAULT_ALIASES: dict[str, str] = {
    "normal": "none",
    "none": "none",
    "missing_column": "missing_column",
    "db_connection_failure": "db_connection_failure",
    "database_connection_failure": "db_connection_failure",
    "api_timeout": "api_timeout",
    "slow_processing": "slow_processing",
    "invalid_input": "invalid_input",
    "unexpected_input": "invalid_input",
}

CANONICAL_FAULT_NAMES: dict[str, str] = {
    "none": "NORMAL",
    "missing_column": "MISSING_COLUMN",
    "db_connection_failure": "DATABASE_CONNECTION_FAILURE",
    "api_timeout": "API_TIMEOUT",
    "slow_processing": "SLOW_PROCESSING",
    "invalid_input": "UNEXPECTED_INPUT",
}


class SimulatedFaultError(RuntimeError):
    """Raised when an injected fault causes a pipeline stage to fail."""

    def __init__(self, service: str, stage: str, message: str) -> None:
        super().__init__(message)
        self.service = service
        self.stage = stage


@dataclass(frozen=True)
class FaultConfig:
    """Configuration controlling which fault (if any) is active for a run."""

    fault_type: str = "none"
    slow_delay_seconds: float = 4.8

    def is_active(self) -> bool:
        """Return True if a fault scenario is enabled."""
        return validate_fault_type(self.fault_type) != "none"


def list_supported_faults() -> tuple[str, ...]:
    """Return the tuple of supported fault scenario names."""
    return SUPPORTED_FAULTS


def validate_fault_type(fault_type: str | None) -> str:
    """Normalize and validate a fault type string (supports both snake_case and UPPER_CASE)."""
    key = (fault_type or "none").strip().lower()
    if key not in FAULT_ALIASES:
        supported = ", ".join(SUPPORTED_FAULTS)
        raise ValueError(f"Unsupported fault type '{fault_type}'. Choose 'none' or one of: {supported}")
    return FAULT_ALIASES[key]


def canonical_fault_name(fault_type: str | None) -> str:
    """Return the UPPER_CASE Person 1 fault enum name."""
    normalized = validate_fault_type(fault_type)
    return CANONICAL_FAULT_NAMES[normalized]


class FaultInjector:
    """Applies controlled fault symptoms to pipeline stages."""

    def __init__(self, fault_type: str | None = "none", slow_delay_seconds: float = 4.8) -> None:
        self.fault_type = validate_fault_type(fault_type)
        self.canonical_name = canonical_fault_name(self.fault_type)
        self.slow_delay_seconds = float(slow_delay_seconds)

    @property
    def is_fault_mode(self) -> bool:
        """Whether the injector is running in fault-injection mode."""
        return self.fault_type != "none"

    def mutate_orders(self, orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Apply data-level faults (missing column or unexpected input) to order records."""
        if self.fault_type == "missing_column":
            mutated: list[dict[str, Any]] = []
            for order in orders:
                copy_order = dict(order)
                copy_order.pop("customer_region", None)
                mutated.append(copy_order)
            return mutated

        if self.fault_type == "invalid_input":
            mutated = []
            for idx, order in enumerate(orders):
                copy_order = dict(order)
                if idx % 2 == 0:
                    copy_order["quantity"] = -5
                    copy_order["unit_price"] = "NaN"
                else:
                    copy_order["order_id"] = None
                    copy_order["currency"] = "INVALID_CCY"
                mutated.append(copy_order)
            return mutated

        return orders

    def check_stage(self, stage: str) -> float:
        """Check for stage-level operational faults.

        Returns extra simulated latency in seconds for slow_processing,
        or raises SimulatedFaultError for operational failures.
        """
        if self.fault_type == "api_timeout" and stage == "transform":
            raise SimulatedFaultError(
                service="tax-enrichment-client",
                stage="transform",
                message="Upstream tax-rate API request timed out after 5000ms (HTTP 504)",
            )

        if self.fault_type == "db_connection_failure" and stage == "store":
            raise SimulatedFaultError(
                service="sqlite-order-writer",
                stage="store",
                message="Unable to acquire database connection: connection refused on orders.db",
            )

        if self.fault_type == "slow_processing" and stage in ("transform", "calculate_revenue"):
            return self.slow_delay_seconds

        return 0.0
