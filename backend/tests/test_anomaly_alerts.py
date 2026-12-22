"""Tests for Bonus Feature 1: Automated Anomaly Alerts."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.duckdb_manager import DuckDBManager
from app.main import create_app
from app.services.anomaly_alerts import compute_anomaly_alerts, evaluate_series_alerts
from app.services.week21_decomposition import compute_week21_gmv_decomposition

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
AUDIT_JSON = BACKEND_DIR / "data" / "profiles" / "data_audit.json"

FIXED_TS = "2026-12-22T00:00:00+00:00"


def _make_week(
    wk: int,
    *,
    sessions: int = 2000,
    attempts: int = 300,
    gmv: float = 200_000.0,
    conv_pct: float = 16.0,
    fail_pct: float = 1.5,
) -> dict:
    return {
        "dataset_week": wk,
        "iso_week": f"2026-W{wk:02d}",
        "period_date": "2026-08-01",
        "sessions": sessions,
        "attempts": attempts,
        "delivered_orders": int(round(sessions * conv_pct / 100.0)),
        "delivered_gmv_inr": gmv,
        "failed_orders": int(round(attempts * fail_pct / 100.0)),
        "conversion_rate_pct": conv_pct,
        "payment_fail_pct": fail_pct,
    }


def test_severity_boundaries_all_metrics():
    base = [_make_week(w) for w in range(1, 5)]

    # Critical: fail=5.0% (>=5% & >=2.5x 1.5%), gmv=170k (-15%), conv=14.0% (-2.0pp)
    crit_series = base + [_make_week(5, gmv=170_000.0, conv_pct=14.0, fail_pct=5.0)]
    crit_alerts = evaluate_series_alerts(crit_series, city="TestCity", platform=None, generated_at_utc=FIXED_TS)
    assert {a["metric"]: a["severity"] for a in crit_alerts} == {
        "payment_failure_rate": "Critical",
        "delivered_gmv_inr": "Critical",
        "conversion_rate": "Critical",
    }

    # Warning: fail=3.0% (>=3% & >=2x 1.5%), gmv=180k (-10%), conv=15.0% (-1.0pp)
    warn_series = base + [_make_week(5, gmv=180_000.0, conv_pct=15.0, fail_pct=3.0)]
    warn_alerts = evaluate_series_alerts(warn_series, city="TestCity", platform=None, generated_at_utc=FIXED_TS)
    assert {a["metric"]: a["severity"] for a in warn_alerts} == {
        "payment_failure_rate": "Warning",
        "delivered_gmv_inr": "Warning",
        "conversion_rate": "Warning",
    }

    # Info: gmv=230k (+15%), conv=18.0% (+2.0pp)
    info_series = base + [_make_week(5, gmv=230_000.0, conv_pct=18.0, fail_pct=1.5)]
    info_alerts = evaluate_series_alerts(info_series, city="TestCity", platform=None, generated_at_utc=FIXED_TS)
    assert {a["metric"]: a["severity"] for a in info_alerts} == {
        "delivered_gmv_inr": "Info",
        "conversion_rate": "Info",
    }


def test_minimum_sample_size_safeguards():
    base = [_make_week(w, gmv=90_000.0) for w in range(1, 5)]
    # Low attempts (<100), low sessions (<500), and baseline GMV < 100k -> 0 alerts
    low_vol = base + [_make_week(5, sessions=400, attempts=80, gmv=50_000.0, conv_pct=5.0, fail_pct=50.0)]
    assert evaluate_series_alerts(low_vol, city="SmallCity", platform="web", generated_at_utc=FIXED_TS) == []


def test_insufficient_baseline_and_zero_baseline_handling():
    # Fewer than 4 baseline weeks -> 0 alerts
    short_series = [_make_week(1), _make_week(2), _make_week(3, gmv=100_000.0, fail_pct=20.0, conv_pct=5.0)]
    assert evaluate_series_alerts(short_series, city="TestCity", platform=None, generated_at_utc=FIXED_TS) == []

    # Zero baseline values must not divide by zero or emit alerts
    zero_base = [_make_week(w, gmv=0.0, conv_pct=0.0, fail_pct=0.0) for w in range(1, 5)] + [
        _make_week(5, gmv=200_000.0, conv_pct=15.0, fail_pct=10.0)
    ]
    assert evaluate_series_alerts(zero_base, city="TestCity", platform=None, generated_at_utc=FIXED_TS) == []


def test_normal_weekly_noise_produces_no_alerts():
    series = [
        _make_week(1, gmv=200_000.0, conv_pct=16.0, fail_pct=1.5),
        _make_week(2, gmv=206_000.0, conv_pct=16.2, fail_pct=1.6),
        _make_week(3, gmv=194_000.0, conv_pct=15.8, fail_pct=1.4),
        _make_week(4, gmv=204_000.0, conv_pct=16.1, fail_pct=1.55),
        _make_week(5, gmv=190_000.0, conv_pct=15.4, fail_pct=1.9),
    ]
    assert evaluate_series_alerts(series, city="CalmCity", platform=None, generated_at_utc=FIXED_TS) == []


@pytest.mark.skipif(not (REAL_DB.is_file() and AUDIT_JSON.is_file()), reason="DuckDB or audit artifacts missing")
def test_kolkata_week21_alerts_and_stable_deterministic_output():
    s = Settings()
    db = DuckDBManager(s.resolved_duckdb_path, s.resolved_raw_data_dir)
    with db.connect(read_only=True) as conn:
        decomp = compute_week21_gmv_decomposition(conn)
        res1 = compute_anomaly_alerts(conn, week21_decomp=decomp, generated_at_utc=FIXED_TS)
        res2 = compute_anomaly_alerts(conn, week21_decomp=decomp, generated_at_utc=FIXED_TS)

    assert res1 == res2
    alerts = res1["alerts"]
    by_id = {a["id"]: a for a in alerts}

    # City-wide Kolkata Week 21 alerts (18.59% payment failure, -20.91% GMV, -3.05pp conv)
    kol_pf = by_id["kolkata_all_w21_payment_failure_rate"]
    assert kol_pf["severity"] == "Critical"
    assert kol_pf["platform"] is None
    assert kol_pf["observed_value"] == pytest.approx(18.59, abs=0.01)
    assert "64.47%" in kol_pf["reason"]  # M4 Android 7.4.0 + UPI context preserved distinctly

    # Android platform-specific Kolkata Week 21 payment failure alert (28.36%, distinct from 18.59% and 64.47%)
    kol_and_pf = by_id["kolkata_android_w21_payment_failure_rate"]
    assert kol_and_pf["severity"] == "Critical"
    assert kol_and_pf["platform"] == "android"
    assert kol_and_pf["observed_value"] == pytest.approx(28.36, abs=0.01)
    assert "64.47%" in kol_and_pf["reason"]

    # Web alert must not receive Android 7.4.0 + UPI supporting note
    kol_web_gmv = by_id["kolkata_web_w21_delivered_gmv_inr"]
    assert kol_web_gmv["platform"] == "web"
    assert "Android 7.4.0" not in kol_web_gmv["reason"]
    assert "64.47%" not in kol_web_gmv["reason"]

    assert by_id["kolkata_all_w21_delivered_gmv_inr"]["severity"] == "Critical"
    assert by_id["kolkata_all_w21_conversion_rate"]["severity"] == "Critical"


@pytest.mark.skipif(not (REAL_DB.is_file() and AUDIT_JSON.is_file()), reason="DuckDB or audit artifacts missing")
def test_anomalies_api_preserves_keys_and_exposes_anomaly_alerts():
    with TestClient(create_app(Settings(llm_api_key=""))) as client:
        res = client.get("/api/v1/analytics/anomalies")
        assert res.status_code == 200
        data = res.json()
        for key in (
            "audit_findings",
            "validation_summary",
            "kolkata_causal_sensitivity",
            "week21_gmv_decomposition",
            "anomaly_alerts",
            "caveats",
        ):
            assert key in data

        aa = data["anomaly_alerts"]
        summary = aa["summary"]
        alerts = aa["alerts"]
        assert summary["total_alerts"] == len(alerts)
        assert summary["critical_count"] == sum(1 for a in alerts if a["severity"] == "Critical")
        assert summary["warning_count"] == sum(1 for a in alerts if a["severity"] == "Warning")
        assert summary["info_count"] == sum(1 for a in alerts if a["severity"] == "Info")
