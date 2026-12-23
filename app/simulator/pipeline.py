"""Simulated Order and Revenue Processing Pipeline (Person 1).

Workflow stages:
1. Generate sample customer orders (100+ by default)
2. Ingest orders (with duplicate prevention)
3. Validate incoming data
4. Transform raw order data into standardized format
5. Calculate revenue
6. Store processed records in SQLite (orders.db)
7. Emit structured JSONL logs and metrics
"""

from __future__ import annotations

import random
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import config
from app.simulator.fault_injector import FaultInjector, SimulatedFaultError
from app.simulator.metrics_generator import TelemetryCollector, utc_now_iso

REGIONS: tuple[str, ...] = ("APAC", "NA", "EMEA", "LATAM")
CURRENCIES: tuple[str, ...] = ("USD", "EUR", "INR")
PRODUCTS: tuple[str, ...] = ("PROD-101", "PROD-102", "PROD-103", "PROD-104", "PROD-105")
TAX_RATES: dict[str, float] = {
    "APAC": 0.18,
    "NA": 0.08,
    "EMEA": 0.20,
    "LATAM": 0.15,
}
REQUIRED_ORDER_FIELDS: tuple[str, ...] = (
    "order_id",
    "customer_id",
    "product_id",
    "customer_region",
    "quantity",
    "unit_price",
    "total_amount",
    "order_timestamp",
    "order_status",
)


@dataclass
class PipelineRunResult:
    """Summary of a single simulated pipeline execution."""

    pipeline: str
    fault_type: str
    orders_generated: int
    orders_ingested: int
    valid_orders: int
    duplicate_orders: int
    transformed_orders: int
    stored_orders: int
    failed_orders: int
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
    """Generate realistic sample customer order records."""
    if count < 1:
        raise ValueError("count must be at least 1")

    rng = random.Random(seed)
    start_dt = base_time or datetime.now(timezone.utc)
    orders: list[dict[str, Any]] = []

    for idx in range(1, count + 1):
        region = rng.choice(REGIONS)
        currency = rng.choice(CURRENCIES)
        product_id = rng.choice(PRODUCTS)
        quantity = rng.randint(1, 10)
        unit_price = round(rng.uniform(15.0, 250.0), 2)
        total_amount = round(quantity * unit_price, 2)
        order_ts = utc_now_iso(start_dt - timedelta(seconds=(count - idx) * 2))

        orders.append(
            {
                "order_id": f"ORD-{idx:05d}",
                "customer_id": f"CUST-{rng.randint(1000, 9999)}",
                "product_id": product_id,
                "customer_region": region,
                "quantity": quantity,
                "unit_price": unit_price,
                "total_amount": total_amount,
                "currency": currency,
                "order_timestamp": order_ts,
                "order_status": "NEW",
                "created_at": order_ts,
            }
        )
    return orders


