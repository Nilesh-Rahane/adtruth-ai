"""Tests for Phase 1 Restaurant Portal backend authentication, isolation, and analytics."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import (
    RESTAURANT_SESSION_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    RestaurantSessionManager,
)
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
CAUSAL_JSON = BACKEND_DIR / "data" / "profiles" / "causal_results.json"

pytestmark = pytest.mark.skipif(
    not (REAL_DB.is_file() and CAUSAL_JSON.is_file()),
    reason="Production DuckDB or causal results not generated yet",
)


def _settings(**overrides) -> Settings:
    defaults = dict(
        llm_api_key="",
        analyst_auth_required=True,
        public_demo_mode=False,
        analyst_access_code="analyst_demo_secret",
        restaurant_portal_access_code="rest_demo_secret",
        restaurant_session_secret="restaurant_signing_secret_32bytes_min",
        session_secret="analyst_signing_secret_32bytes_minimum",
        rate_limit_enabled=True,
        analyst_rate_limit_requests=30,
        analyst_rate_limit_window_seconds=60,
        environment="development",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_restaurant_session_token_signature_and_expiration():
    mgr = RestaurantSessionManager(secret="strong_test_secret_32_bytes_minimum", ttl_seconds=120)
    token, claims = mgr.create_token("RAHM001", now=1000)
    assert claims.restaurant_id == "RAHM001"
    assert claims.exp == 1120

    verified = mgr.verify_token(token, now=1050)
    assert verified is not None
    assert verified.restaurant_id == "RAHM001"

    # Expired token rejected
    assert mgr.verify_token(token, now=1120) is None

    # Tampered signature rejected
    tampered = token[:-4] + ("aaaa" if not token.endswith("aaaa") else "bbbb")
    assert mgr.verify_token(tampered, now=1050) is None


def test_restaurant_auth_lifecycle_and_validation():
    with TestClient(create_app(_settings())) as client:
        # Missing credentials / wrong code -> 401
        r_missing = client.post("/api/v1/restaurant/session", json={"restaurant_id": "RAHM001"})
        assert r_missing.status_code == 401

        r_wrong = client.post(
            "/api/v1/restaurant/session",
            json={"restaurant_id": "RAHM001", "access_code": "wrong_code"},
        )
        assert r_wrong.status_code == 401

        # Invalid restaurant_id -> 404
        r_bad_id = client.post(
            "/api/v1/restaurant/session",
            json={"restaurant_id": "RDOESNOTEXIST", "access_code": "rest_demo_secret"},
        )
        assert r_bad_id.status_code == 404

        # Valid demo access code + valid restaurant_id -> 200 + HttpOnly cookie
        r_ok = client.post(
            "/api/v1/restaurant/session",
            json={"restaurant_id": "RAHM001", "access_code": "rest_demo_secret"},
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["authenticated"] is True
        assert body["restaurant"]["restaurant_id"] == "RAHM001"
        assert RESTAURANT_SESSION_COOKIE_NAME in client.cookies


def test_restaurant_portal_isolation_idor_and_analyst_non_interference():
    with TestClient(create_app(_settings())) as client:
        # Unauthenticated portal request -> 401
        assert client.get("/api/v1/restaurant/portal").status_code == 401

        # Authenticate as Restaurant A (RAHM001)
        r_login = client.post(
            "/api/v1/restaurant/session",
            json={"restaurant_id": "RAHM001", "access_code": "rest_demo_secret"},
        )
        assert r_login.status_code == 200

        # Conflicting restaurant_id query param -> 403 Forbidden (no IDOR)
        r_idor = client.get("/api/v1/restaurant/portal", params={"restaurant_id": "RCHE093"})
        assert r_idor.status_code == 403

        # Matching or omitted query param -> 200 scoped strictly to RAHM001
        r_portal = client.get("/api/v1/restaurant/portal")
        assert r_portal.status_code == 200
        data = r_portal.json()
        assert data["restaurant"]["restaurant_id"] == "RAHM001"

        # Restaurant session must NOT grant AI Analyst access
        r_analyst = client.post("/api/v1/analyst/ask", json={"question": "What is incremental ROAS?"})
        assert r_analyst.status_code == 401

        # Obtain AI Analyst session too, then logout restaurant -> Analyst session remains intact
        r_asess = client.post("/api/v1/analyst/session", json={"access_code": "analyst_demo_secret"})
        assert r_asess.status_code == 200
        assert SESSION_COOKIE_NAME in client.cookies

        r_logout = client.post("/api/v1/restaurant/logout")
        assert r_logout.status_code == 200
        assert r_logout.json()["authenticated"] is False
        assert client.get("/api/v1/restaurant/portal").status_code == 401
        assert client.post("/api/v1/analyst/ask", json={"question": "What is incremental ROAS?"}).status_code == 200


def test_restaurant_portal_data_accuracy_and_causal_guardrails():
    with TestClient(create_app(_settings())) as client:
        client.post(
            "/api/v1/restaurant/session",
            json={"restaurant_id": "RAHM001", "access_code": "rest_demo_secret"},
        )
        data = client.get("/api/v1/restaurant/portal").json()

        assert data["restaurant"]["name"] == "Ahm Healthy Kitchen 1"
        assert data["restaurant"]["participated_in_boost"] is True
        s = data["summary"]
        assert s["delivered_orders"] == 902
        assert s["delivered_gmv_inr"] == pytest.approx(499666.0, abs=0.01)
        assert s["ad_spend_inr"] == pytest.approx(15435.6, abs=0.01)
        assert s["ad_clicks"] == 1589
        assert s["attributed_orders_24h"] == 86
        assert s["attributed_gmv_24h_inr"] == pytest.approx(47274.0, abs=0.01)
        assert s["click_attributed_roas"] == pytest.approx(3.0627, abs=1e-3)
        assert s["roas_type"] == "observational_24h_last_click"

        # Weekly metrics sum matches overall delivered orders & GMV
        weekly = data["weekly_performance"]
        assert len(weekly) == 26
        assert sum(w["delivered_orders"] for w in weekly) == s["delivered_orders"]
        assert sum(w["delivered_gmv_inr"] for w in weekly) == pytest.approx(s["delivered_gmv_inr"], abs=0.1)
        assert sum(w["attributed_orders_24h"] for w in weekly) == s["attributed_orders_24h"]

        # Causal guardrails: no individual causal iROAS; platform context clearly labeled
        assert "incremental_roas" not in s
        assert "incremental_orders" not in s
        pcc = data["platform_causal_context"]
        assert pcc["scope"] == "platform_wide_not_restaurant_level"
        assert pcc["platform_causal_iroas"] == pytest.approx(0.9973, abs=1e-4)
        assert pcc["platform_causal_iroas_ci_95"] == [0.7559, 1.2745]
        assert pcc["platform_incremental_orders"] == 13501


def test_restaurant_with_no_campaign_and_zero_spend():
    with TestClient(create_app(_settings())) as client:
        client.post(
            "/api/v1/restaurant/session",
            json={"restaurant_id": "RAHM000", "access_code": "rest_demo_secret"},
        )
        data = client.get("/api/v1/restaurant/portal").json()
        assert data["restaurant"]["restaurant_id"] == "RAHM000"
        assert data["restaurant"]["participated_in_boost"] is False
        assert data["campaign"] is None
        assert data["summary"]["ad_spend_inr"] == 0.0
        assert data["summary"]["click_attributed_roas"] is None
        assert data["summary"]["viewable_ctr"] is None
        assert data["summary"]["delivered_orders"] == 652


def test_restaurant_demo_session_and_isolation():
    with TestClient(create_app(_settings())) as client:
        # Reject arbitrary restaurant_id in body
        r_arb = client.post("/api/v1/restaurant/demo-session", json={"restaurant_id": "RCHE093"})
        assert r_arb.status_code == 422

        # Allowed demo access (no credentials required, locked to RAHM001)
        r_demo = client.post("/api/v1/restaurant/demo-session")
        assert r_demo.status_code == 200
        body = r_demo.json()
        assert body["authenticated"] is True
        assert body["restaurant"]["restaurant_id"] == "RAHM001"
        assert RESTAURANT_SESSION_COOKIE_NAME in client.cookies

        # Portal loads RAHM001, rejects other restaurant_id with 403
        r_portal = client.get("/api/v1/restaurant/portal")
        assert r_portal.status_code == 200
        assert r_portal.json()["restaurant"]["restaurant_id"] == "RAHM001"
        assert client.get("/api/v1/restaurant/portal", params={"restaurant_id": "RCHE093"}).status_code == 403

        # Demo restaurant session does not grant AI Analyst access
        assert client.post("/api/v1/analyst/ask", json={"question": "What is incremental ROAS?"}).status_code == 401

        # Logout clears demo session
        assert client.post("/api/v1/restaurant/logout").status_code == 200
        assert client.get("/api/v1/restaurant/portal").status_code == 401


def test_restaurant_demo_session_rate_limiting():
    with TestClient(
        create_app(_settings(analyst_rate_limit_requests=2, analyst_rate_limit_window_seconds=60))
    ) as client:
        assert client.post("/api/v1/restaurant/demo-session").status_code == 200
        assert client.post("/api/v1/restaurant/demo-session").status_code == 200
        r3 = client.post("/api/v1/restaurant/demo-session")
        assert r3.status_code == 429
        assert "retry-after" in {k.lower() for k in r3.headers.keys()}


def test_cookie_configuration_validation():
    # SameSite=None without Secure must be rejected
    with pytest.raises(ValueError, match="Secure"):
        Settings(
            environment="development",
            session_cookie_samesite="none",
            session_cookie_secure=False,
        )

    # Production with SameSite=None resolves Secure=True cleanly
    prod_cfg = Settings(
        environment="production",
        session_cookie_samesite="none",
        cors_origins=["https://adtruth-ai-web.vercel.app"],
    )
    assert prod_cfg.resolved_cookie_secure is True


def test_production_cookie_attributes_login_demo_logout_and_csrf():
    prod_cfg = _settings(
        environment="production",
        session_cookie_samesite="none",
        session_cookie_secure=True,
        cors_origins=["https://adtruth-ai-web.vercel.app"],
    )
    origin_hdr = {"Origin": "https://adtruth-ai-web.vercel.app"}
    bad_origin_hdr = {"Origin": "https://untrusted.example.com"}

    with TestClient(create_app(prod_cfg)) as client:
        # Untrusted origin rejected with 403
        assert (
            client.post(
                "/api/v1/restaurant/demo-session",
                headers=bad_origin_hdr,
            ).status_code
            == 403
        )

        # Normal login cookie attributes
        r_login = client.post(
            "/api/v1/restaurant/session",
            json={"restaurant_id": "RAHM001", "access_code": "rest_demo_secret"},
            headers=origin_hdr,
        )
        assert r_login.status_code == 200
        sc_login = r_login.headers.get("set-cookie", "").lower()
        assert "httponly" in sc_login
        assert "secure" in sc_login
        assert "samesite=none" in sc_login
        assert "path=/" in sc_login

        # Judge demo session cookie attributes
        r_demo = client.post("/api/v1/restaurant/demo-session", headers=origin_hdr)
        assert r_demo.status_code == 200
        sc_demo = r_demo.headers.get("set-cookie", "").lower()
        assert "httponly" in sc_demo
        assert "secure" in sc_demo
        assert "samesite=none" in sc_demo
        assert "path=/" in sc_demo

        # Logout cookie deletion attributes match creation attributes
        r_logout = client.post("/api/v1/restaurant/logout", headers=origin_hdr)
        assert r_logout.status_code == 200
        sc_logout = r_logout.headers.get("set-cookie", "").lower()
        assert "httponly" in sc_logout
        assert "secure" in sc_logout
        assert "samesite=none" in sc_logout
        assert "path=/" in sc_logout
        assert "max-age=0" in sc_logout
