"""Tests for the read-only Data-Driven Advertising Budget Optimizer."""

from __future__ import annotations

import inspect
import re

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services import budget_optimizer_service as bo_mod
from app.services.budget_optimizer_service import BudgetOptimizerService


def _client() -> TestClient:
    app = create_app(Settings(environment="development", public_demo_mode=True))
    return TestClient(app)


def test_budget_conservation_across_all_groupings() -> None:
    with _client() as client:
        for group_by in ("city", "campaign", "cuisine"):
            res = client.get(f"/api/v1/analytics/budget-optimizer?group_by={group_by}")
            assert res.status_code == 200
            data = res.json()
            summary = data["summary"]
            recs = data["recommendations"]
            assert summary["unit_count"] == len(recs)
            assert summary["net_budget_delta_inr"] == 0.0
            assert summary["total_recommended_spend_inr"] == summary["total_current_spend_inr"]
            total_curr = round(sum(r["current_spend_inr"] for r in recs), 2)
            total_rec = round(sum(r["recommended_spend_inr"] for r in recs), 2)
            assert total_curr == summary["total_current_spend_inr"]
            assert total_rec == summary["total_recommended_spend_inr"]


def test_no_increase_above_campaign_budget_cap() -> None:
    with _client() as client:
        res = client.get("/api/v1/analytics/budget-optimizer?group_by=campaign&max_shift_pct=0.50")
        assert res.status_code == 200
        recs = res.json()["recommendations"]
        assert len(recs) == 411
        for r in recs:
            if r["above_cap"] or r["headroom_inr"] <= 0:
                assert r["action"] != "Increase"
                assert r["delta_inr"] <= 0.0
            if r["action"] == "Increase":
                assert r["recommended_spend_inr"] <= r["budget_cap_inr"] + 1e-6


def test_low_sample_size_protection_returns_insufficient_evidence(monkeypatch) -> None:
    fake_rows = [
        {
            "id": "LOW01",
            "label": "LOW01 · Tiny Bistro",
            "city": "Pune",
            "cuisine": "Healthy",
            "objective": "orders",
            "campaign_count": 1,
            "current_spend_inr": 2500.0,
            "budget_cap_inr": 15000.0,
            "clicks": 45,
            "attributed_orders_24h": 8,
            "attributed_gmv_24h_inr": 12000.0,
        },
        {
            "id": "HIGH01",
            "label": "HIGH01 · High Volume Kitchen",
            "city": "Pune",
            "cuisine": "Healthy",
            "objective": "orders",
            "campaign_count": 1,
            "current_spend_inr": 25000.0,
            "budget_cap_inr": 60000.0,
            "clicks": 900,
            "attributed_orders_24h": 120,
            "attributed_gmv_24h_inr": 95000.0,
        },
        {
            "id": "LOW_ROAS_01",
            "label": "LOW_ROAS_01 · Steady Kitchen",
            "city": "Delhi",
            "cuisine": "North Indian",
            "objective": "orders",
            "campaign_count": 1,
            "current_spend_inr": 20000.0,
            "budget_cap_inr": 60000.0,
            "clicks": 800,
            "attributed_orders_24h": 40,
            "attributed_gmv_24h_inr": 22000.0,
        },
    ]

    monkeypatch.setattr(
        BudgetOptimizerService,
        "_fetch_grouped_rows",
        lambda self, group_by, city, objective: fake_rows,
    )

    with _client() as client:
        res = client.get("/api/v1/analytics/budget-optimizer?group_by=campaign")
        assert res.status_code == 200
        data = res.json()
        low = next(r for r in data["recommendations"] if r["id"] == "LOW01")
        assert low["action"] == "Insufficient evidence"
        assert low["confidence_label"] == "Insufficient evidence"
        assert low["delta_inr"] == 0.0
        assert low["delta_pct"] == 0.0


def test_city_campaign_cuisine_grouping_and_filters() -> None:
    with _client() as client:
        r_city = client.get("/api/v1/analytics/budget-optimizer?group_by=city")
        assert r_city.status_code == 200
        assert r_city.json()["summary"]["unit_count"] == 9

        r_cuisine = client.get("/api/v1/analytics/budget-optimizer?group_by=cuisine")
        assert r_cuisine.status_code == 200
        assert r_cuisine.json()["summary"]["unit_count"] == 8

        r_filtered = client.get(
            "/api/v1/analytics/budget-optimizer?group_by=campaign&city=Pune&objective=orders"
        )
        assert r_filtered.status_code == 200
        recs = r_filtered.json()["recommendations"]
        assert len(recs) > 0
        assert all(r["city"] == "Pune" and r["objective"] == "orders" for r in recs)


def test_invalid_query_parameters_rejected() -> None:
    with _client() as client:
        assert client.get("/api/v1/analytics/budget-optimizer?group_by=region").status_code == 422
        assert client.get("/api/v1/analytics/budget-optimizer?objective=clicks").status_code == 422
        assert client.get("/api/v1/analytics/budget-optimizer?max_shift_pct=0.01").status_code == 422
        assert client.get("/api/v1/analytics/budget-optimizer?max_shift_pct=0.80").status_code == 422


def test_observational_not_causal_disclaimer_and_kolkata_guardrail() -> None:
    with _client() as client:
        res = client.get("/api/v1/analytics/budget-optimizer?group_by=city")
        assert res.status_code == 200
        data = res.json()
        pcc = data["platform_causal_context"]
        assert pcc["platform_attributed_roas_24h"] == 3.1243
        assert pcc["platform_causal_iroas"] == 0.9973
        assert pcc["platform_causal_iroas_ci_95"] == [0.7559, 1.2745]
        caveats_text = " ".join(data["caveats"]).lower()
        assert "not causal iroas" in caveats_text
        assert "0.9973x" in caveats_text
        assert data["constraints"]["kolkata_outage_guardrail"] is True

        kol = next(r for r in data["recommendations"] if r["city"] == "Kolkata")
        assert kol["action"] != "Decrease"
        if kol["action"] == "Hold" and "Kolkata guardrail" in kol["reason"]:
            assert "7.4.0" in kol["reason"]


def test_empty_filter_and_read_only_sql_guarantee() -> None:
    source = inspect.getsource(bo_mod)
    assert not re.search(
        r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|COPY)\b",
        source,
    )
    assert "connect(read_only=True)" in source

    with _client() as client:
        res = client.get("/api/v1/analytics/budget-optimizer?group_by=campaign&city=UnknownCity")
        assert res.status_code == 200
        data = res.json()
        assert data["summary"]["unit_count"] == 0
        assert data["summary"]["total_current_spend_inr"] == 0.0
        assert data["recommendations"] == []
