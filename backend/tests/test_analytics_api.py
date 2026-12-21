"""Automated tests for all 15 business questions and FastAPI analytics endpoints."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app, create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
QUESTIONS_JSON = BACKEND_DIR / "data" / "profiles" / "business_questions.json"


pytestmark = pytest.mark.skipif(
    not (REAL_DB.is_file() and QUESTIONS_JSON.is_file()),
    reason="Production DuckDB or analytics artifacts not generated yet",
)


def test_all_15_business_questions_endpoint_and_invariants() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/v1/analytics/questions")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["question_count"] == 15
    qs = {q["id"]: q for q in payload["questions"]}
    assert set(qs.keys()) == set(range(1, 16))

    for qid, q in qs.items():
        assert q["answer"], f"Question {qid} has empty answer"
        assert q["sql"], f"Question {qid} missing SQL"
        assert q["filters"], f"Question {qid} missing filters"
        assert q["caveat"], f"Question {qid} missing caveat"

    # Independent cross-checks on key headline answers
    assert qs[1]["value"] == pytest.approx(440228493.0, abs=1.0)
    assert qs[2]["value"] == 411
    assert qs[5]["value"] == pytest.approx(7774394.02, abs=1.0)
    assert qs[6]["value"] == pytest.approx(3.1243, abs=0.01)
    assert qs[10]["details"]["lowest_week"]["dataset_week"] == 21
    assert qs[10]["details"]["lowest_week"]["iso_week"] == "2026-W35"
    assert qs[11]["value"]["cancellation_rate"] == pytest.approx(0.039486, abs=0.0005)
    assert qs[11]["value"]["payment_failure_rate"] == pytest.approx(0.015888, abs=0.0005)


def test_single_question_filter_and_validation() -> None:
    with TestClient(app) as client:
        r_ok = client.get("/api/v1/analytics/questions?question_id=10")
        r_bad = client.get("/api/v1/analytics/questions?question_id=99")
    assert r_ok.status_code == 200
    assert r_ok.json()["question"]["id"] == 10
    assert r_bad.status_code == 422


def test_overview_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/v1/analytics/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"]["delivered_orders"] == 766975
    assert data["summary"]["boost_restaurants"] == 411
    assert len(data["weekly_trend"]) == 26
    assert "definitions" in data and "caveats" in data
    assert data["causal_incrementality"] is not None


def test_cities_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/v1/analytics/cities")
    assert resp.status_code == 200
    data = resp.json()
    assert data["city_count"] == 9
    city_names = {c["city"] for c in data["cities"]}
    assert "Bengaluru" in city_names and "Bangalore" not in city_names
    assert "Kolkata" in city_names and "Calcutta" not in city_names
    assert all(c["causal_did"] is not None for c in data["cities"])
    assert "definitions" in data and "caveats" in data


def test_campaigns_endpoint_filters() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/v1/analytics/campaigns?city=Bengaluru&objective=orders&limit=10")
    assert resp.status_code == 200
    data = resp.json()
    assert data["returned_count"] <= 10
    assert data["returned_count"] > 0
    assert all(c["city"] == "Bengaluru" and c["objective"] == "orders" for c in data["campaigns"])
    assert "definitions" in data and "caveats" in data


def test_incrementality_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/v1/analytics/incrementality")
    assert resp.status_code == 200
    data = resp.json()
    assert "headline_incrementality" in data
    assert "selection_diagnostics" in data
    assert "primary_orders" in data and "event_study" in data["primary_orders"]
    assert "kolkata_sensitivity" in data
    assert "robustness_checks" in data
    assert "definitions" in data and "caveats" in data


def test_anomalies_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/v1/analytics/anomalies")
    assert resp.status_code == 200
    data = resp.json()
    assert data["validation_summary"]["all_passed"] is True
    assert "kolkata_week21_app_version_anomaly" in data["audit_findings"]
    assert "kolkata_causal_sensitivity" in data
    assert "caveats" in data


def test_production_endpoints_succeed_without_raw_csvs_using_prebuilt_db_and_profiles(
    tmp_path: Path,
) -> None:
    empty_raw_dir = tmp_path / "no_raw_csvs"
    empty_raw_dir.mkdir(parents=True, exist_ok=True)

    prod_settings = Settings(
        environment="production",
        auto_init_db=False,
        raw_data_dir=empty_raw_dir,
        duckdb_path=REAL_DB,
        profiles_dir=BACKEND_DIR / "data" / "profiles",
        llm_api_key="",
    )
    prod_app = create_app(prod_settings)
    with TestClient(prod_app) as client:
        r_health = client.get("/api/v1/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_q = client.get("/api/v1/analytics/questions")
        assert r_q.status_code == 200
        assert r_q.json()["question_count"] == 15

        r_inc = client.get("/api/v1/analytics/incrementality")
        assert r_inc.status_code == 200
        assert "headline_incrementality" in r_inc.json()

        r_anom = client.get("/api/v1/analytics/anomalies")
        assert r_anom.status_code == 200
        assert r_anom.json()["audit_findings"] is not None
        assert r_anom.json()["validation_summary"]["all_passed"] is True
        assert r_anom.json()["kolkata_causal_sensitivity"] is not None

        r_rep = client.get("/api/v1/analytics/reports")
        assert r_rep.status_code == 200
        assert r_rep.json()["report_count"] >= 7


def test_anomalies_raises_503_when_artifacts_missing(tmp_path: Path) -> None:
    missing_profiles = tmp_path / "empty_profiles"
    missing_profiles.mkdir(parents=True, exist_ok=True)
    prod_settings = Settings(
        environment="production",
        auto_init_db=False,
        raw_data_dir=tmp_path / "no_raw",
        duckdb_path=REAL_DB,
        profiles_dir=missing_profiles,
        llm_api_key="",
    )
    prod_app = create_app(prod_settings)
    with TestClient(prod_app) as client:
        r_anom = client.get("/api/v1/analytics/anomalies")
        assert r_anom.status_code == 503
