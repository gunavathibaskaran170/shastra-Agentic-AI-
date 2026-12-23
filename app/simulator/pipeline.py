"""Simulated Order and Revenue Processing Pipeline.

Workflow stages:
1. Generate sample orders (at least 100 by default)
2. Ingest orders
3. Validate incoming data
4. Transform order data
5. Calculate revenue
6. Store processed records in SQLite
7. Emit structured JSONL logs and metrics
"""

from __future__ import annotations

import random
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import config
from app.simulator.fault_injector import FaultInjector, SimulatedFaultError
from app.simulator.metrics_generator import TelemetryCollector, utc_now_iso

REGIONS: tuple[str, ...] = ("APAC", "NA", "EMEA", "LATAM")
CURRENCIES: tuple[str, ...] = ("USD", "EUR", "INR")
TAX_RATES: dict[str, float] = {
    "APAC": 0.18,
    "NA": 0.08,
    "EMEA": 0.20,
    "LATAM": 0.15,
}
REQUIRED_ORDER_FIELDS: tuple[str, ...] = (
    "order_id",
    "customer_id",
    "customer_region",
    "quantity",
    "unit_price",
    "currency",
    "created_at",
)


@dataclass
class PipelineRunResult:
    """Summary of a single simulated pipeline execution."""

    pipeline: str
    fault_type: str
    orders_generated: int
    valid_orders: int
    transformed_orders: int
    stored_orders: int
    total_revenue: float
    status: str
    logs_path: Path
    metrics_path: Path
    db_path: Path
    stage_metrics: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def generate_sample_orders(
    count: int = 100,
    seed: int | None = 42,
    base_time: datetime | None = None,
) -> list[dict[str, Any]]:
    """Generate realistic sample order records."""
    if count < 1:
        raise ValueError("count must be at least 1")

    rng = random.Random(seed)
    start_dt = base_time or datetime.now(timezone.utc)
    orders: list[dict[str, Any]] = []

    for idx in range(1, count + 1):
        region = rng.choice(REGIONS)
        currency = rng.choice(CURRENCIES)
        created_at = utc_now_iso(start_dt - timedelta(seconds=(count - idx) * 2))
        orders.append(
            {
                "order_id": f"ORD-{idx:05d}",
                "customer_id": f"CUST-{rng.randint(1000, 9999)}",
                "customer_region": region,
                "quantity": rng.randint(1, 10),
                "unit_price": round(rng.uniform(15.0, 250.0), 2),
                "currency": currency,
                "created_at": created_at,
            }
        )
    return orders


def validate_orders(orders: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate incoming order records and return (valid_orders, error_messages)."""
    valid: list[dict[str, Any]] = []
    errors: list[str] = []

    for idx, order in enumerate(orders):
        order_ref = order.get("order_id") or f"index={idx}"
        if not order.get("order_id") or not isinstance(order.get("order_id"), str):
            errors.append(f"Order {order_ref}: missing or invalid order_id")
            continue

        qty = order.get("quantity")
        price = order.get("unit_price")
        currency = order.get("currency")

        if not isinstance(qty, (int, float)) or qty <= 0:
            errors.append(f"Order {order_ref}: invalid quantity '{qty}'")
            continue

        if not isinstance(price, (int, float)) or price <= 0:
            errors.append(f"Order {order_ref}: invalid unit_price '{price}'")
            continue

        if currency not in CURRENCIES:
            errors.append(f"Order {order_ref}: unsupported currency '{currency}'")
            continue

        valid.append(order)

    return valid, errors


def transform_orders(orders: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Transform validated orders by adding tax_rate and normalized fields."""
    transformed: list[dict[str, Any]] = []
    errors: list[str] = []

    for order in orders:
        if "customer_region" not in order:
            errors.append(
                f"Order {order.get('order_id', 'unknown')}: Column customer_region not found"
            )
            continue

        region = order["customer_region"]
        if region not in TAX_RATES:
            errors.append(
                f"Order {order.get('order_id', 'unknown')}: Unknown customer_region '{region}'"
            )
            continue

        transformed_record = dict(order)
        transformed_record["tax_rate"] = TAX_RATES[region]
        transformed.append(transformed_record)

    return transformed, errors


def calculate_revenue(orders: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float]:
    """Calculate subtotal, tax, and total revenue for each transformed order."""
    enriched: list[dict[str, Any]] = []
    total_revenue = 0.0

    for order in orders:
        subtotal = round(float(order["quantity"]) * float(order["unit_price"]), 2)
        tax_amount = round(subtotal * float(order["tax_rate"]), 2)
        total_amount = round(subtotal + tax_amount, 2)
        total_revenue = round(total_revenue + total_amount, 2)

        record = dict(order)
        record["subtotal"] = subtotal
        record["tax_amount"] = tax_amount
        record["total_amount"] = total_amount
        enriched.append(record)

    return enriched, total_revenue


def store_orders_sqlite(orders: list[dict[str, Any]], db_path: Path) -> int:
    """Persist processed revenue records to a local SQLite database."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_orders (
                order_id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                customer_region TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                unit_price REAL NOT NULL,
                currency TEXT NOT NULL,
                tax_rate REAL NOT NULL,
                subtotal REAL NOT NULL,
                tax_amount REAL NOT NULL,
                total_amount REAL NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.executemany(
            """
            INSERT OR REPLACE INTO processed_orders (
                order_id, customer_id, customer_region, quantity, unit_price,
                currency, tax_rate, subtotal, tax_amount, total_amount, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["order_id"],
                    row["customer_id"],
                    row["customer_region"],
                    int(row["quantity"]),
                    float(row["unit_price"]),
                    row["currency"],
                    float(row["tax_rate"]),
                    float(row["subtotal"]),
                    float(row["tax_amount"]),
                    float(row["total_amount"]),
                    row["created_at"],
                )
                for row in orders
            ],
        )
        conn.commit()
    return len(orders)


