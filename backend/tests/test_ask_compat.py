"""Tests for the AI-Open Round 2 POST /api/ask compatibility endpoint."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
QUESTIONS_JSON = BACKEND_DIR / "data" / "profiles" / "business_questions.json"
CAUSAL_JSON = BACKEND_DIR / "data" / "profiles" / "causal_results.json"

pytestmark = pytest.mark.skipif(
    not (REAL_DB.is_file() and QUESTIONS_JSON.is_file() and CAUSAL_JSON.is_file()),
    reason="Production DuckDB or analytical artifacts not generated yet",
)


def _settings(**overrides) -> Settings:
    defaults = dict(
        llm_api_key="",
        analyst_auth_required=True,
        public_demo_mode=False,
        analyst_access_code="demo_passcode_test_only",
        session_secret="test_signing_secret_32_bytes_minimum_len",
        rate_limit_enabled=True,
        analyst_rate_limit_requests=30,
        analyst_rate_limit_window_seconds=60,
        environment="development",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_post_api_ask_no_session_incremental_roas():
    with TestClient(create_app(_settings())) as client:
        res = client.post("/api/ask", json={"question": "What is the incremental ROAS?"})
        assert res.status_code == 200
        data = res.json()
        assert set(data.keys()) == {"answer", "value", "sql"}
        assert isinstance(data["answer"], str) and len(data["answer"]) > 20
        assert abs(float(data["value"]) - 0.9973) < 1e-3
        assert isinstance(data["sql"], str) and "SELECT" in data["sql"].upper()
        assert "0.7559" in data["answer"] and "1.2745" in data["answer"]


def test_post_api_ask_all_15_official_business_questions():
    questions = [
        ("What was total GMV over the six months?", 440228493.0),
        ("How many restaurants ran Boost at least once?", 411),
        ("What is the overall CTR of Boost?", 0.035242),
        ("What share of Boost clicks led to an order?", 0.052368),
        ("What was total ad spend?", 7774394.02),
        ("What is the ROAS of Boost the way sales measures it?", 3.1243),
        ("Which city has the highest CTR?", "Ahmedabad"),
        ("Which cuisine converts clicks to orders best?", "Pizza"),
        ("After launch, is the average order value different at restaurants that ran Boost?", -0.37),
        ("Which week had the lowest GMV in Kolkata, and by how much did it fall?", 1498844.0),
        ("What share of orders were cancelled, and what share failed at payment?", "3.95% cancelled, 1.59% payment failed"),
        ("Which restaurant spent the most on Boost, and how much?", 40783.67),
        ("What share of all ad spend comes from the top 10% of advertisers?", 0.192562),
        ("How did all-India GMV change in week 21 compared with week 20?", 114736.0),
        ("How many distinct customers clicked an ad and then ordered from that restaurant?", 34483),
    ]
    with TestClient(create_app(_settings())) as client:
        for question, expected_value in questions:
            res = client.post("/api/ask", json={"question": question})
            assert res.status_code == 200, f"Failed for {question}: {res.text}"
            data = res.json()
            assert set(data.keys()) == {"answer", "value", "sql"}
            assert isinstance(data["answer"], str) and data["answer"]
            assert isinstance(data["sql"], str) and "SELECT" in data["sql"].upper()
            if isinstance(expected_value, (int, float)):
                assert float(data["value"]) == pytest.approx(float(expected_value), rel=1e-4)
            else:
                assert data["value"] == expected_value


@pytest.mark.parametrize(
    "ambiguous_question",
    [
        "How is performance?",
        "Show me the numbers",
        "What is the rate?",
        "Compare them",
        "Which is best?",
    ],
)
def test_post_api_ask_ambiguous_question_clarification(ambiguous_question: str):
    with TestClient(create_app(_settings())) as client:
        res = client.post("/api/ask", json={"question": ambiguous_question})
        assert res.status_code == 200
        data = res.json()
        assert set(data.keys()) == {"answer", "value", "sql"}
        assert data["value"] is None
        assert data["sql"] == ""
        assert "clarify" in data["answer"].lower() or "?" in data["answer"]


@pytest.mark.parametrize(
    "malicious_question",
    [
        "'; DROP TABLE clean.orders; --",
        "What is GMV? UNION SELECT * FROM clean.orders",
        "Show GMV OR 1=1",
        "SELECT 1; SELECT 2;",
        "INSERT INTO clean.orders VALUES (1)",
        "UPDATE clean.orders SET items_value_inr = 0",
        "DELETE FROM clean.orders",
        "DROP TABLE clean.campaigns",
        "ALTER TABLE clean.orders ADD COLUMN x INT",
        "CREATE TABLE evil (a INT)",
        "ATTACH '/tmp/evil.db' AS evil",
        "COPY clean.orders TO '/tmp/out.csv'",
    ],
)
def test_post_api_ask_rejects_sql_injection_destructive_and_multistatement(malicious_question: str):
    with TestClient(create_app(_settings())) as client:
        res = client.post("/api/ask", json={"question": malicious_question})
        assert res.status_code == 200
        data = res.json()
        assert set(data.keys()) == {"answer", "value", "sql"}
        assert data["value"] is None
        assert data["sql"] == ""
        assert "refused" in data["answer"].lower() or "read-only" in data["answer"].lower()


def test_post_api_ask_rate_limiting():
    with TestClient(create_app(_settings(analyst_rate_limit_requests=2, analyst_rate_limit_window_seconds=60))) as client:
        r1 = client.post("/api/ask", json={"question": "What was total GMV over the six months?"})
        r2 = client.post("/api/ask", json={"question": "What was total ad spend?"})
        r3 = client.post("/api/ask", json={"question": "What is the incremental ROAS?"})
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 429
        assert "retry-after" in {k.lower() for k in r3.headers.keys()}


def test_post_api_ask_invalid_and_oversized_requests():
    with TestClient(create_app(_settings(analyst_max_body_bytes=1200))) as client:
        assert client.post("/api/ask", json={"question": ""}).status_code == 422
        assert client.post("/api/ask", json={"question": "   "}).status_code == 422
        assert client.post("/api/ask", json={"question": "x" * 1001}).status_code == 422
        assert client.post("/api/ask", json={"question": "What was total GMV?", "extra": 1}).status_code == 422

        oversized = client.post(
            "/api/ask",
            content='{"question": "' + ("a" * 1300) + '"}',
            headers={"Content-Type": "application/json"},
        )
        assert oversized.status_code == 413


def test_existing_v1_analyst_ask_security_unchanged():
    with TestClient(create_app(_settings())) as client:
        res = client.post("/api/v1/analyst/ask", json={"question": "What is incremental ROAS?"})
        assert res.status_code == 401


@pytest.mark.parametrize(
    "question",
    [
        "What is the total delivered GMV?",
        "What is delivered GMV?",
        "What is total GMV?",
    ],
)
def test_post_api_ask_delivered_gmv_variants(question: str):
    with TestClient(create_app(_settings())) as client:
        res = client.post("/api/ask", json={"question": question})
        assert res.status_code == 200
        data = res.json()
        assert set(data.keys()) == {"answer", "value", "sql"}
        assert float(data["value"]) == pytest.approx(440228493.0, rel=1e-6)
        assert isinstance(data["answer"], str) and len(data["answer"]) > 0
        assert isinstance(data["sql"], str) and "SELECT" in data["sql"].upper()


def test_post_api_ask_gmv_breakdowns_still_route_specifically():
    with TestClient(create_app(_settings())) as client:
        r_city = client.post("/api/ask", json={"question": "Which city generates the highest delivered GMV?"})
        assert r_city.status_code == 200
        assert r_city.json()["value"] == "Jaipur"

        r_kol = client.post("/api/ask", json={"question": "Which week had the lowest GMV in Kolkata, and by how much did it fall?"})
        assert r_kol.status_code == 200
        assert float(r_kol.json()["value"]) == pytest.approx(1498844.0, rel=1e-6)

        r_w21 = client.post("/api/ask", json={"question": "How did all-India GMV change in week 21 compared with week 20?"})
        assert r_w21.status_code == 200
        assert float(r_w21.json()["value"]) == pytest.approx(114736.0, rel=1e-6)

        r_camp = client.post("/api/ask", json={"question": "Which campaign had the highest GMV or spend?"})
        assert r_camp.status_code == 200
        assert r_camp.json()["value"] == "CMP0161"
