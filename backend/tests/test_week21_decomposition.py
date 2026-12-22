"""Tests for M4 Week-21 GMV decomposition and anomalies API integration."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.duckdb_manager import DuckDBManager
from app.main import create_app
from app.services.week21_decomposition import compute_lmdi_metrics, compute_week21_gmv_decomposition

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
AUDIT_JSON = BACKEND_DIR / "data" / "profiles" / "data_audit.json"

pytestmark = pytest.mark.skipif(
    not (REAL_DB.is_file() and AUDIT_JSON.is_file()),
    reason="Production DuckDB or audit artifacts not generated yet",
)


def _compute() -> dict:
    s = Settings()
    db = DuckDBManager(s.resolved_duckdb_path, s.resolved_raw_data_dir)
    with db.connect(read_only=True) as conn:
        return compute_week21_gmv_decomposition(conn)


def test_all_india_lmdi_reconciliation_and_metrics():
    d = _compute()
    ai = d["all_india"]
    assert ai["week20"]["sessions"] == 177187
    assert ai["week21"]["sessions"] == 181936
    assert ai["week20"]["delivered_orders"] == 30018
    assert ai["week21"]["delivered_orders"] == 30168
    assert ai["week20"]["delivered_gmv_inr"] == pytest.approx(17249386.0, abs=0.01)
    assert ai["week21"]["delivered_gmv_inr"] == pytest.approx(17364122.0, abs=0.01)
    assert ai["week20"]["conversion_rate_pct"] == pytest.approx(16.9414, abs=0.001)
    assert ai["week21"]["conversion_rate_pct"] == pytest.approx(16.5817, abs=0.001)
    assert ai["week20"]["delivered_aov_inr"] == pytest.approx(574.63, abs=0.01)
    assert ai["week21"]["delivered_aov_inr"] == pytest.approx(575.58, abs=0.01)

    lmdi = ai["lmdi_decomposition"]
    total_contrib = (
        lmdi["traffic_contribution_inr"]
        + lmdi["conversion_contribution_inr"]
        + lmdi["aov_contribution_inr"]
    )
    assert abs(total_contrib - ai["changes"]["delivered_gmv_delta_inr"]) <= 0.01


def test_kolkata_lmdi_reconciliation_and_largest_negative_city():
    d = _compute()
    assert d["largest_negative_contributor_city"] == "Kolkata"
    kol = next(c for c in d["cities"] if c["city"] == "Kolkata")
    assert kol["week20"]["sessions"] == 19664
    assert kol["week21"]["sessions"] == 19382
    assert kol["week20"]["delivered_orders"] == 3344
    assert kol["week21"]["delivered_orders"] == 2704
    assert kol["changes"]["delivered_gmv_delta_inr"] == pytest.approx(-396176.0, abs=0.01)

    lmdi = kol["lmdi_decomposition"]
    total_contrib = (
        lmdi["traffic_contribution_inr"]
        + lmdi["conversion_contribution_inr"]
        + lmdi["aov_contribution_inr"]
    )
    assert abs(total_contrib - (-396176.0)) <= 0.01


def test_android_740_upi_failure_rate_and_recovery():
    d = _compute()
    rows = d["kolkata_drilldown"]["week21_android_version_by_payment"]
    by_ver_pay = {(r["app_version"], r["payment_method"]): r for r in rows}

    v740_upi = by_ver_pay[("7.4.0", "UPI")]
    assert v740_upi["attempts"] == 940
    assert v740_upi["payment_failed"] == 606
    assert v740_upi["failure_rate_pct"] == pytest.approx(64.47, abs=0.01)

    assert by_ver_pay[("7.3.5", "UPI")]["failure_rate_pct"] == pytest.approx(1.24, abs=0.01)
    assert by_ver_pay[("7.4.1", "UPI")]["failure_rate_pct"] == pytest.approx(1.92, abs=0.01)


def test_raw_vs_clean_reconciliation_319():
    d = _compute()
    rec = d["raw_vs_clean_reconciliation"]
    assert rec["raw_gmv_change_inr"] == pytest.approx(-395857.0, abs=0.01)
    assert rec["clean_gmv_change_inr"] == pytest.approx(-396176.0, abs=0.01)
    assert rec["reconciliation_difference_inr"] == pytest.approx(319.0, abs=0.01)
    assert rec["kolkata_week20"]["rejected_duplicate_delivered_orders"] == 4
    assert rec["kolkata_week21"]["rejected_duplicate_delivered_orders"] == 5


def test_lmdi_handles_zero_values_safely():
    res = compute_lmdi_metrics(gmv20=0.0, gmv21=100.0, s20=0, s21=10, o20=0, o21=2)
    assert res["lmdi_decomposition"]["traffic_contribution_inr"] is None
    assert res["lmdi_decomposition"]["reconciled_sum_inr"] is None


def test_anomalies_endpoint_preserves_contract_and_adds_decomposition():
    with TestClient(create_app(Settings(llm_api_key=""))) as client:
        res = client.get("/api/v1/analytics/anomalies")
        assert res.status_code == 200
        data = res.json()
        for key in (
            "audit_findings",
            "validation_summary",
            "kolkata_causal_sensitivity",
            "caveats",
            "week21_gmv_decomposition",
        ):
            assert key in data
        assert data["week21_gmv_decomposition"]["largest_negative_contributor_city"] == "Kolkata"
