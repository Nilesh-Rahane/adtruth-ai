"""Unit tests for the centralized Streamlit FastAPI client."""

from __future__ import annotations

import httpx
import pytest

from src.api_client import AdTruthApiClient, ApiClientError, resolve_backend_url, sanitize_error_text


def test_resolve_backend_url_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADTRUTH_BACKEND_URL", "https://api.example.com/")
    assert resolve_backend_url() == "https://api.example.com"


def test_api_client_endpoints_cookies_and_origin() -> None:
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path == "/api/v1/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/api/v1/analytics/overview":
            assert request.url.params["city"] == "Kolkata"
            assert request.url.params["start_week"] == "19"
            assert request.url.params["end_week"] == "23"
            return httpx.Response(200, json={"summary": {}, "weekly_trend": []})
        if request.url.path == "/api/v1/analyst/session" and request.method == "POST":
            assert request.headers.get("origin") == "https://demo.streamlit.app"
            return httpx.Response(
                200,
                headers={"set-cookie": "adtruth_analyst_session=signed.tok; HttpOnly; Path=/"},
                json={"authenticated": True, "auth_required": True, "access_code_required": False},
            )
        if request.url.path == "/api/v1/analyst/ask":
            assert request.headers.get("origin") == "https://demo.streamlit.app"
            assert "adtruth_analyst_session=signed.tok" in request.headers.get("cookie", "")
            return httpx.Response(200, json={"answer": "Grounded.", "mode": "tool_grounded_fallback"})
        return httpx.Response(404, json={"detail": "Not found"})

    client = AdTruthApiClient(
        base_url="http://testserver",
        origin="https://demo.streamlit.app",
        transport=httpx.MockTransport(handler),
    )
    assert client.health()["status"] == "ok"
    assert client.overview(city="Kolkata", start_week=19, end_week=23) == {"summary": {}, "weekly_trend": []}
    sess = client.create_analyst_session()
    assert sess["authenticated"] is True
    ask = client.ask_analyst("Why?")
    assert ask["answer"] == "Grounded."
    client.close()


def test_api_client_redacts_secrets_and_handles_errors() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"detail": "Invalid Bearer gsk_mocked_secret_1234567890 token"},
        )

    client = AdTruthApiClient(base_url="http://testserver", transport=httpx.MockTransport(handler))
    with pytest.raises(ApiClientError) as exc_info:
        client.ask_analyst("Hello")
    assert exc_info.value.status_code == 401
    assert "gsk_mocked_secret" not in str(exc_info.value)
    assert "[redacted]" in str(exc_info.value)
    assert sanitize_error_text("Traceback (most recent call last):\nsecret") == "Backend returned an internal error."
    client.close()


def test_api_client_handles_timeout_and_connect_error() -> None:
    def timeout_handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    c1 = AdTruthApiClient(base_url="http://testserver", transport=httpx.MockTransport(timeout_handler))
    with pytest.raises(ApiClientError, match="timed out"):
        c1.health()
    c1.close()

    def conn_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    c2 = AdTruthApiClient(base_url="http://testserver", transport=httpx.MockTransport(conn_handler))
    with pytest.raises(ApiClientError, match="Cannot reach AdTruth API"):
        c2.health()
    c2.close()


def test_two_api_clients_isolate_httpx_cookies_and_origin() -> None:
    """Separate AdTruthApiClient instances must never share HttpOnly cookies."""
    issued_counter = {"n": 0}
    seen_cookies: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analyst/session" and request.method == "POST":
            assert request.headers.get("origin") == "https://adtruth.streamlit.app"
            issued_counter["n"] += 1
            tok = f"user_{issued_counter['n']}.sig"
            return httpx.Response(
                200,
                headers={"set-cookie": f"adtruth_analyst_session={tok}; HttpOnly; Path=/"},
                json={"authenticated": True, "auth_required": True, "access_code_required": False},
            )
        if request.url.path == "/api/v1/analyst/session" and request.method == "DELETE":
            assert request.headers.get("origin") == "https://adtruth.streamlit.app"
            return httpx.Response(
                200,
                headers={"set-cookie": "adtruth_analyst_session=; Max-Age=0; Path=/"},
                json={"authenticated": False},
            )
        if request.url.path == "/api/v1/analyst/ask":
            cookie_hdr = request.headers.get("cookie", "")
            q = request.content.decode("utf-8")
            seen_cookies.append((q, cookie_hdr))
            return httpx.Response(200, json={"answer": "ok", "mode": "tool_grounded_fallback"})
        return httpx.Response(404)

    client_a = AdTruthApiClient(
        base_url="http://testserver",
        origin="https://adtruth.streamlit.app/",
        transport=httpx.MockTransport(handler),
    )
    client_b = AdTruthApiClient(
        base_url="http://testserver",
        origin="https://adtruth.streamlit.app/",
        transport=httpx.MockTransport(handler),
    )

    client_a.create_analyst_session()
    client_b.create_analyst_session()
    client_a.ask_analyst("Question A")
    client_b.ask_analyst("Question B")

    assert "adtruth_analyst_session=user_1.sig" in seen_cookies[0][1]
    assert "user_2.sig" not in seen_cookies[0][1]
    assert "adtruth_analyst_session=user_2.sig" in seen_cookies[1][1]
    assert "user_1.sig" not in seen_cookies[1][1]

    # Clearing user A's session must not affect user B's cookie jar
    client_a.clear_analyst_session()
    client_b.ask_analyst("Question B2")
    assert "adtruth_analyst_session=user_2.sig" in seen_cookies[2][1]

    client_a.close()
    client_b.close()