def ingest_orders(raw_orders: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Ingest raw orders while preventing duplicate order_ids within a batch."""
    ingested: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    duplicates = 0

    for order in raw_orders:
        order_id = order.get("order_id")
        if isinstance(order_id, str) and order_id:
            if order_id in seen_ids:
                duplicates += 1
                continue
            seen_ids.add(order_id)
        ingested.append(dict(order))

    return ingested, duplicates


def validate_orders(orders: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate incoming order records and return (valid_orders, error_messages)."""
    valid: list[dict[str, Any]] = []
    errors: list[str] = []

    for idx, order in enumerate(orders):
        order_ref = order.get("order_id") or f"index={idx}"
        if not order.get("order_id") or not isinstance(order.get("order_id"), str):
            errors.append(f"Order {order_ref}: missing or invalid order_id")
            continue

        if not order.get("customer_id") or not isinstance(order.get("customer_id"), str):
            errors.append(f"Order {order_ref}: missing or invalid customer_id")
            continue

        qty = order.get("quantity")
        price = order.get("unit_price")
        currency = order.get("currency")

        if isinstance(qty, bool) or not isinstance(qty, (int, float)) or qty <= 0:
            errors.append(f"Order {order_ref}: invalid quantity '{qty}'")
            continue

        if isinstance(price, bool) or not isinstance(price, (int, float)) or price <= 0:
            errors.append(f"Order {order_ref}: invalid unit_price '{price}'")
            continue

        if currency not in CURRENCIES:
            errors.append(f"Order {order_ref}: unsupported currency '{currency}'")
            continue

        valid.append(order)

    return valid, errors


def transform_orders(orders: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Transform validated orders into a standardized format with tax_rate."""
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
        transformed_record["product_id"] = str(order.get("product_id", "PROD-101"))
        transformed_record["order_timestamp"] = str(
            order.get("order_timestamp") or order.get("created_at") or utc_now_iso()
        )
        transformed_record["created_at"] = transformed_record["order_timestamp"]
        transformed_record["tax_rate"] = TAX_RATES[region]
        transformed_record["order_status"] = "TRANSFORMED"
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
        record["order_status"] = "PROCESSED"
        enriched.append(record)

    return enriched, total_revenue


def _ensure_processed_orders_schema(conn: sqlite3.Connection) -> None:
    """Create processed_orders table and add any new columns non-destructively."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS processed_orders (
            order_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            product_id TEXT NOT NULL DEFAULT 'PROD-101',
            customer_region TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            currency TEXT NOT NULL,
            tax_rate REAL NOT NULL,
            subtotal REAL NOT NULL,
            tax_amount REAL NOT NULL,
            total_amount REAL NOT NULL,
            order_status TEXT NOT NULL DEFAULT 'PROCESSED',
            order_timestamp TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    existing_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(processed_orders)").fetchall()
    }
    migrations = {
        "product_id": "TEXT NOT NULL DEFAULT 'PROD-101'",
        "order_status": "TEXT NOT NULL DEFAULT 'PROCESSED'",
        "order_timestamp": "TEXT NOT NULL DEFAULT ''",
    }
    for col_name, col_def in migrations.items():
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE processed_orders ADD COLUMN {col_name} {col_def}")


def store_orders_sqlite(orders: list[dict[str, Any]], db_path: Path) -> int:
    """Persist processed revenue records to a local SQLite database without duplicates."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        _ensure_processed_orders_schema(conn)
        conn.executemany(
            """
            INSERT OR REPLACE INTO processed_orders (
                order_id, customer_id, product_id, customer_region, quantity, unit_price,
                currency, tax_rate, subtotal, tax_amount, total_amount,
                order_status, order_timestamp, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["order_id"],
                    row["customer_id"],
                    row.get("product_id", "PROD-101"),
                    row["customer_region"],
                    int(row["quantity"]),
                    float(row["unit_price"]),
                    row["currency"],
                    float(row["tax_rate"]),
                    float(row["subtotal"]),
                    float(row["tax_amount"]),
                    float(row["total_amount"]),
                    row.get("order_status", "PROCESSED"),
                    row.get("order_timestamp", row["created_at"]),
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
        raw_orders_override: list[dict[str, Any]] | None = None,
        event_callback: Callable[[str, dict[str, Any]], None] | None = None,
        stop_event: threading.Event | None = None,
        stage_delay: float = 0.0,
    ) -> PipelineRunResult:
        """Execute all pipeline stages in normal or fault-injection mode."""
        injector = FaultInjector(fault_type)
        telemetry = TelemetryCollector(self.pipeline_name)
        run_errors: list[str] = []

        def emit(event_name: str, payload: dict[str, Any]) -> None:
            if event_callback is not None:
                event_callback(event_name, payload)

        def check_stopped() -> None:
            if stop_event is not None and stop_event.is_set():
                raise InterruptedError("Simulation stopped by user")

        emit("simulation_started", {"pipeline": self.pipeline_name, "fault_type": injector.fault_type, "order_count": order_count, "timestamp": utc_now_iso()})

        # Stage 1 & 2: Generate and Ingest
        check_stopped()
        emit("stage_started", {"stage": "ingest", "label": "Ingestion", "timestamp": utc_now_iso()})
        t0 = time.perf_counter()
        raw_orders = (
            list(raw_orders_override)
            if raw_orders_override is not None
            else generate_sample_orders(count=order_count, seed=seed)
        )
        for idx, order in enumerate(raw_orders):
            if idx % 10 == 0 or idx == len(raw_orders) - 1:
                emit("order_generated", {"order": order, "index": idx + 1, "total": len(raw_orders)})
        mutated_orders = injector.mutate_orders(raw_orders)
        ingested_orders, duplicate_count = ingest_orders(mutated_orders)
        if stage_delay > 0:
            time.sleep(stage_delay)
        ingest_duration = max(base_delay, time.perf_counter() - t0 + 0.12)
        log_ingest = telemetry.add_log(
            service="order-ingestion",
            level="INFO",
            message=f"Ingested {len(ingested_orders)} orders for {self.pipeline_name} (duplicates_skipped={duplicate_count})",
            processing_stage="INGESTION",
            event_type="ORDERS_INGESTED",
        )
        emit("log", log_ingest.to_dict())
        m_ingest = telemetry.add_metric(
            stage="ingest",
            rows_processed=len(ingested_orders),
            error_rate=0.0,
            duration_seconds=ingest_duration,
            total_orders_received=len(raw_orders),
            failed_orders=0,
            fault_type=injector.fault_type,
        )
        emit("metric", m_ingest.to_dict())
        emit("order_ingested", {"count": len(ingested_orders), "duplicates": duplicate_count, "orders": ingested_orders[-15:]})
        emit("stage_completed", {"stage": "ingest", "status": "SUCCESS", "metric": m_ingest.to_dict()})

        # Stage 3: Validate
        check_stopped()
        emit("stage_started", {"stage": "validate", "label": "Validation", "timestamp": utc_now_iso()})
        t1 = time.perf_counter()
        valid_orders, val_errors = validate_orders(ingested_orders)
        if stage_delay > 0:
            time.sleep(stage_delay)
        val_error_rate = len(val_errors) / max(1, len(ingested_orders))
        val_duration = max(base_delay, time.perf_counter() - t1 + 0.15)
        if val_errors:
            run_errors.extend(val_errors[:5])
            log_val = telemetry.add_log(
                service="order-validator",
                level="ERROR",
                message=f"Validation failed for {len(val_errors)}/{len(ingested_orders)} orders: {val_errors[0]}",
                processing_stage="VALIDATION",
                event_type="VALIDATION_FAILED",
                error_details=val_errors[0],
            )
        else:
            log_val = telemetry.add_log(
                service="order-validator",
                level="INFO",
                message=f"Validated {len(valid_orders)} orders successfully",
                processing_stage="VALIDATION",
                event_type="VALIDATION_PASSED",
            )
        emit("log", log_val.to_dict())
        m_val = telemetry.add_metric(
            stage="validate",
            rows_processed=len(valid_orders),
            error_rate=val_error_rate,
            duration_seconds=val_duration,
            total_orders_received=len(ingested_orders),
            failed_orders=len(val_errors),
            fault_type=injector.fault_type,
        )
        emit("metric", m_val.to_dict())
        emit("stage_completed", {"stage": "validate", "status": "FAILED" if val_errors else "SUCCESS", "metric": m_val.to_dict()})

        # Stage 4: Transform
        check_stopped()
        emit("stage_started", {"stage": "transform", "label": "Transformation", "timestamp": utc_now_iso()})
        t2 = time.perf_counter()
        transformed_orders: list[dict[str, Any]] = []
        try:
            extra_delay = injector.check_stage("transform")
            transformed_orders, tx_errors = transform_orders(valid_orders)
            if stage_delay > 0:
                time.sleep(stage_delay)
            tx_duration = max(base_delay, time.perf_counter() - t2 + 0.25 + extra_delay)
            tx_error_rate = len(tx_errors) / max(1, len(valid_orders)) if valid_orders else 0.0
            if tx_errors:
                run_errors.extend(tx_errors[:5])
                log_tx = telemetry.add_log(
                    service="order-transformer",
                    level="ERROR",
                    message=f"Transform stage errors ({len(tx_errors)}): {tx_errors[0]}",
                    processing_stage="TRANSFORMATION",
                    event_type="TRANSFORMATION_FAILED",
                    error_details=tx_errors[0],
                )
            elif extra_delay > 0:
                log_tx = telemetry.add_log(
                    service="order-transformer",
                    level="WARNING",
                    message=f"Transform stage completed slowly in {tx_duration:.2f}s",
                    processing_stage="TRANSFORMATION",
                    event_type="LATENCY_WARNING",
                )
            else:
                log_tx = telemetry.add_log(
                    service="order-transformer",
                    level="INFO",
                    message=f"Transformed {len(transformed_orders)} orders",
                    processing_stage="TRANSFORMATION",
                    event_type="TRANSFORMATION_SUCCEEDED",
                )
            emit("log", log_tx.to_dict())
            m_tx = telemetry.add_metric(
                stage="transform",
                rows_processed=len(transformed_orders),
                error_rate=tx_error_rate,
                duration_seconds=tx_duration,
                total_orders_received=len(valid_orders),
                failed_orders=len(tx_errors),
                fault_type=injector.fault_type,
            )
            emit("metric", m_tx.to_dict())
            emit("stage_completed", {"stage": "transform", "status": "FAILED" if tx_errors else "SUCCESS", "metric": m_tx.to_dict()})
        except SimulatedFaultError as exc:
            run_errors.append(str(exc))
            tx_duration = max(base_delay, time.perf_counter() - t2 + 5.0)
            log_tx = telemetry.add_log(
                service=exc.service,
                level="ERROR",
                message=str(exc),
                processing_stage="TRANSFORMATION",
                event_type="EXTERNAL_API_TIMEOUT",
                error_details=str(exc),
            )
            emit("log", log_tx.to_dict())
            m_tx = telemetry.add_metric(
                stage="transform",
                rows_processed=0,
                error_rate=1.0,
                duration_seconds=tx_duration,
                total_orders_received=len(valid_orders),
                failed_orders=len(valid_orders),
                fault_type=injector.fault_type,
            )
            emit("metric", m_tx.to_dict())
            emit("stage_completed", {"stage": "transform", "status": "FAILED", "metric": m_tx.to_dict()})

        # Stage 5: Calculate Revenue
        check_stopped()
        emit("stage_started", {"stage": "calculate_revenue", "label": "Revenue Calculation", "timestamp": utc_now_iso()})
        t3 = time.perf_counter()
        extra_calc_delay = injector.check_stage("calculate_revenue")
        revenue_orders, total_revenue = calculate_revenue(transformed_orders)
        if stage_delay > 0:
            time.sleep(stage_delay)
        calc_duration = max(base_delay, time.perf_counter() - t3 + 0.18 + extra_calc_delay)
        calc_error_rate = 1.0 if (len(valid_orders) > 0 and len(revenue_orders) == 0) else 0.0
        log_calc = telemetry.add_log(
            service="revenue-calculator",
            level="INFO" if revenue_orders else "WARNING",
            message=f"Calculated revenue for {len(revenue_orders)} orders (total={total_revenue:.2f})",
            processing_stage="REVENUE_CALCULATION",
            event_type="REVENUE_CALCULATED",
        )
        emit("log", log_calc.to_dict())
        m_calc = telemetry.add_metric(
            stage="calculate_revenue",
            rows_processed=len(revenue_orders),
            error_rate=calc_error_rate,
            duration_seconds=calc_duration,
            total_orders_received=len(transformed_orders),
            failed_orders=0 if revenue_orders else len(valid_orders),
            fault_type=injector.fault_type,
        )
        emit("metric", m_calc.to_dict())
        emit("stage_completed", {"stage": "calculate_revenue", "status": "FAILED" if calc_error_rate > 0 else "SUCCESS", "metric": m_calc.to_dict(), "total_revenue": total_revenue})

        # Stage 6: Store in SQLite
        check_stopped()
        emit("stage_started", {"stage": "store", "label": "Database Storage", "timestamp": utc_now_iso()})
        t4 = time.perf_counter()
        stored_count = 0
        try:
            injector.check_stage("store")
            stored_count = store_orders_sqlite(revenue_orders, self.db_path)
            if stage_delay > 0:
                time.sleep(stage_delay)
            store_duration = max(base_delay, time.perf_counter() - t4 + 0.20)
            store_error_rate = 1.0 if (len(valid_orders) > 0 and stored_count == 0) else 0.0
            log_store = telemetry.add_log(
                service="sqlite-order-writer",
                level="INFO" if stored_count > 0 else "WARNING",
                message=f"Stored {stored_count} processed orders into {self.db_path.name}",
                processing_stage="STORAGE",
                event_type="DATABASE_WRITE_SUCCEEDED" if stored_count > 0 else "DATABASE_WRITE_EMPTY",
            )
            emit("log", log_store.to_dict())
            m_store = telemetry.add_metric(
                stage="store",
                rows_processed=stored_count,
                error_rate=store_error_rate,
                duration_seconds=store_duration,
                total_orders_received=len(revenue_orders),
                failed_orders=0 if stored_count > 0 else len(valid_orders),
                database_write_latency_ms=round(store_duration * 1000.0, 2),
                fault_type=injector.fault_type,
            )
            emit("metric", m_store.to_dict())
            emit("stage_completed", {"stage": "store", "status": "FAILED" if store_error_rate > 0 else "SUCCESS", "metric": m_store.to_dict(), "orders": revenue_orders[-20:]})
        except SimulatedFaultError as exc:
            run_errors.append(str(exc))
            store_duration = max(base_delay, time.perf_counter() - t4 + 0.5)
            log_store = telemetry.add_log(
                service=exc.service,
                level="CRITICAL",
                message=str(exc),
                processing_stage="STORAGE",
                event_type="DATABASE_CONNECTION_FAILURE",
                error_details=str(exc),
            )
            emit("log", log_store.to_dict())
            m_store = telemetry.add_metric(
                stage="store",
                rows_processed=0,
                error_rate=1.0,
                duration_seconds=store_duration,
                total_orders_received=len(revenue_orders),
                failed_orders=len(revenue_orders),
                database_write_latency_ms=round(store_duration * 1000.0, 2),
                fault_type=injector.fault_type,
            )
            emit("metric", m_store.to_dict())
            emit("stage_completed", {"stage": "store", "status": "FAILED", "metric": m_store.to_dict()})

        # Stage 7: Write JSONL telemetry (preserving both configured paths and Person 1 historical paths)
        telemetry.write_jsonl(self.logs_path, self.metrics_path, append=append_telemetry)
        events_path = config.LOGS_DIR / "events.jsonl"
        metrics_hist_path = config.METRICS_DIR / "metrics.jsonl"
        if self.logs_path == config.DEFAULT_LOGS_PATH:
            telemetry.write_jsonl(events_path, metrics_hist_path, append=True)

        status = "FAILED" if run_errors else "SUCCESS"
        failed_orders = max(0, len(ingested_orders) - stored_count)
        return PipelineRunResult(
            pipeline=self.pipeline_name,
            fault_type=injector.fault_type,
            orders_generated=len(raw_orders),
            orders_ingested=len(ingested_orders),
            valid_orders=len(valid_orders),
            duplicate_orders=duplicate_count,
            transformed_orders=len(transformed_orders),
            stored_orders=stored_count,
            failed_orders=failed_orders,
            total_revenue=total_revenue,
            status=status,
            logs_path=self.logs_path,
            metrics_path=self.metrics_path,
            db_path=self.db_path,
            stage_metrics=[m.to_dict() for m in telemetry.metrics],
            errors=run_errors,
        )
