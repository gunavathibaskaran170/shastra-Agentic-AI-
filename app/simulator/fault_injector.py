"""Fault injection utilities for the simulated order and revenue pipeline.

Supports normal mode and five realistic fault scenarios:
1. missing_column: Schema mismatch (drops a required column before transform).
2. db_connection_failure: Simulates a database connection failure during storage.
3. api_timeout: Simulates an external enrichment API timeout.
4. slow_processing: Simulates severe processing latency without full failure.
5. invalid_input: Injects malformed/unexpected order records into input data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

FaultType = Literal[
    "none",
    "missing_column",
    "db_connection_failure",
    "api_timeout",
    "slow_processing",
    "invalid_input",
]

SUPPORTED_FAULTS: tuple[str, ...] = (
    "missing_column",
    "db_connection_failure",
    "api_timeout",
    "slow_processing",
    "invalid_input",
)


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
    severity_factor: float = 1.0

    def is_active(self) -> bool:
        """Return True if a fault scenario is enabled."""
        return self.fault_type != "none"


def list_supported_faults() -> tuple[str, ...]:
    """Return the tuple of supported fault scenario names."""
    return SUPPORTED_FAULTS


def validate_fault_type(fault_type: str | None) -> str:
    """Normalize and validate a fault type string."""
    normalized = (fault_type or "none").strip().lower()
    if normalized != "none" and normalized not in SUPPORTED_FAULTS:
        supported = ", ".join(SUPPORTED_FAULTS)
        raise ValueError(f"Unsupported fault type '{fault_type}'. Choose 'none' or one of: {supported}")
    return normalized


class FaultInjector:
    """Applies controlled fault symptoms to pipeline stages."""

    def __init__(self, fault_type: str | None = "none") -> None:
        self.fault_type = validate_fault_type(fault_type)

    @property
    def is_fault_mode(self) -> bool:
        """Whether the injector is running in fault-injection mode."""
        return self.fault_type != "none"

    def mutate_orders(self, orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Apply data-level faults (missing column or invalid input) to order records."""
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
            return 4.8

        return 0.0
