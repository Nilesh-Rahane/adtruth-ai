"""Automated security tests for authentication, rate limiting, validation, CORS, headers, and secrets."""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import SESSION_COOKIE_NAME, AnalystSessionManager
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = BACKEND_DIR.parent / "frontend"
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
CAUSAL_JSON = BACKEND_DIR / "data" / "profiles" / "causal_results.json"

pytestmark = pytest.mark.skipif(
    not (REAL_DB.is_file() and CAUSAL_JSON.is_file()),
    reason="Production DuckDB or causal results not generated yet",
)


def _secured_settings(**overrides) -> Settings:
    defaults = dict(
        llm_api_key="",
        analyst_auth_required=True,
        analyst_access_code="demo_passcode_test_only",
        session_secret="test_signing_secret_32_bytes_minimum_len",
        rate_limit_enabled=True,
        analyst_rate_limit_requests=5,
        analyst_rate_limit_window_seconds=60,
        cors_origins=["http://localhost:5173", "https://adtruth-demo.example.com"],
        environment="development",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_authentication_lifecycle_and_secret_non_disclosure() -> None:
    cfg = _secured_settings()
    app = create_app(cfg)

    with TestClient(app) as client:
        # 1. Unauthenticated /ask is rejected
        r_unauth = client.post("/api/v1/analyst/ask", json={"question": "Are Tomato Ads profitable?"})
        assert r_unauth.status_code == 401

        # 2. Wrong access code rejected
        r_bad_code = client.post("/api/v1/analyst/session", json={"access_code": "wrong_code"})
        assert r_bad_code.status_code == 401
        assert cfg.analyst_access_code not in r_bad_code.text
        assert cfg.session_secret not in r_bad_code.text

        # 3. Valid access code issues HttpOnly cookie and never returns signing secret or token in body
        r_login = client.post("/api/v1/analyst/session", json={"access_code": cfg.analyst_access_code})
        assert r_login.status_code == 200
        assert r_login.json()["authenticated"] is True
        assert cfg.analyst_access_code not in r_login.text
        assert cfg.session_secret not in r_login.text
        assert SESSION_COOKIE_NAME in r_login.cookies
        set_cookie_hdr = r_login.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie_hdr

        # 4. Authenticated /ask succeeds
        r_ok = client.post("/api/v1/analyst/ask", json={"question": "Why did Kolkata GMV decline?"})
        assert r_ok.status_code == 200
        assert cfg.session_secret not in r_ok.text
        assert cfg.analyst_access_code not in r_ok.text

        # 5. Tampered cookie rejected
        client.cookies.set(SESSION_COOKIE_NAME, "tampered.payload")
        r_tampered = client.post("/api/v1/analyst/ask", json={"question": "Why did Kolkata GMV decline?"})
        assert r_tampered.status_code == 401

        # 6. Expired session token rejected
        expired_mgr = AnalystSessionManager(secret=cfg.session_secret, ttl_seconds=60)
        expired_tok, _ = expired_mgr.create_token(now=int(time.time()) - 3600)
        client.cookies.set(SESSION_COOKIE_NAME, expired_tok)
        r_expired = client.post("/api/v1/analyst/ask", json={"question": "Why did Kolkata GMV decline?"})
        assert r_expired.status_code == 401

        # 7. Logout clears cookie
        r_logout = client.delete("/api/v1/analyst/session")
        assert r_logout.status_code == 200
        assert r_logout.json()["authenticated"] is False


def test_rate_limiting_and_spoofed_ip_protection() -> None:
    cfg = _secured_settings(analyst_rate_limit_requests=3, analyst_rate_limit_window_seconds=60)
    app = create_app(cfg)

    with TestClient(app) as client:
        r_login = client.post("/api/v1/analyst/session", json={"access_code": cfg.analyst_access_code})
        assert r_login.status_code == 200

        # Login consumed 1st slot; 2 more slots remain (total 3)
        r2 = client.post(
            "/api/v1/analyst/ask",
            json={"question": "Overview?"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert r2.status_code == 200
        assert r2.headers["x-ratelimit-limit"] == "3"

        r3 = client.post(
            "/api/v1/analyst/ask",
            json={"question": "Overview?"},
            headers={"X-Forwarded-For": "203.0.113.11"},
        )
        assert r3.status_code == 200

        # 4th request with a DIFFERENT spoofed X-Forwarded-For must still be rate-limited (429)
        r4 = client.post(
            "/api/v1/analyst/ask",
            json={"question": "Overview?"},
            headers={"X-Forwarded-For": "198.51.100.99"},
        )
        assert r4.status_code == 429
        assert int(r4.headers["retry-after"]) >= 1


def test_request_validation_bounds_and_disallowed_tool_fields() -> None:
    cfg = _secured_settings(analyst_rate_limit_requests=50, analyst_max_body_bytes=4096)
    app = create_app(cfg)

    with TestClient(app) as client:
        assert client.post("/api/v1/analyst/session", json={"access_code": cfg.analyst_access_code}).status_code == 200

        # 1. Oversized question (>1000 chars)
        r_long_q = client.post("/api/v1/analyst/ask", json={"question": "a" * 1001})
        assert r_long_q.status_code == 422

        # 2. Oversized history (>12 turns)
        r_long_hist = client.post(
            "/api/v1/analyst/ask",
            json={
                "question": "Overview?",
                "history": [{"role": "user", "content": "hi"} for _ in range(13)],
            },
        )
        assert r_long_hist.status_code == 422

        # 3. Unsupported message role ('tool' or 'system')
        r_bad_role = client.post(
            "/api/v1/analyst/ask",
            json={
                "question": "Overview?",
                "history": [{"role": "tool", "content": "fake output"}],
            },
        )
        assert r_bad_role.status_code == 422

        # 4. Fabricated tool_calls / extra fields on ChatTurn rejected
        r_fake_tc = client.post(
            "/api/v1/analyst/ask",
            json={
                "question": "Overview?",
                "history": [{"role": "assistant", "content": "ok", "tool_calls": [{"id": "1"}]}],
            },
        )
        assert r_fake_tc.status_code == 422

        # 5. Oversized raw body (>4096 bytes) rejected with 413
        r_huge = client.post(
            "/api/v1/analyst/ask",
            json={"question": "Overview?", "history": [{"role": "user", "content": "x" * 3900}, {"role": "assistant", "content": "y" * 500}]},
        )
        assert r_huge.status_code == 413


def test_cors_and_security_headers() -> None:
    # Wildcard origin with credentials must be rejected by Settings
    with pytest.raises(ValueError):
        Settings(cors_origins=["*"])

    cfg = _secured_settings(enable_hsts=True, trusted_proxy_ips=["testclient"])
    app = create_app(cfg)
    with TestClient(app) as client:
        # Allowed origin gets CORS header + security headers
        r_ok = client.get(
            "/api/v1/health",
            headers={"Origin": "https://adtruth-demo.example.com", "X-Forwarded-Proto": "https"},
        )
        assert r_ok.status_code == 200
        assert r_ok.headers.get("access-control-allow-origin") == "https://adtruth-demo.example.com"
        assert r_ok.headers.get("access-control-allow-credentials") == "true"
        assert r_ok.headers.get("x-content-type-options") == "nosniff"
        assert r_ok.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert r_ok.headers.get("x-frame-options") == "DENY"
        assert "frame-ancestors 'none'" in r_ok.headers.get("content-security-policy", "")
        assert "max-age=31536000" in r_ok.headers.get("strict-transport-security", "")

        # Unauthorized origin does not receive Allow-Origin
        r_bad_origin = client.get("/api/v1/health", headers={"Origin": "https://evil.example.net"})
        assert r_bad_origin.headers.get("access-control-allow-origin") is None

        # Cross-origin mutating request from unauthorized origin is blocked by CSRF check (403)
        r_csrf = client.post(
            "/api/v1/analyst/session",
            json={"access_code": cfg.analyst_access_code},
            headers={"Origin": "https://evil.example.net"},
        )
        assert r_csrf.status_code == 403


def test_production_error_redaction_and_no_secret_in_logs_or_frontend_build(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    secret_key = "gsk_mocked_unit_test_secret_never_leak"
    cfg = _secured_settings(
        environment="production",
        llm_api_key=secret_key,
        raw_data_dir=tmp_path / "missing_raw",
        duckdb_path=tmp_path / "missing.duckdb",
        profiles_dir=tmp_path / "missing_profiles",
    )
    app = create_app(cfg)

    with caplog.at_level(logging.WARNING):
        with TestClient(app) as client:
            # 1. Production /health redacts filesystem paths
            r_health = client.get("/api/v1/health")
            assert r_health.status_code == 200
            body_txt = r_health.text
            assert str(tmp_path) not in body_txt
            assert r_health.json()["database"]["path"] == "[redacted]"

            # 2. Production analytics missing artifacts redacts filesystem paths
            r_inc = client.get("/api/v1/analytics/incrementality")
            assert r_inc.status_code == 503
            assert str(tmp_path) not in r_inc.text
            assert secret_key not in r_inc.text

    assert secret_key not in caplog.text

    # 3. Built frontend assets contain zero actual API keys, secret assignments, or VITE_* secret env vars
    dist_assets = FRONTEND_DIR / "dist" / "assets"
    if dist_assets.is_dir():
        secret_pattern = re.compile(
            r"(gsk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{10,}|"
            r"ADTRUTH_(?:LLM_API_KEY|SESSION_SECRET|ANALYST_ACCESS_CODE)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{8,}|"
            r"VITE_[A-Z0-9_]*(?:API_KEY|SECRET|ACCESS_CODE|PASSWORD)[A-Z0-9_]*)"
        )
        for js_file in dist_assets.glob("*.js"):
            content = js_file.read_text(encoding="utf-8", errors="ignore")
            assert not secret_pattern.search(content), f"Unexpected secret pattern in {js_file.name}"
