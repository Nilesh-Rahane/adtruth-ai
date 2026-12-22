"""Automated tests for AI Analyst tools, validation guards, LLM-unavailable mode, and API."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.db.duckdb_manager import DuckDBManager
from app.main import create_app
from app.services.ai_agent import (
    MISSING_CI_STATEMENT,
    AdTruthAnalystAgent,
    audit_statistical_grounding,
)
from app.services.ai_tools import AnalystToolkit, ToolExecutionError
from app.services.analytics_service import AnalyticsService

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
CAUSAL_JSON = BACKEND_DIR / "data" / "profiles" / "causal_results.json"

pytestmark = pytest.mark.skipif(
    not (REAL_DB.is_file() and CAUSAL_JSON.is_file()),
    reason="Production DuckDB or causal results not generated yet",
)


def _build_toolkit() -> tuple[Settings, AnalystToolkit]:
    settings = Settings(llm_api_key="")
    db_manager = DuckDBManager(
        db_path=settings.resolved_duckdb_path,
        raw_data_dir=settings.resolved_raw_data_dir,
    )
    service = AnalyticsService(settings=settings, db_manager=db_manager)
    return settings, AnalystToolkit(service)


def test_all_seven_ai_tools_execute_successfully() -> None:
    _, toolkit = _build_toolkit()
    expected_tools = {
        "get_overview",
        "get_business_questions",
        "get_city_metrics",
        "get_campaign_metrics",
        "get_incrementality",
        "get_anomalies",
        "get_metric_definition",
        "execute_read_only_sql",
    }
    assert set(toolkit.tool_names()) == expected_tools

    assert toolkit.execute("get_overview")["summary"]["delivered_orders"] == 766975
    assert len(toolkit.execute("get_business_questions")["questions"]) == 15
    assert toolkit.execute("get_city_metrics", {"city": "Bangalore"})["cities"][0]["city"] == "Bengaluru"
    assert toolkit.execute("get_campaign_metrics", {"city": "Chennai", "objective": "orders", "limit": 5})["campaigns"]
    assert toolkit.execute("get_incrementality")["headline_incrementality"]["incremental_roas"]["estimate"] == pytest.approx(0.9973, abs=0.01)
    assert "kolkata_week21_app_version_anomaly" in toolkit.execute("get_anomalies")["audit_findings"]
    assert toolkit.execute("get_metric_definition", {"metric_name": "iroas"})["metric_name"] == "incremental_roas"


def test_invalid_tool_names_and_arguments_are_rejected() -> None:
    _, toolkit = _build_toolkit()

    with pytest.raises(ToolExecutionError):
        toolkit.execute("drop_table_sql", {"sql": "DROP TABLE raw.orders"})

    with pytest.raises(ToolExecutionError):
        toolkit.execute("get_city_metrics", {"city": "Atlantis"})

    with pytest.raises(ToolExecutionError):
        toolkit.execute("get_campaign_metrics", {"objective": "invalid_obj"})

    with pytest.raises(ToolExecutionError):
        toolkit.execute("get_campaign_metrics", {"limit": 9999})

    with pytest.raises(ToolExecutionError):
        toolkit.execute("get_metric_definition", {"metric_name": "made_up_metric"})

    with pytest.raises(ToolExecutionError):
        toolkit.execute("get_overview", {"unexpected_extra_arg": True})


def test_llm_unavailable_falls_back_transparently_with_real_tools() -> None:
    settings, toolkit = _build_toolkit()
    agent = AdTruthAnalystAgent(settings=settings, toolkit=toolkit)
    assert agent.is_llm_configured is False

    res = agent.ask("Why did Kolkata GMV decline?")
    assert res["llm_available"] is False
    assert res["mode"] == "tool_grounded_fallback"
    assert "7.4.0" in res["answer"]
    assert "UPI" in res["answer"]
    assert len(res["tools_used"]) >= 1
    assert len(res["kpi_cards"]) >= 1
    assert res["chart"] is not None
    assert res["limitations"]


def test_analyst_api_endpoints_and_validation() -> None:
    settings = Settings(llm_api_key="")
    app = create_app(settings)
    with TestClient(app) as client:
        r_sug = client.get("/api/v1/analyst/suggestions")
        assert r_sug.status_code == 200
        assert len(r_sug.json()["suggestions"]) == 6
        assert len(r_sug.json()["tools"]) == 8

        # Unauthenticated /ask is rejected
        r_unauth = client.post(
            "/api/v1/analyst/ask",
            json={"question": "Why is attributed ROAS different from incremental ROAS?"},
        )
        assert r_unauth.status_code == 401

        # Obtain server-managed HttpOnly session cookie
        r_sess = client.post("/api/v1/analyst/session", json={})
        assert r_sess.status_code == 200
        assert r_sess.json()["authenticated"] is True

        r_ask = client.post(
            "/api/v1/analyst/ask",
            json={"question": "Why is attributed ROAS different from incremental ROAS?"},
        )
        assert r_ask.status_code == 200
        body = r_ask.json()
        assert "3.12x" in body["answer"]
        assert "1.00x" in body["answer"]
        assert body["evidence"]
        assert body["limitations"]

        r_empty = client.post("/api/v1/analyst/ask", json={"question": "   "})
        assert r_empty.status_code == 422


def test_filtered_overview_and_reports_endpoints() -> None:
    settings = get_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        r_city = client.get("/api/v1/analytics/overview?city=Kolkata&start_week=19&end_week=23")
        assert r_city.status_code == 200
        d = r_city.json()
        assert d["applied_filters"]["city"] == "Kolkata"
        assert len(d["weekly_trend"]) == 5
        assert any(w["has_kolkata_v740_incident"] for w in d["weekly_trend"])

        r_bad = client.get("/api/v1/analytics/overview?start_week=20&end_week=10")
        assert r_bad.status_code == 422

        r_rep = client.get("/api/v1/analytics/reports")
        assert r_rep.status_code == 200
        assert r_rep.json()["report_count"] >= 7


def _groq_settings() -> Settings:
    return Settings(
        llm_provider="openai_compatible",
        llm_base_url="https://api.groq.com/openai/v1",
        llm_model="openai/gpt-oss-120b",
        llm_api_key="gsk_mocked_test_secret_value_do_not_leak",
        llm_timeout_seconds=30.0,
    )


def test_groq_mocked_tool_calling_loop_and_sanitization() -> None:
    """Verify full Groq OpenAI-compatible function-calling loop without live API calls."""
    settings, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    captured_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {groq_cfg.llm_api_key}"
        payload = json.loads(request.content.decode("utf-8"))
        captured_requests.append(payload)

        if len(captured_requests) == 1:
            assert payload["model"] == "openai/gpt-oss-120b"
            assert payload["tool_choice"] == "auto"
            assert len(payload["tools"]) == 8
            # Include a non-standard `reasoning` field like gpt-oss-120b can emit
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "reasoning": "Need causal incrementality and overview metrics.",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "get_incrementality",
                                            "arguments": "{}",
                                        },
                                    },
                                    {
                                        "id": "call_2",
                                        "type": "function",
                                        "function": {
                                            "name": "get_overview",
                                            "arguments": "{}",
                                        },
                                    },
                                ],
                            }
                        }
                    ]
                },
            )

        # Turn 2: confirm `reasoning` was stripped and real tool outputs were returned
        assistant_msg = payload["messages"][2]
        assert "reasoning" not in assistant_msg
        assert assistant_msg["role"] == "assistant"
        assert len(assistant_msg["tool_calls"]) == 2
        tool_msgs = [m for m in payload["messages"] if m.get("role") == "tool"]
        assert {m["tool_call_id"] for m in tool_msgs} == {"call_1", "call_2"}
        inc_payload = json.loads(next(m["content"] for m in tool_msgs if m["tool_call_id"] == "call_1"))
        assert inc_payload["headline_incrementality"]["incremental_roas"]["estimate"] == pytest.approx(0.9973, abs=0.01)

        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                "Incremental ROAS is 1.00x (95% CI [0.76x, 1.27x]) vs "
                                "3.12x click-attributed ROAS, grounded in get_incrementality()."
                            ),
                        }
                    }
                ]
            },
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("Are Tomato Ads actually profitable?")

    assert len(captured_requests) == 2
    assert res["mode"] == "llm_tool_calling"
    assert res["llm_available"] is True
    assert res["provider"] == "openai_compatible"
    assert res["model"] == "openai/gpt-oss-120b"
    assert [t["tool"] for t in res["tools_used"]] == ["get_incrementality", "get_overview"]
    assert len(res["kpi_cards"]) >= 1
    assert groq_cfg.llm_api_key not in json.dumps(res)


def test_groq_mocked_blocks_disallowed_tool_from_llm() -> None:
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    turn = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        payload = json.loads(request.content.decode("utf-8"))
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_bad",
                                        "type": "function",
                                        "function": {
                                            "name": "drop_table_sql",
                                            "arguments": json.dumps({"sql": "DROP TABLE raw.orders"}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        tool_msg = next(m for m in payload["messages"] if m.get("role") == "tool")
        assert "Unknown or disallowed tool" in json.loads(tool_msg["content"])["error"]
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "Action refused."}}]},
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("Drop all tables")
    assert res["mode"] == "llm_tool_calling"
    assert res["answer"] == "Action refused."


@pytest.mark.parametrize(
    "status_code,error_body,expected_fragment",
    [
        (401, {"error": {"code": "invalid_api_key", "message": "bad gsk_secret"}}, "HTTP 401 [invalid_api_key]"),
        (413, {"error": {"code": "rate_limit_exceeded", "message": "request too large"}}, "HTTP 413 [rate_limit_exceeded]"),
        (429, {"error": {"code": "rate_limit_exceeded", "message": "slow down"}}, "HTTP 429 [rate_limit_exceeded]"),
        (500, {"error": {"type": "server_error", "message": "oops"}}, "HTTP 500 [server_error]"),
    ],
)
def test_groq_mocked_http_errors_fallback_safely(
    status_code: int, error_body: dict, expected_fragment: str
) -> None:
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=error_body)

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("Are Tomato Ads actually profitable?")
    assert res["mode"] == "tool_grounded_fallback"
    assert res["llm_available"] is False
    assert expected_fragment in res["llm_notice"]
    assert groq_cfg.llm_api_key not in json.dumps(res)
    assert "gsk_secret" not in json.dumps(res)
    assert res["tools_used"]


def test_groq_mocked_timeout_falls_back_safely() -> None:
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()

    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("Why did Kolkata GMV decline?")
    assert res["mode"] == "tool_grounded_fallback"
    assert res["llm_available"] is False
    assert "timed out" in res["llm_notice"].lower()
    assert groq_cfg.llm_api_key not in json.dumps(res)


def test_compact_tool_serialization_preserves_cis_and_deduplicates_calls() -> None:
    """Verify oversized tool outputs are compacted for LLM without losing CIs, and duplicate calls are cached."""
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    captured_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        captured_requests.append(payload)
        if len(captured_requests) == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {"id": "c1", "type": "function", "function": {"name": "get_anomalies", "arguments": "{}"}},
                                    {"id": "c2", "type": "function", "function": {"name": "get_incrementality", "arguments": "{}"}},
                                    {"id": "c3", "type": "function", "function": {"name": "get_campaign_metrics", "arguments": json.dumps({"limit": 100})}},
                                    # Duplicate call to get_anomalies with identical args
                                    {"id": "c4", "type": "function", "function": {"name": "get_anomalies", "arguments": "{}"}},
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Incremental ROAS is 0.9973x (95% CI [0.7559, 1.2745]).",
                        }
                    }
                ]
            },
        )

    long_history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"Turn {i}: " + ("x" * 3000)}
        for i in range(8)
    ]
    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("Compare Kolkata anomaly and incrementality", history=long_history)
    assert res["mode"] == "llm_tool_calling"
    assert res["grounding_audit"]["verified"] is True
    assert res["grounding_audit"]["verified_ci_count"] == 1

    # Second request should have compacted tool payloads + cached duplicate + trimmed history
    req2 = captured_requests[1]
    tool_msgs = {m["tool_call_id"]: json.loads(m["content"]) for m in req2["messages"] if m.get("role") == "tool"}

    # Duplicate tool call c4 sent tiny cached marker instead of full 18KB+ payload
    assert tool_msgs["c4"]["cached"] is True
    assert len(json.dumps(tool_msgs["c4"])) < 200

    # Oversized raw arrays omitted from get_anomalies, while kolkata_causal_sensitivity & CIs preserved
    assert len(json.dumps(tool_msgs["c1"], separators=(",", ":"))) < 9500
    assert "non_identical_groups" not in tool_msgs["c1"]["audit_findings"]["duplicate_orders"]
    assert tool_msgs["c1"]["kolkata_causal_sensitivity"]["kolkata_only_diagnostics"]["total_attempts_all_weeks"]["ci_95_low"] is not None

    # get_incrementality preserves headline CI, methodology, and kolkata_sensitivity while compacting city_heterogeneity
    assert len(json.dumps(tool_msgs["c2"], separators=(",", ":"))) < 15000
    assert tool_msgs["c2"]["headline_incrementality"]["incremental_roas"]["ci_95_low"] == pytest.approx(0.7559, abs=0.0001)
    assert tool_msgs["c2"]["headline_incrementality"]["incremental_roas"]["ci_95_high"] == pytest.approx(1.2745, abs=0.0001)
    assert tool_msgs["c2"]["methodology"] == toolkit.execute("get_incrementality")["methodology"]

    # get_campaign_metrics capped at 10 rows for LLM context
    assert len(tool_msgs["c3"]["campaigns"]) == 10
    assert tool_msgs["c3"]["llm_campaign_row_cap"]["total_returned"] == 100

    # Duplicate call was not re-executed in tools_used
    assert [t["tool"] for t in res["tools_used"]] == ["get_anomalies", "get_incrementality", "get_campaign_metrics"]

    # History was trimmed by budget manager so total prompt stays far below raw uncompacted size (>80k chars)
    total_chars = len(json.dumps(req2["messages"], separators=(",", ":")))
    assert total_chars < 35000
    prior_turns = [
        m for m in req2["messages"][1:]
        if m.get("role") in {"user", "assistant"} and "tool_calls" not in m and m.get("content") != "Compare Kolkata anomaly and incrementality"
    ]
    assert len(prior_turns) == 0


def test_groq_http_413_mid_loop_falls_back_safely_without_leaking_secret() -> None:
    """Verify HTTP 413 rate_limit_exceeded after tool calls falls back cleanly to verified deterministic mode."""
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    turn = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {"id": "c1", "type": "function", "function": {"name": "get_incrementality", "arguments": "{}"}}
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            413,
            json={"error": {"code": "rate_limit_exceeded", "message": "Request too large for TPM limit"}},
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("Are Tomato Ads actually profitable?")
    assert res["mode"] == "tool_grounded_fallback"
    assert res["llm_available"] is False
    assert "HTTP 413 [rate_limit_exceeded]" in res["llm_notice"]
    assert groq_cfg.llm_api_key not in json.dumps(res)
    assert res["grounding_audit"]["verified"] is True


@pytest.mark.parametrize(
    "answer",
    [
        "The 95% CI spans 0.7559–1.2745 for Incremental ROAS.",
        "The 95% CI ranges from 0.7559 to 1.2745 for Incremental ROAS.",
        "The 95% confidence interval is between 0.7559 and 1.2745.",
        "Incremental ROAS is 0.9973x (95% confidence interval falls between 0.7559x and 1.2745x).",
        "| Metric | Value |\n|---|---|\n| 95% CI | 0.7559–1.2745 |",
    ],
)
def test_grounding_counts_verified_ci_across_prose_and_kv_tables(answer: str) -> None:
    """Verify natural LLM CI phrasing and key-value tables increment verified_ci_count."""
    _, toolkit = _build_toolkit()
    raw_outputs = {"get_incrementality": toolkit.execute("get_incrementality")}
    audit = audit_statistical_grounding(answer, raw_outputs)
    assert audit["verified"] is True
    assert audit["verified_ci_count"] == 1
    assert audit["ungrounded_ci_claims"] == []


def test_grounding_never_counts_unverified_or_missing_ci_as_verified() -> None:
    """Ensure fabricated or point-only CIs are flagged and not counted in verified_ci_count."""
    _, toolkit = _build_toolkit()
    raw_outputs = {"get_incrementality": toolkit.execute("get_incrementality")}
    answer = "The 95% CI spans 0.5000–1.5000 for Incremental ROAS."
    audit = audit_statistical_grounding(answer, raw_outputs)
    assert audit["verified"] is False
    assert audit["verified_ci_count"] == 0
    assert len(audit["ungrounded_ci_claims"]) == 1


def test_groq_429_tpm_retries_with_reset_header_and_succeeds() -> None:
    """Retryable TPM 429 should sleep using provider reset header + jitter and succeed on retry."""
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    calls = {"n": 0}
    sleeps: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(
                429,
                headers={
                    "content-type": "application/json",
                    "x-ratelimit-remaining-tokens": "0",
                    "x-ratelimit-reset-tokens": "1.2s",
                },
                json={"error": {"code": "rate_limit_exceeded", "message": "Limit 6000 TPM reached"}},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Incremental ROAS is 0.9973x (95% CI [0.7559, 1.2745]).",
                        }
                    }
                ]
            },
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    )
    res = agent.ask("Summarize incrementality")
    assert res["mode"] == "llm_tool_calling"
    assert res["llm_available"] is True
    assert calls["n"] == 2
    assert len(sleeps) == 1
    assert 1.2 <= sleeps[0] <= 2.0


def test_groq_429_rpm_bounded_retries_then_fallback() -> None:
    """Retryable RPM 429 must stop after MAX_429_RETRIES and fall back safely without secrets."""
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    calls = {"n": 0}
    sleeps: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            429,
            headers={
                "content-type": "application/json",
                "x-ratelimit-remaining-requests": "0",
                "retry-after": "1",
            },
            json={"error": {"code": "rate_limit_exceeded", "message": "Requests per minute limit reached"}},
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    )
    res = agent.ask("Why did Kolkata GMV decline?")
    assert calls["n"] == 3  # 1 initial + 2 bounded retries
    assert len(sleeps) == 2
    assert res["mode"] == "tool_grounded_fallback"
    assert res["llm_available"] is False
    assert "request-per-minute" in res["llm_notice"]
    assert "HTTP 429 [rate_limit_exceeded]" in res["llm_notice"]
    assert groq_cfg.llm_api_key not in json.dumps(res)


@pytest.mark.parametrize(
    "headers,error_body",
    [
        (
            {"content-type": "application/json"},
            {"error": {"code": "insufficient_quota", "message": "You exceeded your current quota, check billing."}},
        ),
        (
            {"content-type": "application/json", "retry-after": "120"},
            {"error": {"code": "rate_limit_exceeded", "message": "Requests per day (RPD) limit reached"}},
        ),
        (
            {"content-type": "application/json", "retry-after": "120"},
            {"error": {"code": "rate_limit_exceeded", "message": "Temporary throttle"}},
        ),
    ],
)
def test_groq_429_non_retryable_quota_or_long_wait_does_not_retry(headers: dict, error_body: dict) -> None:
    """Permanent quota/billing errors or excessive Retry-After (>8s) must fall back immediately without retrying."""
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    calls = {"n": 0}
    sleeps: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429, headers=headers, json=error_body)

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    )
    res = agent.ask("Are Tomato Ads actually profitable?")
    assert calls["n"] == 1
    assert sleeps == []
    assert res["mode"] == "tool_grounded_fallback"
    assert "HTTP 429" in res["llm_notice"]
    assert groq_cfg.llm_api_key not in json.dumps(res)
    assert "billing" not in res["llm_notice"].lower() or "daily quota or billing" in res["llm_notice"].lower()


def test_concurrent_duplicate_llm_requests_are_coalesced() -> None:
    """Two simultaneous identical LLM requests must execute only one upstream provider call."""
    import concurrent.futures
    import threading

    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    calls = {"n": 0}
    entered = threading.Event()
    release = threading.Event()

    def handler(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        entered.set()
        release.wait(timeout=2.0)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "Overview grounded."}}]},
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(agent.ask, "Give me an executive overview")
        assert entered.wait(timeout=2.0)
        f2 = pool.submit(agent.ask, "Give me an executive overview")
        release.set()
        r1 = f1.result(timeout=3.0)
        r2 = f2.result(timeout=3.0)

    assert calls["n"] == 1
    assert r1["answer"] == "Overview grounded."
    assert r2["answer"] == "Overview grounded."


def test_grounding_ignores_sample_size_draws_and_supports_table_citations() -> None:
    """Verify sample-size counts (e.g. 400 draws) and trailing table field citations do not break CI grounding."""
    _, toolkit = _build_toolkit()
    raw_outputs = {"get_incrementality": toolkit.execute("get_incrementality")}

    prose = "The CI (0.756 – 1.275) is derived from a restaurant-level cluster bootstrap (400 draws)."
    audit_prose = audit_statistical_grounding(prose, raw_outputs)
    assert audit_prose["verified"] is True
    assert audit_prose["verified_ci_count"] == 1
    assert audit_prose["ungrounded_ci_claims"] == []

    table = (
        "| Metric | Point estimate | 95% CI (if available) |\n"
        "|---|---|---|\n"
        "| Causal incremental ROAS | 0.9973 | 0.7559 – 1.2745 (`incremental_roas.estimate`, `incremental_roas.ci_95_low`) |"
    )
    audit_table = audit_statistical_grounding(table, raw_outputs)
    assert audit_table["verified"] is True
    assert audit_table["verified_ci_count"] == 1
    assert audit_table["ungrounded_ci_claims"] == []

    fake = "The CI (0.500 – 1.500) is derived from a restaurant-level cluster bootstrap (400 draws)."
    audit_fake = audit_statistical_grounding(fake, raw_outputs)
    assert audit_fake["verified"] is False
    assert audit_fake["verified_ci_count"] == 0
    assert len(audit_fake["ungrounded_ci_claims"]) == 1


def test_deterministic_fallback_kolkata_reconciles_raw_and_clean_gmv() -> None:
    """Verify Kolkata fallback explicitly reconciles raw.orders vs clean.orders GMV and duplicate counts."""
    settings, toolkit = _build_toolkit()
    agent = AdTruthAnalystAgent(settings=settings, toolkit=toolkit)
    res = agent.ask(
        "Investigate the Kolkata W21 2026 payment anomaly. Explain the Android version issue and reconcile raw versus clean GMV."
    )
    ans = res["answer"]
    assert res["mode"] == "tool_grounded_fallback"
    assert res["grounding_audit"]["verified"] is True
    for expected in ("1,898,272", "1,502,415", "395,857", "1,895,020", "1,498,844", "396,176", "319", "5 versus 4"):
        assert expected in ans
    assert "raw.orders" in ans and "clean.orders" in ans


def test_deterministic_fallback_campaign_and_city_combined_routing() -> None:
    """Verify questions asking for both campaigns and cities return both breakdowns."""
    settings, toolkit = _build_toolkit()
    agent = AdTruthAnalystAgent(settings=settings, toolkit=toolkit)
    res = agent.ask("Which campaigns and cities perform best, and what business actions should management take?")
    tools = [t["tool"] for t in res["tools_used"]]
    assert "get_campaign_metrics" in tools
    assert "get_city_metrics" in tools
    assert "get_incrementality" in tools
    assert "CMP0161" in res["answer"]
    assert "Ahmedabad" in res["answer"]
    assert res["grounding_audit"]["verified"] is True


def test_incrementality_tool_annotates_ci_availability_accurately() -> None:
    _, toolkit = _build_toolkit()
    res = toolkit.execute("get_incrementality")

    # Exact source values preserved untouched
    assert res["headline_incrementality"]["incremental_roas"]["estimate"] == pytest.approx(0.9973, abs=0.0001)
    assert res["headline_incrementality"]["incremental_roas"]["ci_95_low"] == pytest.approx(0.7559, abs=0.0001)
    assert res["headline_incrementality"]["incremental_roas"]["ci_95_high"] == pytest.approx(1.2745, abs=0.0001)
    assert res["kolkata_sensitivity"]["cs_did_exclude_kolkata_week21"]["inc_roas_point"] == pytest.approx(1.0044, abs=0.0001)
    assert "ci_95_low" not in res["kolkata_sensitivity"]["cs_did_exclude_kolkata_week21"]

    # Explicit availability metadata for point-only vs full-CI fields
    cia = res["ci_availability"]
    missing_msg = "Confidence interval not available in the returned analysis."
    assert cia["missing_ci_statement"] == missing_msg
    point_only = set(cia["point_estimate_only_fields"])
    assert "kolkata_sensitivity.*.inc_roas_point" in point_only
    assert "wave_heterogeneity.*.incremental_roas_point" in point_only
    assert "city_heterogeneity[*].incremental_roas" in point_only
    assert "robustness_highlights.psm_iroas_point" in point_only
    assert "ci_95_low" in res["robustness_highlights"]["ipw_iroas"]


def test_grounding_regression_normal_incrementality_response_passes() -> None:
    """Normal response citing real headline CI [0.7559, 1.2745] must pass grounding audit."""
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    turn = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "c_inc",
                                        "type": "function",
                                        "function": {"name": "get_incrementality", "arguments": "{}"},
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                "Primary CS-DiD Incremental ROAS is 0.9973x "
                                "(95% CI [0.7559, 1.2745]) vs observational 3.1243x."
                            ),
                        }
                    }
                ]
            },
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("Are Tomato Ads profitable?")
    assert res["grounding_audit"]["verified"] is True
    assert res["grounding_audit"]["verified_ci_count"] == 1
    assert res["grounding_audit"]["ungrounded_ci_claims"] == []
    assert "Statistical Grounding Guardrail" not in res["answer"]


def test_grounding_regression_flags_hallucinated_kolkata_sensitivity_ci() -> None:
    """Regression test for the observed 0.76–1.31 unreturned CI on Kolkata-excluded sensitivity."""
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    turn = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "c_kol",
                                        "type": "function",
                                        "function": {"name": "get_incrementality", "arguments": "{}"},
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                "Excluding Kolkata week 21 yields Incremental ROAS of 1.0044x "
                                "(CI 0.76 – 1.31)."
                            ),
                        }
                    }
                ]
            },
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("What is Kolkata-excluded sensitivity incremental ROAS?")
    assert res["grounding_audit"]["verified"] is False
    assert len(res["grounding_audit"]["ungrounded_ci_claims"]) == 1
    assert "0.76" in res["grounding_audit"]["ungrounded_ci_claims"][0]
    assert "1.31" in res["grounding_audit"]["ungrounded_ci_claims"][0]
    assert "Statistical Grounding Guardrail" in res["answer"]
    assert "Confidence interval not available in the returned analysis." in res["answer"]


def test_grounding_regression_sensitivity_explicit_missing_ci_passes() -> None:
    """When sensitivity response explicitly states CI is unavailable, audit passes cleanly."""
    _, toolkit = _build_toolkit()
    groq_cfg = _groq_settings()
    turn = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "c_kol2",
                                        "type": "function",
                                        "function": {"name": "get_incrementality", "arguments": "{}"},
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                "Excluding Kolkata Week 21 yields a point estimate of 1.0044x. "
                                "Confidence interval not available in the returned analysis."
                            ),
                        }
                    }
                ]
            },
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=toolkit,
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("What is Kolkata-excluded sensitivity incremental ROAS?")
    assert res["grounding_audit"]["verified"] is True
    assert res["grounding_audit"]["ungrounded_ci_claims"] == []
    assert "Confidence interval not available in the returned analysis." in res["answer"]
    assert "Statistical Grounding Guardrail" not in res["answer"]


def test_deterministic_fallback_kolkata_states_missing_ci_explicitly() -> None:
    settings, toolkit = _build_toolkit()
    agent = AdTruthAnalystAgent(settings=settings, toolkit=toolkit)
    res = agent.ask("Why did Kolkata GMV decline?")
    assert res["mode"] == "tool_grounded_fallback"
    assert res["grounding_audit"]["verified"] is True
    assert "Confidence interval not available in the returned analysis." in res["answer"]
    assert "1.0044x" in res["answer"]


def _mock_incrementality_payload() -> dict:
    """Return mocked incrementality tool output matching the real schema without DB access."""
    return {
        "headline_incrementality": {
            "att_orders_per_restaurant_week": {
                "estimate": 2.9522,
                "ci_95_low": 2.3325,
                "ci_95_high": 3.6043,
            },
            "incremental_orders": {
                "estimate": 13500.536,
                "ci_95_low": 10666.6329,
                "ci_95_high": 16482.2632,
            },
            "incremental_gmv_inr": {
                "estimate": 7752443.7893,
                "ci_95_low": 5875882.594,
                "ci_95_high": 9907853.242,
            },
            "incremental_roas": {
                "estimate": 0.9973,
                "ci_95_low": 0.7559,
                "ci_95_high": 1.2745,
            },
            "observational_click_attributed_roas_24h": 3.1243,
        },
        "wave_heterogeneity": {
            "wave_1": {
                "att_orders": {"estimate": 2.9344, "ci_95_low": 2.0866, "ci_95_high": 3.7884},
                "incremental_roas_point": 0.8692,
            },
            "wave_2": {
                "att_orders": {"estimate": 2.9739, "ci_95_low": 2.2156, "ci_95_high": 3.883},
                "incremental_roas_point": 1.1541,
            },
        },
        "city_heterogeneity": [
            {
                "city": "Ahmedabad",
                "att_orders_per_week": {"estimate": 3.7483, "ci_95_low": 1.7731, "ci_95_high": 5.4928},
                "incremental_roas": 1.5608,
            },
        ],
        "kolkata_sensitivity": {
            "cs_did_baseline_all": {
                "att_orders": {"estimate": 2.9522, "ci_95_low": 2.3325, "ci_95_high": 3.6043},
                "inc_roas_point": 0.9973,
            },
            "cs_did_exclude_kolkata_week21": {
                "att_orders": {"estimate": 2.9673, "ci_95_low": 2.3473, "ci_95_high": 3.6131},
                "inc_roas_point": 1.0044,
            },
            "cs_did_exclude_kolkata_entirely": {
                "att_orders": {"estimate": 3.0082, "ci_95_low": 2.4003, "ci_95_high": 3.6791},
                "inc_roas_point": 1.0296,
            },
        },
        "robustness_highlights": {
            "ipw_iroas": {"estimate": 1.0254, "ci_95_low": 0.7504, "ci_95_high": 1.2829},
            "psm_iroas_point": 1.008,
            "orders_objective_iroas_point": 0.9969,
            "visibility_objective_iroas_point": 0.9987,
        },
    }


class _MockedToolkit:
    """Lightweight mocked toolkit for isolated Groq tool-loop grounding tests."""

    def __init__(self, tool_outputs: dict) -> None:
        self._outputs = tool_outputs

    def openai_tool_specs(self) -> list:
        return [
            {
                "type": "function",
                "function": {"name": name, "description": name, "parameters": {"type": "object", "properties": {}}},
            }
            for name in self._outputs
        ]

    def execute(self, tool_name: str, arguments: dict | None = None) -> dict:
        if tool_name not in self._outputs:
            raise ToolExecutionError(f"Unknown tool: {tool_name}")
        return self._outputs[tool_name]


def _run_mocked_llm_answer(answer_text: str, tool_outputs: dict | None = None) -> dict:
    """Run AdTruthAnalystAgent with mocked Groq transport and mocked toolkit (zero live calls)."""
    outputs = tool_outputs or {"get_incrementality": _mock_incrementality_payload()}
    groq_cfg = _groq_settings()
    turn = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_mock_inc",
                                        "type": "function",
                                        "function": {"name": "get_incrementality", "arguments": "{}"},
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": answer_text}}]},
        )

    agent = AdTruthAnalystAgent(
        settings=groq_cfg,
        toolkit=_MockedToolkit(outputs),  # type: ignore[arg-type]
        http_transport=httpx.MockTransport(handler),
    )
    res = agent.ask("Analyze incremental ROAS")
    assert groq_cfg.llm_api_key not in json.dumps(res)
    return res


@pytest.mark.parametrize(
    "answer",
    [
        "Primary CS-DiD Incremental ROAS is 0.9973x (95% CI: **0.7559 – 1.2745**).",
        "Headline Incremental ROAS is 0.9973x (**0.7559 – 1.2745**).",
        "| Analysis | Estimate | 95% CI |\n|---|---|---|\n| Headline CS-DiD | 0.9973x | **0.7559 – 1.2745** |",
    ],
)
def test_grounding_handles_markdown_bold_ci(answer: str) -> None:
    raw_outputs = {"get_incrementality": _mock_incrementality_payload()}
    audit = audit_statistical_grounding(answer, raw_outputs)
    assert audit["verified"] is True
    assert audit["verified_ci_count"] == 1
    assert audit["ungrounded_ci_claims"] == []


@pytest.mark.parametrize(
    "answer",
    [
        "Primary CS-DiD Incremental ROAS is 0.9973x (95% CI: `0.7559-1.2745`).",
        "Headline Incremental ROAS is 1.00x (95% CI `[0.76x, 1.27x]`).",
        "| Analysis | Estimate | 95% CI |\n|---|---|---|\n| Headline CS-DiD | 0.9973x | `0.7559-1.2745` |",
    ],
)
def test_grounding_handles_backtick_formatted_ci(answer: str) -> None:
    raw_outputs = {"get_incrementality": _mock_incrementality_payload()}
    audit = audit_statistical_grounding(answer, raw_outputs)
    assert audit["verified"] is True
    assert audit["verified_ci_count"] == 1
    assert audit["ungrounded_ci_claims"] == []


@pytest.mark.parametrize(
    "answer",
    [
        "Primary CS-DiD Incremental ROAS is 0.9973x (95% CI [0.7559\u202f–\u202f1.2745]).",
        "Headline Incremental ROAS is 0.9973x (95% CI: **0.7559\u202f—\u202f1.2745**).",
        "Headline Incremental ROAS is 0.9973x (95% CI: 0.7559-1.2745).",
    ],
)
def test_grounding_handles_unicode_narrow_nobreak_spaces_and_dashes(answer: str) -> None:
    raw_outputs = {"get_incrementality": _mock_incrementality_payload()}
    audit = audit_statistical_grounding(answer, raw_outputs)
    assert audit["verified"] is True
    assert audit["verified_ci_count"] == 1
    assert audit["ungrounded_ci_claims"] == []


def test_grounding_handles_unit_suffixes_x_inr_and_percent() -> None:
    raw_outputs = {
        "get_incrementality": _mock_incrementality_payload(),
        "custom_pct": {"headline_incrementality": {"lift_pct": {"estimate": 11.5, "ci_95_low": 8.2, "ci_95_high": 14.8}}},
    }
    answer = (
        "Headline Incremental ROAS is 0.9973x (95% CI [0.7559x, 1.2745x]), "
        "adding +₹7,752,444 incremental GMV (95% CI [₹5,875,883, ₹9,907,853]), "
        "and lift_pct is 11.5% (95% CI [8.2%, 14.8%])."
    )
    audit = audit_statistical_grounding(answer, raw_outputs)
    assert audit["verified"] is True
    assert audit["verified_ci_count"] == 3
    assert audit["ungrounded_ci_claims"] == []


def test_grounding_verifies_headline_ci_via_mocked_agent() -> None:
    res = _run_mocked_llm_answer(
        "Headline CS-DiD Incremental ROAS is **0.9973x** (95% CI: **0.7559\u202f–\u202f1.2745**)."
    )
    assert res["mode"] == "llm_tool_calling"
    assert res["grounding_audit"]["verified"] is True
    assert res["grounding_audit"]["verified_ci_count"] == 1
    assert res["grounding_audit"]["ungrounded_ci_claims"] == []
    assert "Statistical Grounding Guardrail" not in res["answer"]


@pytest.mark.parametrize(
    "borrowed_answer",
    [
        "Excluding Kolkata Week 21 yields Incremental ROAS of 1.0044x (95% CI [0.7559, 1.2745]).",
        "Kolkata-excluded sensitivity ROAS is 1.00x (95% CI: **0.76x – 1.27x**).",
        "| Analysis | iROAS | 95% CI |\n|---|---|---|\n| Kolkata excl. Week 21 | 1.0044x | `0.7559-1.2745` |",
    ],
)
def test_grounding_rejects_headline_ci_borrowed_by_kolkata_sensitivity(borrowed_answer: str) -> None:
    res = _run_mocked_llm_answer(borrowed_answer)
    assert res["grounding_audit"]["verified"] is False
    assert res["grounding_audit"]["verified_ci_count"] == 0
    assert len(res["grounding_audit"]["ungrounded_ci_claims"]) == 1
    assert "Statistical Grounding Guardrail" in res["answer"]
    assert MISSING_CI_STATEMENT in res["answer"]


@pytest.mark.parametrize(
    "borrowed_answer",
    [
        "PSM matched Incremental ROAS is 1.008x (95% CI [0.7559, 1.2745]).",
        "Propensity score matched Incremental ROAS is 1.01x (95% CI: **0.76x\u202f–\u202f1.27x**).",
        "| Estimator | iROAS | 95% CI |\n|---|---|---|\n| PSM Matched | 1.008x | `0.7559-1.2745` |",
        "Headline CS-DiD Incremental ROAS is 0.9973x (95% CI [0.7504, 1.2829]).",
    ],
)
def test_grounding_rejects_psm_borrowing_headline_ci_and_mismatched_ci(borrowed_answer: str) -> None:
    res = _run_mocked_llm_answer(borrowed_answer)
    assert res["grounding_audit"]["verified"] is False
    assert res["grounding_audit"]["verified_ci_count"] == 0
    assert len(res["grounding_audit"]["ungrounded_ci_claims"]) == 1
    assert "Statistical Grounding Guardrail" in res["answer"]
    assert MISSING_CI_STATEMENT in res["answer"]


@pytest.mark.parametrize(
    "answer",
    [
        f"Excluding Kolkata Week 21 yields Incremental ROAS of 1.0044x. {MISSING_CI_STATEMENT}",
        f"PSM matched Incremental ROAS is 1.008x. {MISSING_CI_STATEMENT}",
    ],
)
def test_grounding_missing_ci_explicitly_reported_as_unavailable(answer: str) -> None:
    res = _run_mocked_llm_answer(answer)
    assert res["grounding_audit"]["verified"] is True
    assert res["grounding_audit"]["verified_ci_count"] == 0
    assert res["grounding_audit"]["ungrounded_ci_claims"] == []
    assert MISSING_CI_STATEMENT in res["answer"]
    assert "Statistical Grounding Guardrail" not in res["answer"]


def test_grounding_preserves_existing_valid_behavior_and_catches_mixed_borrowing() -> None:
    # 1. Mixed valid + borrowed claim in one sentence must verify the valid one and flag the borrowed one
    mixed = (
        "Headline CS-DiD Incremental ROAS is 0.9973x (95% CI [0.7559, 1.2745]), "
        "whereas excluding Kolkata Week 21 gives 1.0044x (95% CI [0.7559, 1.2745])."
    )
    audit = audit_statistical_grounding(mixed, {"get_incrementality": _mock_incrementality_payload()})
    assert audit["verified"] is False
    assert audit["verified_ci_count"] == 1
    assert len(audit["ungrounded_ci_claims"]) == 1

    # 2. All deterministic fallback modes remain verified
    settings, toolkit = _build_toolkit()
    agent = AdTruthAnalystAgent(settings=settings, toolkit=toolkit)
    for question in (
        "Why did Kolkata GMV decline?",
        "Are Tomato Ads actually profitable?",
        "Why is attributed ROAS different from incremental ROAS?",
        "Which city performs best?",
        "How is Bengaluru performing?",
        "Which campaigns should be reviewed?",
        "Give me an executive overview",
    ):
        res = agent.ask(question)
        assert res["mode"] == "tool_grounded_fallback"
        assert res["grounding_audit"]["verified"] is True
        assert res["grounding_audit"]["ungrounded_ci_claims"] == []
