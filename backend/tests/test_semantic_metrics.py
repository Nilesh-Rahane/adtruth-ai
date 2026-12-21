"""Automated tests for the centralized YAML semantic metric layer."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.db.duckdb_manager import DuckDBManager
from app.pipeline.cleaning import CleaningPipeline
from app.semantic.loader import evaluate_all_metrics, evaluate_metric, load_semantic_layer

EXPECTED_METRICS = {
    "gmv",
    "ad_spend",
    "ctr",
    "click_conversion_rate",
    "attributed_orders",
    "click_attributed_roas",
    "incremental_orders",
    "incremental_roas",
    "average_order_value",
    "cancellation_rate",
    "payment_failure_rate",
}


def _build_metric_fixture(tmp_path: Path) -> DuckDBManager:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "restaurants.csv": (
            "restaurant_id,name,city,cuisine,rating,avg_item_price,onboarded_at\n"
            "R1,Rest 1,Bengaluru,Pizza,4.2,300,2025-01-01\n"
        ),
        "calendar.csv": (
            "date,city,rain_mm,is_festival,festival_name\n"
            "2026-06-01,Bengaluru,0.0,false,\n"
        ),
        "sessions.csv": (
            "city,date,platform,app_version,sessions\n"
            "Bengaluru,2026-06-01,android,7.3.2,500\n"
        ),
        "campaigns.csv": (
            "campaign_id,restaurant_id,start_date,end_date,cpc_bid_inr,daily_budget_inr,objective\n"
            "C1,R1,2026-06-01,2026-06-30,10.0,500,orders\n"
        ),
        "ad_impressions.csv": (
            "campaign_id,date,impressions,viewable_impressions\n"
            "C1,2026-06-01,1000,500\n"
        ),
        "ad_clicks.csv": (
            "click_id,restaurant_id,customer_id,click_ts,campaign_id,cost_inr,platform\n"
            # Two clicks by U1 before order O1 (last-click must credit K2 only)
            "K1,R1,U1,2026-06-01 10:00:00,C1,10.0,android\n"
            "K2,R1,U1,2026-06-01 11:30:00,C1,10.0,android\n"
            # Click by U2 with order outside 24h window -> not attributed
            "K3,R1,U2,2026-06-01 08:00:00,C1,10.0,ios\n"
            # Click by U3 followed only by cancelled order -> not attributed
            "K4,R1,U3,2026-06-01 09:00:00,C1,10.0,android\n"
        ),
        "orders.csv": (
            "order_id,restaurant_id,customer_id,city,order_ts,platform,app_version,payment_method,items_value_inr,delivery_fee_inr,discount_inr,status\n"
            # Attributed to K2 (within 24h)
            "O1,R1,U1,Bengaluru,2026-06-01 12:00:00,android,7.3.2,UPI,200.0,20,0.0,delivered\n"
            # Organic (outside 24h of K3)
            "O2,R1,U2,Bengaluru,2026-06-03 12:00:00,ios,7.3.4,UPI,300.0,20,0.0,delivered\n"
            # Cancelled after K4
            "O3,R1,U3,Bengaluru,2026-06-01 09:15:00,android,7.3.2,card,150.0,15,0.0,cancelled\n"
            # Payment failed (null customer_id)
            "O4,R1,,Bengaluru,2026-06-01 14:00:00,android,7.3.2,UPI,250.0,25,0.0,payment_failed\n"
        ),
    }
    for name, content in files.items():
        (raw_dir / name).write_text(content, encoding="utf-8")

    manager = DuckDBManager(db_path=tmp_path / "processed" / "m.duckdb", raw_data_dir=raw_dir)
    assert manager.initialize_raw_tables(overwrite=True).success
    CleaningPipeline(manager).run()
    return manager


def test_metrics_yaml_contains_all_required_definitions() -> None:
    layer = load_semantic_layer()
    assert set(layer["metrics"].keys()) == EXPECTED_METRICS


def test_semantic_metric_calculations_exact(tmp_path: Path) -> None:
    manager = _build_metric_fixture(tmp_path)
    results = {r["metric"]: r for r in evaluate_all_metrics(manager)}

    # Delivered orders: O1 (200) + O2 (300) = 500
    assert results["gmv"]["value"] == pytest.approx(500.0)
    assert results["average_order_value"]["value"] == pytest.approx(250.0)

    # Total clicks: 4 * 10 = 40
    assert results["ad_spend"]["value"] == pytest.approx(40.0)

    # CTR vs viewable impressions: 4 / 500 = 0.008
    assert results["ctr"]["value"] == pytest.approx(4 / 500)

    # Only O1 attributed (last-click K2 within 24h)
    assert results["attributed_orders"]["value"] == pytest.approx(1.0)
    assert results["click_conversion_rate"]["value"] == pytest.approx(1 / 4)
    assert results["click_attributed_roas"]["value"] == pytest.approx(200.0 / 40.0)

    # Status rates across 4 unique attempts
    assert results["cancellation_rate"]["value"] == pytest.approx(1 / 4)
    assert results["payment_failure_rate"]["value"] == pytest.approx(1 / 4)

    # Causal metrics must never emit fake placeholder values
    assert results["incremental_orders"]["value"] is None
    assert results["incremental_orders"]["status"] == "deferred_to_causal_inference_stage"
    assert results["incremental_roas"]["value"] is None
    assert results["incremental_roas"]["status"] == "deferred_to_causal_inference_stage"


def test_served_impressions_ctr_alternative(tmp_path: Path) -> None:
    manager = _build_metric_fixture(tmp_path)
    layer = load_semantic_layer()
    with manager.connect(read_only=True) as conn:
        served_ctr = conn.execute(
            layer["metrics"]["ctr"]["alternatives"]["served_impressions_ctr_sql"]
        ).fetchone()[0]
    assert served_ctr == pytest.approx(4 / 1000)


def test_evaluate_unknown_metric_raises(tmp_path: Path) -> None:
    manager = _build_metric_fixture(tmp_path)
    with pytest.raises(KeyError):
        evaluate_metric(manager, "does_not_exist")
