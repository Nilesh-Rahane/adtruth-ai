"""Smoke tests for all 5 Streamlit pages using AppTest and mocked API transport."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest
from streamlit.testing.v1 import AppTest

STREAMLIT_APP_DIR = Path(__file__).resolve().parents[1]
APP_FILE = str(STREAMLIT_APP_DIR / "app.py")


def _mock_payloads() -> Dict[str, Any]:
    return {
        "/api/v1/health": {"status": "ok"},
        "/api/v1/analytics/cities": {
            "city_count": 2,
            "cities": [
                {
                    "city": "Ahmedabad",
                    "is_wave_1_city": False,
                    "boost_restaurants": 41,
                    "ad_spend_inr": 650000.0,
                    "ad_clicks": 61000,
                    "ctr_viewable": 0.0538,
                    "ctr_served": 0.035,
                },
                {
                    "city": "Kolkata",
                    "is_wave_1_city": True,
                    "boost_restaurants": 45,
                    "ad_spend_inr": 800000.0,
                    "ad_clicks": 75000,
                    "ctr_viewable": 0.032,
                    "ctr_served": 0.021,
                },
            ],
        },
        "/api/v1/analytics/overview": {
            "applied_filters": {"is_filtered": False},
            "summary": {
                "delivered_orders": 766975,
                "filtered_delivered_gmv_inr": 440228493.0,
                "filtered_ad_spend_inr": 7774394.02,
                "total_restaurants": 1080,
                "boost_restaurants": 411,
                "total_campaigns": 411,
                "total_clicks": 804876,
            },
            "semantic_metrics": {
                "click_attributed_roas": {"value": 3.12},
                "average_order_value": {"value": 573.98},
                "ctr": {"value": 0.0352},
                "payment_failure_rate": {"value": 0.0156},
            },
            "causal_incrementality": {
                "observational_click_attributed_roas_24h": 3.1243,
                "incremental_roas": {"estimate": 0.9973, "ci_95_low": 0.7559, "ci_95_high": 1.2745},
                "incremental_orders": {"estimate": 13501.0, "ci_95_low": 10549.0, "ci_95_high": 16608.0},
                "incremental_gmv_inr": {"estimate": 7752472.0, "ci_95_low": 5876113.0, "ci_95_high": 9907730.0},
            },
            "weekly_trend": [
                {"iso_week": "2026-W34", "delivered_gmv_inr": 17249386.0, "ad_spend_inr": 420000.0, "has_kolkata_v740_incident": False},
                {"iso_week": "2026-W35", "delivered_gmv_inr": 17364122.0, "ad_spend_inr": 430000.0, "has_kolkata_v740_incident": True},
            ],
            "caveats": ["Observational ROAS is non-causal."],
        },
        "/api/v1/analytics/campaigns": {
            "summary": {
                "campaign_count": 411,
                "orders_objective_count": 317,
                "visibility_objective_count": 94,
                "ended_early_count": 77,
                "avg_duration_days": 54.0,
                "avg_cpc_bid_inr": 9.8,
                "avg_daily_budget_inr": 750.0,
            },
            "campaigns": [
                {
                    "campaign_id": "CMP0161",
                    "restaurant_id": "RCHE093",
                    "city": "Chennai",
                    "objective": "orders",
                    "start_date": "2026-06-01",
                    "end_date": "2026-10-04",
                    "spend_inr": 40783.67,
                    "clicks": 3345,
                    "pre_start_clicks": 4,
                    "pre_start_impression_days": 1,
                    "ctr_viewable": 0.0408,
                }
            ],
        },
        "/api/v1/analytics/incrementality": {
            "methodology": {
                "primary_estimator": "Callaway & Sant'Anna (2021) group-time ATT(g,t)",
                "inference": "Bayesian cluster bootstrap (400 draws)",
                "control_group_primary": "Never-treated restaurants (n=669)",
            },
            "headline_incrementality": {
                "att_orders_per_restaurant_week": {"estimate": 2.95, "ci_95_low": 2.33, "ci_95_high": 3.60},
                "att_gmv_per_restaurant_week_inr": {"estimate": 1695.0, "ci_95_low": 1285.0, "ci_95_high": 2167.0},
                "incremental_orders": {"estimate": 13501.0, "ci_95_low": 10549.0, "ci_95_high": 16608.0},
                "incremental_gmv_inr": {"estimate": 7752472.0, "ci_95_low": 5876113.0, "ci_95_high": 9907730.0},
                "incremental_roas": {"estimate": 0.9973, "ci_95_low": 0.7559, "ci_95_high": 1.2745},
            },
            "propensity_diagnostics": {
                "propensity_auc": 0.7815,
                "ipw_control_effective_sample_size": 240.9,
                "ipw_weighted_smds": {"rating": 0.073},
                "psm_matched_unique_restaurants": 635,
                "psm_matched_controls": 224,
            },
            "primary_orders": {
                "pre_trend_test": {"p_value": 0.1916},
                "event_study": [{"event_time": -1, "estimate": 0.0, "ci_95_low": 0.0, "ci_95_high": 0.0}],
            },
            "primary_gmv": {
                "pre_trend_test": {"p_value": 0.5441},
                "event_study": [{"event_time": -1, "estimate": 0.0, "ci_95_low": 0.0, "ci_95_high": 0.0}],
            },
            "city_heterogeneity": [
                {
                    "city": "Ahmedabad",
                    "is_wave_1": False,
                    "n_treated_obs": 466,
                    "ad_spend_inr": 650000.0,
                    "incremental_orders": {"estimate": 1700.0, "ci_95_low": 824.0, "ci_95_high": 2557.0},
                    "incremental_roas": 1.56,
                }
            ],
            "robustness_checks": {
                "cs_did_ipw_inc_roas": {"estimate": 1.03, "ci_95_low": 0.76, "ci_95_high": 1.32},
                "cs_did_ipw_orders_pretrend": {"p_value": 0.0113, "parallel_trends_pass": False},
                "cs_did_psm_matched_inc_roas_point": 1.008,
                "cs_did_psm_matched_orders_pretrend": {"p_value": 0.52, "parallel_trends_pass": True},
                "cs_did_post_start_itt_inc_roas_point": 0.99,
                "cs_did_full_active_weeks_inc_roas_point": 1.01,
            },
        },
        "/api/v1/analytics/anomalies": {
            "validation_summary": {"passed_count": 21, "warn_count": 1, "fail_count": 0},
            "audit_findings": {
                "duplicate_orders": {"summary": {"extra_rows": 1200, "duplicate_order_id_groups": 1200}, "decision": "Deduplicated"},
                "missing_customer_ids": {"summary": {"missing_count": 4800, "missing_pct": 0.59}, "decision": "Flagged"},
                "legacy_city_aliases": {"total_raw_mismatched_rows": 1200, "decision": "Standardized"},
                "pre_campaign_start_clicks": {"decision": "Preserved"},
                "pre_campaign_start_impressions": {"decision": "Preserved"},
                "campaign_and_city_rollout": {"wave_1_cities": ["Bengaluru", "Mumbai", "Delhi", "Kolkata"], "decision": "Verified"},
                "duplicate_click_burst": {"pair_count": 1, "decision": "Preserved"},
                "kolkata_week21_app_version_anomaly": {
                    "kolkata_weeks_19_to_23": [
                        {"dataset_week": 20, "iso_week": "2026-W34", "delivered_items_gmv": 1898272.0, "payment_fail_pct": 1.5},
                        {"dataset_week": 21, "iso_week": "2026-W35", "delivered_items_gmv": 1502415.0, "payment_fail_pct": 18.59},
                    ],
                    "v740_payment_method_failure_rates": [
                        {"payment_method": "UPI", "total_orders": 942, "payment_failed": 607, "fail_pct": 64.44}
                    ],
                    "decision": "Preserved and flagged",
                },
            },
            "kolkata_causal_sensitivity": {
                "cs_did_baseline_all": {"inc_roas_point": 0.9973},
                "cs_did_exclude_kolkata_week21": {"inc_roas_point": 1.0044},
                "cs_did_exclude_kolkata_entirely": {"inc_roas_point": 1.0296},
                "kolkata_only_diagnostics": {
                    "total_attempts_all_weeks": {"estimate": 2.48, "ci_95_low": 0.80, "ci_95_high": 4.14},
                    "delivered_orders_excl_week21": {"estimate": 2.44, "ci_95_low": 0.67, "ci_95_high": 4.13},
                },
            },
        },
        "/api/v1/analytics/questions": {
            "question": {
                "id": 10,
                "details": {
                    "lowest_week": {
                        "delivered_gmv_inr": 1498844.0,
                        "prev_week_gmv_inr": 1895020.0,
                        "wow_diff_inr": -396176.0,
                        "wow_pct_change": -20.91,
                    }
                },
            }
        },
        "/api/v1/analyst/suggestions": {
            "suggestions": ["Are Tomato Ads actually profitable?"],
            "tools": ["get_incrementality"],
            "provider": "openai_compatible",
            "llm_configured": True,
            "model": "openai/gpt-oss-120b",
        },
        "/api/v1/analyst/session": {
            "authenticated": False,
            "auth_required": True,
            "access_code_required": False,
            "public_demo_mode": True,
        },
    }


def _build_mock_client(*, access_code_required: bool = False):
    from src.api_client import AdTruthApiClient

    payloads = _mock_payloads()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/analyst/session" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "authenticated": False,
                    "auth_required": True,
                    "access_code_required": access_code_required,
                    "public_demo_mode": not access_code_required,
                },
            )
        if path == "/api/v1/analyst/session" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8") or "{}")
            if access_code_required and body.get("access_code") != "valid_demo_code":
                return httpx.Response(401, json={"detail": "Invalid analyst access code."})
            return httpx.Response(
                200,
                headers={"set-cookie": "adtruth_analyst_session=mock.cookie; HttpOnly; Path=/"},
                json={
                    "authenticated": True,
                    "auth_required": True,
                    "access_code_required": access_code_required,
                    "public_demo_mode": not access_code_required,
                },
            )
        if path == "/api/v1/analyst/ask" and request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "answer": "Incremental ROAS is 0.9973x (95% CI [0.7559, 1.2745]).",
                    "mode": "llm_tool_calling",
                    "provider": "openai_compatible",
                    "model": "openai/gpt-oss-120b",
                    "tools_used": [{"tool": "get_incrementality", "arguments": {}}],
                    "grounding_audit": {"verified": True, "verified_ci_count": 1, "ungrounded_ci_claims": []},
                    "kpi_cards": [{"label": "iROAS", "value": "1.00x", "sub": "95% CI [0.76x, 1.27x]"}],
                    "limitations": ["Self-selected adoption."],
                },
            )
        if path in payloads:
            return httpx.Response(200, json=payloads[path])
        return httpx.Response(404, json={"detail": "Not found"})

    return AdTruthApiClient(base_url="http://testserver", transport=httpx.MockTransport(handler))


def test_all_five_streamlit_pages_render_without_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADTRUTH_BACKEND_URL", "http://testserver")
    at = AppTest.from_file(APP_FILE, default_timeout=15)
    at.session_state["api_client"] = _build_mock_client(access_code_required=False)
    at.run()
    assert not at.exception

    for page_name in (
        "Executive Overview",
        "Campaign Performance",
        "Causal Incrementality",
        "Anomaly Investigation",
        "AI Analyst",
    ):
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Exception on page {page_name}: {at.exception}"

    # Submit a question on AI Analyst page
    at.chat_input[0].set_value("Are Tomato Ads profitable?").run()
    assert not at.exception
    assert any("0.9973x" in m.value for m in at.markdown)


def test_streamlit_analyst_respects_access_code_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADTRUTH_BACKEND_URL", "http://testserver")
    at = AppTest.from_file(APP_FILE, default_timeout=15)
    at.session_state["api_client"] = _build_mock_client(access_code_required=True)
    at.run()
    at.sidebar.radio[0].set_value("AI Analyst").run()
    assert not at.exception
    # Access-code unlock form should be shown (no chat_input until unlocked)
    assert len(at.chat_input) == 0
    assert any("AI Analyst Session Required" in w.value for w in at.warning)

    # Unlock with valid access code
    at.text_input[0].set_value("valid_demo_code").run()
    at.button[0].click().run()
    assert not at.exception
    assert len(at.chat_input) == 1


def test_two_streamlit_sessions_preserve_independent_cookies_across_reruns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two independent Streamlit AppTest sessions must not share AdTruthApiClient or cookies."""
    from src.api_client import AdTruthApiClient

    monkeypatch.setenv("ADTRUTH_BACKEND_URL", "http://testserver")
    payloads = _mock_payloads()
    counter = {"n": 0}
    ask_cookies: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/analyst/session" and request.method == "GET":
            return httpx.Response(
                200,
                json={"authenticated": False, "auth_required": True, "access_code_required": False, "public_demo_mode": True},
            )
        if path == "/api/v1/analyst/session" and request.method == "POST":
            counter["n"] += 1
            tok = f"st_sess_{counter['n']}.sig"
            return httpx.Response(
                200,
                headers={"set-cookie": f"adtruth_analyst_session={tok}; HttpOnly; Path=/"},
                json={"authenticated": True, "auth_required": True, "access_code_required": False, "public_demo_mode": True},
            )
        if path == "/api/v1/analyst/ask" and request.method == "POST":
            ask_cookies.append(request.headers.get("cookie", ""))
            return httpx.Response(200, json={"answer": "Verified.", "mode": "tool_grounded_fallback"})
        if path in payloads:
            return httpx.Response(200, json=payloads[path])
        return httpx.Response(404)

    at1 = AppTest.from_file(APP_FILE, default_timeout=15)
    at1.session_state["api_client"] = AdTruthApiClient(base_url="http://testserver", transport=httpx.MockTransport(handler))
    at1.run()
    at1.sidebar.radio[0].set_value("AI Analyst").run()

    at2 = AppTest.from_file(APP_FILE, default_timeout=15)
    at2.session_state["api_client"] = AdTruthApiClient(base_url="http://testserver", transport=httpx.MockTransport(handler))
    at2.run()
    at2.sidebar.radio[0].set_value("AI Analyst").run()

    assert at1.session_state["api_client"] is not at2.session_state["api_client"]

    # Rerun user 1 and user 2 with chat inputs and verify each preserves its own cookie
    at1.chat_input[0].set_value("User 1 question").run()
    at2.chat_input[0].set_value("User 2 question").run()
    assert len(ask_cookies) == 2
    assert "adtruth_analyst_session=st_sess_1.sig" in ask_cookies[0]
    assert "adtruth_analyst_session=st_sess_2.sig" in ask_cookies[1]
