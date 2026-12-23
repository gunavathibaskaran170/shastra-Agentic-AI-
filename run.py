"""Main CLI entry point for the AI Incident Intelligence Framework.

Workflow:
1. Run normal or fault-injected simulation (Person 1)
2. Generate JSONL logs and metrics (Person 1)
3. Run anomaly detection against baseline (Person 1)
4. Write incident signal JSON if an anomaly is detected (Person 1)
5. Pass signal to AI Investigation module if implemented (Person 2)
6. Validate diagnosis if Verification module is implemented (Person 3)
7. Generate reports if Reporting module is implemented (Person 3)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import config
from app.detection.baseline import load_baseline
from app.detection.detector import AnomalyDetector, write_signal
from app.simulator.fault_injector import list_supported_faults
from app.simulator.pipeline import OrderRevenuePipeline
from scripts.setup_demo import setup_demo


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the AI Incident Intelligence Framework (Observe -> Detect -> Diagnose)."
    )
    parser.add_argument(
        "--fault",
        default="none",
        choices=("none",) + list_supported_faults(),
        help="Fault scenario to inject (default: none).",
    )
    parser.add_argument(
        "--orders",
        type=int,
        default=config.DEFAULT_ORDER_COUNT,
        help=f"Number of sample orders to simulate (default: {config.DEFAULT_ORDER_COUNT}).",
    )
    parser.add_argument(
        "--incident-id",
        default="INC-2026-001",
        help="Incident ID to assign if an anomaly is detected.",
    )
    parser.add_argument(
        "--setup-baseline",
        action="store_true",
        help="Recompute normal baseline before running detection.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config.ensure_directories()

    if args.setup_baseline or not config.DEFAULT_BASELINE_PATH.exists():
        print("[1/4] Generating normal baseline...")
        baseline = setup_demo(order_count=args.orders)
    else:
        baseline = load_baseline(config.DEFAULT_BASELINE_PATH)

    print(f"[2/4] Running simulated pipeline (fault={args.fault}, orders={args.orders})...")
    pipeline = OrderRevenuePipeline()
    run_result = pipeline.run(order_count=args.orders, fault_type=args.fault)
    print(
        f"      Pipeline status={run_result.status} | valid={run_result.valid_orders} | "
        f"transformed={run_result.transformed_orders} | stored={run_result.stored_orders}"
    )

    print("[3/4] Running anomaly detection against baseline...")
    detector = AnomalyDetector(baseline)
    detection = detector.detect(run_result.stage_metrics, incident_id=args.incident_id)
    print(f"      {detection.summary}")

    if not detection.is_anomaly or detection.signal is None:
        print("[4/4] No incident detected. System is operating normally.")
        return 0

    write_signal(detection.signal, config.DEFAULT_SIGNAL_PATH)
    print(f"[4/4] Incident signal written to {config.DEFAULT_SIGNAL_PATH}")

    # Step 5: Attempt Person 2 AI investigation (if implemented)
    try:
        from app.agent.orchestrator import InvestigationAgent

        agent = InvestigationAgent()
        diagnosis = agent.investigate(detection.signal)
        print("      AI Investigation completed.")
        # Step 6 & 7 would run Person 3 verification & reporting here once implemented.
        _ = diagnosis
    except NotImplementedError as exc:
        print(f"      [INFO] Skipping AI Investigation: {exc}")
        print("      [INFO] Diagnosis was NOT generated because Person 2 module is a placeholder.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
