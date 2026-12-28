
"""Main CLI entry point for the Incident Intelligence Framework."""

from __future__ import annotations

import argparse
import json

import config
from app.detection.baseline import load_baseline
from app.detection.detector import AnomalyDetector, write_signal
from app.simulator.fault_injector import list_supported_faults
from app.simulator.pipeline import OrderRevenuePipeline
from scripts.setup_demo import setup_demo

from app.verification.evidence_store import EvidenceStore
from app.verification.claim_validator import validate_diagnosis_claims
from app.verification.confidence import calculate_confidence_with_explanation

from app.impact.impact_analyzer import analyze_unified_impact
from app.logistics.database import LOGISTICS_DB_PATH, get_incident_approval
from app.remediation.remediation import generate_remediation
from app.reporting.json_report import generate_json_report
from app.reporting.markdown_report import generate_markdown_report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the Incident Intelligence Framework."
    )
    parser.add_argument(
        "--fault",
        default="none",
        choices=("none",) + list_supported_faults(),
        help="Fault scenario to inject.",
    )
    parser.add_argument(
        "--orders",
        type=int,
        default=config.DEFAULT_ORDER_COUNT,
        help="Number of sample orders.",
    )
    parser.add_argument(
        "--incident-id",
        default="INC-2026-001",
        help="Incident ID.",
    )
    parser.add_argument(
        "--setup-baseline",
        action="store_true",
        help="Recompute normal baseline.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config.ensure_directories()

    if args.setup_baseline or not config.DEFAULT_BASELINE_PATH.exists():
        print("[1/7] Generating normal baseline...")
        baseline = setup_demo(order_count=args.orders)
    else:
        baseline = load_baseline(config.DEFAULT_BASELINE_PATH)

    print("[2/7] Running simulated pipeline...")
    pipeline = OrderRevenuePipeline()
    run_result = pipeline.run(
        order_count=args.orders,
        fault_type=args.fault,
    )

    print(
        f"      Pipeline status={run_result.status} | "
        f"valid={run_result.valid_orders} | "
        f"transformed={run_result.transformed_orders} | "
        f"stored={run_result.stored_orders}"
    )

    print("[3/7] Running anomaly detection...")
    detector = AnomalyDetector(baseline)
    detection = detector.detect(
        run_result.stage_metrics,
        incident_id=args.incident_id,
    )

    print(f"      {detection.summary}")

    if not detection.is_anomaly or detection.signal is None:
        print("[4/7] No incident detected. System is operating normally.")
        return 0

    write_signal(detection.signal, config.DEFAULT_SIGNAL_PATH)
    print(f"[4/7] Incident signal saved: {config.DEFAULT_SIGNAL_PATH}")

    try:
        print("[5/7] Running AI investigation...")

        from app.agent.orchestrator import InvestigationAgent

        agent = InvestigationAgent()
        diagnosis = agent.investigate(detection.signal)

        print("      Investigation completed.")

        print("[6/7] Verifying diagnosis and calculating confidence...")

        evidence = json.loads(
            config.DEFAULT_EVIDENCE_PATH.read_text(encoding="utf-8")
        )

        if not isinstance(evidence, list):
            raise ValueError("Evidence file must contain a JSON list.")

        evidence_store = EvidenceStore(evidence)

        validation = validate_diagnosis_claims(
            diagnosis,
            evidence_store,
        )

        if not validation.is_valid:
            print("      VERIFICATION FAILED. Reports will not be generated.")
            for error in validation.errors:
                print(f"      - {error}")
            return 1

        print("      Diagnosis verification PASSED.")

        confidence_details = calculate_confidence_with_explanation(diagnosis, evidence)
        confidence = confidence_details["confidence"]
        diagnosis["root_cause"]["confidence"] = confidence
        diagnosis["root_cause"]["confidence_explanation"] = confidence_details["explanation"]

        config.DEFAULT_DIAGNOSIS_PATH.write_text(
            json.dumps(diagnosis, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        print(f"      Confidence score: {confidence}/100")

        print("[7/7] Generating incident reports...")

        reports_dir = config.OUTPUTS_DIR / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)

        json_path = reports_dir / "incident_report.json"
        md_output_path = reports_dir / "incident_report.md"

        impact_result = analyze_unified_impact(
            incident_id=args.incident_id,
            signal=detection.signal,
            diagnosis=diagnosis,
            evidence=evidence,
        )
        remediation_result = generate_remediation(
            signal=detection.signal,
            diagnosis=diagnosis,
            evidence=evidence,
            confidence=confidence,
            impact=impact_result,
        )
        approval_state = (
            get_incident_approval(args.incident_id, db_path=LOGISTICS_DB_PATH)
            if LOGISTICS_DB_PATH.exists()
            else None
        )

        json_report = generate_json_report(
            diagnosis,
            json_path,
            evidence=evidence,
            impact=impact_result,
            markdown_path=md_output_path,
            remediation=remediation_result,
            approval=approval_state,
        )

        markdown_path = generate_markdown_report(
            diagnosis,
            md_output_path,
            report_data=json_report,
        )

        print("      Reports generated successfully.")
        print(f"      JSON: {json_path}")
        print(f"      Markdown: {markdown_path}")

    except NotImplementedError as exc:
        print(f"      [INFO] Module not implemented: {exc}")
        return 1

    except Exception as exc:
        print(f"      [ERROR] Incident processing failed: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