class OrderRevenuePipeline:
    """Modular simulated pipeline for order ingestion and revenue calculation."""

    def __init__(
        self,
        pipeline_name: str = config.PIPELINE_NAME,
        db_path: Path = config.DEFAULT_DB_PATH,
        logs_path: Path = config.DEFAULT_LOGS_PATH,
        metrics_path: Path = config.DEFAULT_METRICS_PATH,
    ) -> None:
        self.pipeline_name = pipeline_name
        self.db_path = db_path
        self.logs_path = logs_path
        self.metrics_path = metrics_path

    def run(
        self,
        order_count: int = config.DEFAULT_ORDER_COUNT,
        fault_type: str | None = "none",
        seed: int | None = 42,
        append_telemetry: bool = False,
        base_delay: float = 0.05,
    ) -> PipelineRunResult:
        """Execute all pipeline stages in normal or fault-injection mode."""
        injector = FaultInjector(fault_type)
        telemetry = TelemetryCollector(self.pipeline_name)
        run_errors: list[str] = []

        # Stage 1 & 2: Generate and Ingest
        t0 = time.perf_counter()
        raw_orders = generate_sample_orders(count=order_count, seed=seed)
        ingested_orders = injector.mutate_orders(raw_orders)
        ingest_duration = max(base_delay, time.perf_counter() - t0 + 0.12)
        telemetry.add_log(
            service="order-ingestion",
            level="INFO",
            message=f"Ingested {len(ingested_orders)} orders for {self.pipeline_name}",
        )
        telemetry.add_metric(
            stage="ingest",
            rows_processed=len(ingested_orders),
            error_rate=0.0,
            duration_seconds=ingest_duration,
        )

        # Stage 3: Validate
        t1 = time.perf_counter()
        valid_orders, val_errors = validate_orders(ingested_orders)
        val_error_rate = len(val_errors) / max(1, len(ingested_orders))
        val_duration = max(base_delay, time.perf_counter() - t1 + 0.15)
        if val_errors:
            run_errors.extend(val_errors[:5])
            telemetry.add_log(
                service="order-validator",
                level="ERROR",
                message=f"Validation failed for {len(val_errors)}/{len(ingested_orders)} orders: {val_errors[0]}",
            )
        else:
            telemetry.add_log(
                service="order-validator",
                level="INFO",
                message=f"Validated {len(valid_orders)} orders successfully",
            )
        telemetry.add_metric(
            stage="validate",
            rows_processed=len(valid_orders),
            error_rate=val_error_rate,
            duration_seconds=val_duration,
        )

        # Stage 4: Transform
        t2 = time.perf_counter()
        transformed_orders: list[dict[str, Any]] = []
        try:
            extra_delay = injector.check_stage("transform")
            transformed_orders, tx_errors = transform_orders(valid_orders)
            tx_duration = max(base_delay, time.perf_counter() - t2 + 0.25 + extra_delay)
            tx_error_rate = len(tx_errors) / max(1, len(valid_orders)) if valid_orders else 0.0
            if tx_errors:
                run_errors.extend(tx_errors[:5])
                telemetry.add_log(
                    service="order-transformer",
                    level="ERROR",
                    message=f"Transform stage errors ({len(tx_errors)}): {tx_errors[0]}",
                )
            elif extra_delay > 0:
                telemetry.add_log(
                    service="order-transformer",
                    level="WARN",
                    message=f"Transform stage completed slowly in {tx_duration:.2f}s",
                )
            else:
                telemetry.add_log(
                    service="order-transformer",
                    level="INFO",
                    message=f"Transformed {len(transformed_orders)} orders",
                )
            telemetry.add_metric(
                stage="transform",
                rows_processed=len(transformed_orders),
                error_rate=tx_error_rate,
                duration_seconds=tx_duration,
            )
        except SimulatedFaultError as exc:
            run_errors.append(str(exc))
            tx_duration = max(base_delay, time.perf_counter() - t2 + 5.0)
            telemetry.add_log(service=exc.service, level="ERROR", message=str(exc))
            telemetry.add_metric(
                stage="transform",
                rows_processed=0,
                error_rate=1.0,
                duration_seconds=tx_duration,
            )

        # Stage 5: Calculate Revenue
        t3 = time.perf_counter()
        extra_calc_delay = injector.check_stage("calculate_revenue")
        revenue_orders, total_revenue = calculate_revenue(transformed_orders)
        calc_duration = max(base_delay, time.perf_counter() - t3 + 0.18 + extra_calc_delay)
        calc_error_rate = 1.0 if (len(valid_orders) > 0 and len(revenue_orders) == 0) else 0.0
        telemetry.add_log(
            service="revenue-calculator",
            level="INFO" if revenue_orders else "WARN",
            message=f"Calculated revenue for {len(revenue_orders)} orders (total={total_revenue:.2f})",
        )
        telemetry.add_metric(
            stage="calculate_revenue",
            rows_processed=len(revenue_orders),
            error_rate=calc_error_rate,
            duration_seconds=calc_duration,
        )

        # Stage 6: Store in SQLite
        t4 = time.perf_counter()
        stored_count = 0
        try:
            injector.check_stage("store")
            stored_count = store_orders_sqlite(revenue_orders, self.db_path)
            store_duration = max(base_delay, time.perf_counter() - t4 + 0.20)
            store_error_rate = 1.0 if (len(valid_orders) > 0 and stored_count == 0) else 0.0
            telemetry.add_log(
                service="sqlite-order-writer",
                level="INFO" if stored_count > 0 else "WARN",
                message=f"Stored {stored_count} processed orders into {self.db_path.name}",
            )
            telemetry.add_metric(
                stage="store",
                rows_processed=stored_count,
                error_rate=store_error_rate,
                duration_seconds=store_duration,
            )
        except SimulatedFaultError as exc:
            run_errors.append(str(exc))
            store_duration = max(base_delay, time.perf_counter() - t4 + 0.5)
            telemetry.add_log(service=exc.service, level="ERROR", message=str(exc))
            telemetry.add_metric(
                stage="store",
                rows_processed=0,
                error_rate=1.0,
                duration_seconds=store_duration,
            )

        # Stage 7: Write JSONL telemetry
        telemetry.write_jsonl(self.logs_path, self.metrics_path, append=append_telemetry)

        status = "FAILED" if run_errors else "SUCCESS"
        return PipelineRunResult(
            pipeline=self.pipeline_name,
            fault_type=injector.fault_type,
            orders_generated=len(raw_orders),
            valid_orders=len(valid_orders),
            transformed_orders=len(transformed_orders),
            stored_orders=stored_count,
            total_revenue=total_revenue,
            status=status,
            logs_path=self.logs_path,
            metrics_path=self.metrics_path,
            db_path=self.db_path,
            stage_metrics=[m.to_dict() for m in telemetry.metrics],
            errors=run_errors,
        )
