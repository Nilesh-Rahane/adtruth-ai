"""Automated tests for panel completeness, treatment assignment, and staggered DiD engine."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.db.duckdb_manager import DuckDBManager
from app.services.causal_engine import estimate_cs_did

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
CAUSAL_JSON = BACKEND_DIR / "data" / "profiles" / "causal_results.json"


def _make_synthetic_staggered_panel(
    true_att_orders: float = 10.0,
    true_att_gmv: float = 5000.0,
    pre_trend_drift: float = 0.0,
    seed: int = 123,
) -> pd.DataFrame:
    """Create a synthetic balanced panel with known staggered DiD treatment effects."""
    rng = np.random.default_rng(seed)
    n_rest = 120
    n_weeks = 16
    cities = ["CityA", "CityB"]
    rows = []

    for i in range(n_rest):
        rid = f"R{i:03d}"
        city = cities[i % 2]
        # Cohort assignment: 0 (never-treated: 60), 7 (30), 10 (30)
        if i < 60:
            cohort = 0
        elif i < 90:
            cohort = 7
        else:
            cohort = 10

        # Permanent selection bias (treated are larger by +25 orders/week!)
        unit_fe = 50.0 + (25.0 if cohort > 0 else 0.0) + rng.normal(0, 3.0)

        for t in range(1, n_weeks + 1):
            # City-week shock (larger in CityB week 11 to test within-city stratification)
            city_week_shock = 3.0 * np.sin(t / 2.0) + (-15.0 if (city == "CityB" and t == 11) else 0.0)
            is_active = cohort > 0 and t >= cohort
            drift = (pre_trend_drift * t) if cohort > 0 else 0.0
            noise = rng.normal(0, 1.5)

            orders = unit_fe + city_week_shock + drift + (true_att_orders if is_active else 0.0) + noise
            gmv = orders * 500.0 - (0.0 if not is_active else (true_att_orders * 500.0 - true_att_gmv))
            spend = 1000.0 if is_active else 0.0

            rows.append(
                {
                    "restaurant_id": rid,
                    "city": city,
                    "dataset_week": t,
                    "cohort_week": cohort,
                    "ever_treated": cohort > 0,
                    "is_active_campaign_week": is_active,
                    "is_full_active_week": is_active,
                    "delivered_orders": orders,
                    "delivered_gmv_inr": gmv,
                    "ad_spend_inr": spend,
                }
            )
    return pd.DataFrame(rows)


def test_cs_did_recovers_known_treatment_effect_and_incremental_roas() -> None:
    panel = _make_synthetic_staggered_panel(
        true_att_orders=10.0, true_att_gmv=5000.0, pre_trend_drift=0.0, seed=42
    )

    res_ord = estimate_cs_did(panel, "delivered_orders", mode="within_city", active_only=True, n_boot=200, seed=7)
    res_gmv = estimate_cs_did(panel, "delivered_gmv_inr", mode="within_city", active_only=True, n_boot=200, seed=7)

    # Exact recovery of known ATT despite +25 selection bias and CityB week-11 shock
    assert res_ord["overall_att"]["estimate"] == pytest.approx(10.0, abs=0.8)
    assert res_ord["overall_att"]["significant_at_5pct"] is True
    assert res_ord["pre_trend_test"]["parallel_trends_pass"] is True

    # Exact recovery of Incremental GMV and Incremental ROAS (5000 / 1000 = 5.0x)
    assert res_gmv["overall_att"]["estimate"] == pytest.approx(5000.0, abs=400.0)
    iroas = res_gmv["incremental_total"]["estimate"] / res_gmv["total_spend_in_eval_cells_inr"]
    assert iroas == pytest.approx(5.0, abs=0.4)


def test_cs_did_detects_pre_trend_violation() -> None:
    panel = _make_synthetic_staggered_panel(true_att_orders=5.0, true_att_gmv=2500.0, pre_trend_drift=1.5)
    res = estimate_cs_did(panel, "delivered_orders", mode="within_city", active_only=True, n_boot=200, seed=7)

    assert res["pre_trend_test"]["parallel_trends_pass"] is False
    assert res["pre_trend_test"]["p_value"] < 0.05


def test_restaurant_week_panel_completeness_and_treatment_assignment() -> None:
    if not REAL_DB.is_file():
        pytest.skip("Production DuckDB not initialized")

    manager = DuckDBManager(db_path=REAL_DB, raw_data_dir=BACKEND_DIR / "data" / "raw")
    with manager.connect(read_only=True) as conn:
        total, n_rest, n_weeks, treated, control = conn.execute(
            """
            SELECT
                COUNT(*),
                COUNT(DISTINCT restaurant_id),
                COUNT(DISTINCT dataset_week),
                COUNT(DISTINCT restaurant_id) FILTER (WHERE ever_treated),
                COUNT(DISTINCT restaurant_id) FILTER (WHERE NOT ever_treated)
            FROM analytics.restaurant_week_panel
            """
        ).fetchone()
        assert (total, n_rest, n_weeks) == (28080, 1080, 26)
        assert treated == 411
        assert control == 669

        # Ensure control units never have active campaign weeks or spend
        bad_controls = conn.execute(
            """
            SELECT COUNT(*) FROM analytics.restaurant_week_panel
            WHERE NOT ever_treated AND (is_active_campaign_week OR ad_spend_inr > 0 OR cohort_week != 0)
            """
        ).fetchone()[0]
        assert bad_controls == 0

        # Ensure 6 staggered cohorts across Wave 1 & Wave 2
        cohorts = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT cohort_week FROM analytics.restaurant_week_panel WHERE cohort_week > 0 ORDER BY 1"
            ).fetchall()
        ]
        assert cohorts == [9, 10, 11, 17, 18, 19]

        # Ensure panel orders & spend conserve clean totals exactly
        p_orders, p_gmv, p_spend = conn.execute(
            "SELECT SUM(delivered_orders), ROUND(SUM(delivered_gmv_inr), 2), ROUND(SUM(ad_spend_inr), 2) FROM analytics.restaurant_week_panel"
        ).fetchone()
        c_orders, c_gmv = conn.execute(
            "SELECT COUNT(*), ROUND(SUM(items_value_inr), 2) FROM clean.orders WHERE is_delivered"
        ).fetchone()
        c_spend = conn.execute("SELECT ROUND(SUM(cost_inr), 2) FROM clean.ad_clicks").fetchone()[0]
        assert p_orders == c_orders
        assert p_gmv == pytest.approx(c_gmv, abs=0.01)
        assert p_spend == pytest.approx(c_spend, abs=0.01)


def test_kolkata_sensitivity_outputs_present_and_consistent() -> None:
    if not CAUSAL_JSON.is_file():
        pytest.skip("causal_results.json not generated")

    data = json.loads(CAUSAL_JSON.read_text(encoding="utf-8"))
    ks = data["kolkata_sensitivity"]
    for key in (
        "cs_did_baseline_all",
        "cs_did_exclude_kolkata_week21",
        "cs_did_exclude_kolkata_entirely",
        "kolkata_only_diagnostics",
        "twfe_without_incident_control",
        "twfe_with_incident_control",
    ):
        assert key in ks

    # Incremental ROAS must be kept strictly separate from observational click ROAS
    hi = data["headline_incrementality"]
    assert hi["observational_click_attributed_roas_24h"] == pytest.approx(3.1243, abs=0.01)
    assert hi["incremental_roas"]["estimate"] is not None
    assert hi["incremental_roas"]["ci_95_low"] <= hi["incremental_roas"]["estimate"] <= hi["incremental_roas"]["ci_95_high"]
