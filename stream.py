"""Continuous real-time streaming CLI for the Incident Intelligence Platform.

Runs indefinitely at >= 1 event/second until stopped with Ctrl+C.
Exports real-time OpenTelemetry metrics to Grafana Cloud OTLP when configured.
"""

from __future__ import annotations

import argparse
import signal
import sys
import threading
import time

import config
from app.simulator.fault_injector import list_supported_faults
from app.simulator.stream_pipeline import ContinuousOrderPipeline


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the continuous real-time order streaming pipeline with OpenTelemetry."
    )
    parser.add_argument(
        "--rate",
        type=float,
        default=config.DEFAULT_STREAM_RATE,
        help=f"Events per second (default: {config.DEFAULT_STREAM_RATE}).",
    )
    parser.add_argument(
        "--fault",
        default="none",
        choices=("none",) + list_supported_faults(),
        help="Controlled fault scenario to inject (default: none).",
    )
    parser.add_argument(
        "--slow-delay",
        type=float,
        default=0.65,
        help="Extra delay in seconds for slow_processing fault (default: 0.65).",
    )
    parser.add_argument(
        "--window-size",
        type=int,
        default=5,
        help="Number of events per anomaly detection window (default: 5).",
    )
    parser.add_argument(
        "--max-events",
        type=int,
        default=None,
        help="Optional event limit (default: run continuously until Ctrl+C).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    pipeline = ContinuousOrderPipeline(
        events_per_second=args.rate,
        fault_type=args.fault,
        slow_delay_seconds=args.slow_delay,
        window_size=args.window_size,
    )

    stop_printed = False

    def _handle_signal(_signum: int, _frame: object) -> None:
        nonlocal stop_printed
        if not stop_printed:
            stop_printed = True
            print("\n[STREAM] Shutdown signal received. Stopping gracefully and flushing OpenTelemetry...")
        pipeline.stop()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    otlp_status = "ENABLED" if pipeline.telemetry.otlp_configured else "DISABLED (set OTEL_EXPORTER_OTLP_ENDPOINT in .env)"
    print(f"[STREAM] Starting continuous order pipeline | rate={args.rate}/s | fault={args.fault} | OTLP={otlp_status}")
    print("[STREAM] Press Ctrl+C to stop gracefully.")

    monitor_stop = threading.Event()

    def _status_reporter() -> None:
        while not monitor_stop.wait(timeout=5.0):
            s = pipeline.get_stats()
            print(
                f"[LIVE] received={s.events_received} processed={s.events_processed} "
                f"rejected={s.events_rejected} failed={s.events_failed} "
                f"incidents={s.incidents_detected} last_latency={s.last_latency_ms:.1f}ms "
                f"revenue=${s.total_revenue:.2f}"
            )

    reporter = threading.Thread(target=_status_reporter, daemon=True)
    reporter.start()

    try:
        final_stats = pipeline.run(max_events=args.max_events)
    finally:
        monitor_stop.set()
        reporter.join(timeout=1.0)

    print(
        f"[STREAM] Stopped. Final summary: received={final_stats.events_received} "
        f"processed={final_stats.events_processed} rejected={final_stats.events_rejected} "
        f"failed={final_stats.events_failed} incidents={final_stats.incidents_detected}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())