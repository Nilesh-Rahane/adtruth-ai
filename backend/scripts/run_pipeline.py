"""CLI runner for audit -> cleaning -> validation -> semantic metric evaluation."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.duckdb_manager import DuckDBManager
from app.pipeline.audit import DataAuditor
from app.pipeline.cleaning import CleaningPipeline
from app.pipeline.validation import DataValidator
from app.semantic.loader import evaluate_all_metrics, load_semantic_layer


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)

    db_manager = DuckDBManager(
        db_path=settings.resolved_duckdb_path,
        raw_data_dir=settings.resolved_raw_data_dir,
    )
    profiles_dir = settings.resolved_profiles_dir
    profiles_dir.mkdir(parents=True, exist_ok=True)

    # 1. Deep-dive audit of immutable raw schema
    auditor = DataAuditor(db_manager)
    audit_report = auditor.run_audit(output_path=profiles_dir / "data_audit.json")

    # 2. Idempotent cleaning pipeline (raw -> clean)
    pipeline = CleaningPipeline(db_manager)
    cleaning_summary = pipeline.run()
    (profiles_dir / "cleaning_summary.json").write_text(
        json.dumps(asdict(cleaning_summary), indent=2), encoding="utf-8"
    )

    # 3. Automated validation checks
    validator = DataValidator(db_manager)
    validation_report = validator.validate()
    (profiles_dir / "validation_report.json").write_text(
        json.dumps(validation_report.to_dict(), indent=2), encoding="utf-8"
    )

    # 4. Evaluate semantic metrics directly from metrics.yaml
    metric_results = evaluate_all_metrics(db_manager)
    layer = load_semantic_layer()

    # Also compute served-impressions CTR sensitivity for documentation
    with db_manager.connect(read_only=True) as conn:
        served_ctr = conn.execute(
            layer["metrics"]["ctr"]["alternatives"]["served_impressions_ctr_sql"]
        ).fetchone()[0]
        pre_start_click_cost = conn.execute(
            "SELECT ROUND(SUM(cost_inr), 2) FROM clean.ad_clicks WHERE is_pre_campaign_start = TRUE"
        ).fetchone()[0]
        in_window_spend = conn.execute(
            "SELECT ROUND(SUM(cost_inr), 2) FROM clean.ad_clicks WHERE is_in_campaign_window = TRUE"
        ).fetchone()[0]
        gross_gmv = conn.execute(
            "SELECT ROUND(SUM(gross_order_value_inr), 2) FROM clean.orders WHERE is_delivered = TRUE"
        ).fetchone()[0]
        net_items_gmv = conn.execute(
            "SELECT ROUND(SUM(net_items_value_inr), 2) FROM clean.orders WHERE is_delivered = TRUE"
        ).fetchone()[0]
        in_window_served_ctr = conn.execute(
            """
            SELECT CAST((SELECT COUNT(*) FROM clean.ad_clicks WHERE is_in_campaign_window) AS DOUBLE)
                 / NULLIF((SELECT SUM(impressions) FROM clean.ad_impressions WHERE is_in_campaign_window), 0)
            """
        ).fetchone()[0]
        in_window_viewable_ctr = conn.execute(
            """
            SELECT CAST((SELECT COUNT(*) FROM clean.ad_clicks WHERE is_in_campaign_window) AS DOUBLE)
                 / NULLIF((SELECT SUM(viewable_impressions) FROM clean.ad_impressions WHERE is_in_campaign_window), 0)
            """
        ).fetchone()[0]
        pay_fail_excl_incident = conn.execute(
            """
            SELECT CAST(SUM(CASE WHEN is_payment_failed THEN 1 ELSE 0 END) AS DOUBLE)
                 / NULLIF(COUNT(*), 0)
            FROM clean.orders
            WHERE is_kolkata_v740_incident = FALSE
            """
        ).fetchone()[0]

    snapshot = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "semantic_layer_version": layer["version"],
        "metrics": metric_results,
        "sensitivities": {
            "ctr_against_served_impressions": float(served_ctr),
            "ctr_in_window_viewable": float(in_window_viewable_ctr),
            "ctr_in_window_served": float(in_window_served_ctr),
            "ad_spend_pre_campaign_start_inr": float(pre_start_click_cost),
            "ad_spend_in_campaign_window_inr": float(in_window_spend),
            "gmv_gross_incl_delivery_fee_inr": float(gross_gmv),
            "gmv_net_after_discount_inr": float(net_items_gmv),
            "payment_failure_rate_excl_kolkata_v740": float(pay_fail_excl_incident),
        },
    }
    (profiles_dir / "metric_snapshot.json").write_text(
        json.dumps(snapshot, indent=2), encoding="utf-8"
    )

    print(json.dumps({
        "cleaning": asdict(cleaning_summary),
        "validation": {
            "all_passed": validation_report.all_passed,
            "passed": validation_report.passed_count,
            "warn": validation_report.warn_count,
            "fail": validation_report.fail_count,
        },
        "metrics": metric_results,
        "sensitivities": snapshot["sensitivities"],
        "audit_findings_keys": list(audit_report["findings"].keys()),
    }, indent=2))

    return 0 if validation_report.all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
