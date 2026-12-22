"""Comprehensive M6 tests for guarded text-to-SQL, semantic grounding, charts, and clarifications."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.duckdb_manager import DuckDBManager
from app.main import create_app
from app.services.ai_agent import AdTruthAnalystAgent
from app.services.ai_tools import AnalystToolkit, ToolExecutionError
from app.services.analytics_service import AnalyticsService
from app.services.sql_guard import SQLValidationError, execute_guarded_sql, validate_and_rewrite_sql

BACKEND_DIR = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND_DIR / "data" / "processed" / "adtruth.duckdb"
CAUSAL_JSON = BACKEND_DIR / "data" / "profiles" / "causal_results.json"

pytestmark = pytest.mark.skipif(
    not (REAL_DB.is_file() and CAUSAL_JSON.is_file()),
    reason="Production DuckDB or causal results not generated yet",
)


def _db() -> DuckDBManager:
    s = Settings()
    return DuckDBManager(s.resolved_duckdb_path, s.resolved_raw_data_dir)


def _toolkit() -> AnalystToolkit:
    s = Settings()
    return AnalystToolkit(AnalyticsService(s, _db()))


def test_valid_select_with_cte_and_joins():
    db = _db()
    # 1. Valid SELECT
    res1 = execute_guarded_sql(
        db,
        "SELECT city, ROUND(SUM(items_value_inr), 2) AS gmv FROM clean.orders WHERE is_delivered GROUP BY city ORDER BY gmv DESC",
    )
    assert res1["row_count"] == 9
    assert "LIMIT 200" in res1["executed_sql"]

    # 2. Valid WITH/CTE + 3. Valid join across approved tables
    res2 = execute_guarded_sql(
        db,
        """
        WITH city_pizza AS (
            SELECT o.city, COUNT(*) AS delivered_orders
            FROM clean.orders o
            JOIN clean.restaurants r ON o.restaurant_id = r.restaurant_id
            WHERE o.is_delivered AND r.cuisine = 'Pizza'
            GROUP BY o.city
        )
        SELECT city, delivered_orders FROM city_pizza ORDER BY delivered_orders DESC LIMIT 5
        """,
    )
    assert res2["row_count"] == 5
    assert "LIMIT 5" in res2["executed_sql"]


@pytest.mark.parametrize(
    "bad_sql",
    [
        # 4. Forbidden table access
        "SELECT * FROM raw.orders LIMIT 5",
        "SELECT * FROM clean.orders_rejected_duplicates LIMIT 5",
        "SELECT * FROM orders LIMIT 5",
        # 5. System catalog access
        "SELECT * FROM information_schema.tables LIMIT 5",
        "SELECT * FROM pg_catalog.pg_tables LIMIT 5",
        "SELECT * FROM duckdb_tables()",
        # 6. INSERT/UPDATE/DELETE/DROP attempts
        "INSERT INTO clean.orders (order_id) VALUES ('x')",
        "UPDATE clean.orders SET items_value_inr = 0",
        "DELETE FROM clean.orders",
        "DROP TABLE clean.orders",
        "ALTER TABLE clean.orders ADD COLUMN x INT",
        "CREATE TABLE clean.evil AS SELECT 1",
        "ATTACH '/tmp/evil.db' AS evil",
        "COPY clean.orders TO '/tmp/out.csv'",
        "TRUNCATE TABLE clean.orders",
        "PRAGMA version",
        "GRANT ALL ON clean.orders TO public",
        "REVOKE ALL ON clean.orders FROM public",
        # 7. Stacked statements
        "SELECT COUNT(*) FROM clean.orders; DROP TABLE clean.orders;",
        # 8. SQL comments and obfuscated statements
        "SELECT COUNT(*) FROM clean.orders -- comment",
        "SELECT /* obfuscated */ COUNT(*) FROM clean.orders",
        # 9. External file/table functions
        "SELECT * FROM read_csv_auto('/etc/passwd')",
        "SELECT * FROM read_parquet('https://example.com/a.parquet')",
        "SELECT * FROM glob('*')",
        # 10. Unsafe functions
        "SELECT getenv('ADTRUTH_LLM_API_KEY')",
        "SELECT current_database()",
        "SELECT version()",
        "SELECT * FROM query_table('raw.orders')",
    ],
)
def test_sql_guard_rejects_all_unsafe_constructs(bad_sql: str):
    with pytest.raises(SQLValidationError):
        validate_and_rewrite_sql(bad_sql)


def test_limit_enforcement_and_max_200_rows():
    db = _db()
    # 11. LIMIT clamping when > 200 or absent
    rewritten_over = validate_and_rewrite_sql("SELECT order_id FROM clean.orders LIMIT 5000")
    assert "LIMIT 200" in rewritten_over
    rewritten_under = validate_and_rewrite_sql("SELECT order_id FROM clean.orders LIMIT 12")
    assert "LIMIT 12" in rewritten_under

    # 12. Maximum 200 returned rows from 811k+ row table
    res = execute_guarded_sql(db, "SELECT order_id FROM clean.orders LIMIT 999")
    assert res["row_count"] == 200


def test_sql_execution_error_is_safe():
    tk = _toolkit()
    # 13. SQL execution errors return safe message without DB path or traceback
    with pytest.raises(ToolExecutionError) as exc_info:
        tk.execute("execute_read_only_sql", {"sql": "SELECT nonexistent_col FROM clean.orders"})
    msg = str(exc_info.value)
    assert "adtruth.duckdb" not in msg.lower()
    assert "traceback" not in msg.lower()


def test_llm_tool_loop_returns_executed_sql_and_chart_from_real_rows():
    ad_hoc_sql = (
        "SELECT r.cuisine, ROUND(SUM(o.items_value_inr), 2) AS gmv_inr "
        "FROM clean.orders o JOIN clean.restaurants r ON o.restaurant_id = r.restaurant_id "
        "WHERE o.is_delivered AND o.city = 'Pune' "
        "GROUP BY r.cuisine ORDER BY gmv_inr DESC LIMIT 5"
    )

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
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
                                        "id": "call_sql_1",
                                        "type": "function",
                                        "function": {
                                            "name": "execute_read_only_sql",
                                            "arguments": json.dumps(
                                                {
                                                    "sql": ad_hoc_sql,
                                                    "chart_title": "Pune Top 5 Cuisines by Delivered GMV (INR)",
                                                    "chart_x": "cuisine",
                                                    "chart_y": "gmv_inr",
                                                }
                                            ),
                                        },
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
                            "content": "In Pune, the top 5 cuisines by delivered GMV were computed via execute_read_only_sql.",
                        }
                    }
                ]
            },
        )

    settings = Settings(
        llm_api_key="test-key-only",
        llm_model="openai/gpt-oss-120b",
        analyst_auth_required=False,
    )
    tk = _toolkit()
    agent = AdTruthAnalystAgent(settings=settings, toolkit=tk, http_transport=httpx.MockTransport(handler))
    res = agent.ask("Compare top 5 cuisines by delivered GMV in Pune")

    # 14. Actual executed SQL returned in response
    assert res["mode"] == "llm_tool_calling"
    assert isinstance(res["sql"], str) and "clean.orders" in res["sql"] and "LIMIT 5" in res["sql"]
    # 15. Chart generated from real query rows
    assert res["chart"] is not None
    assert res["chart"]["xKey"] == "cuisine"
    assert res["chart"]["yKey"] == "gmv_inr"
    assert len(res["chart"]["data"]) == 5


def test_ambiguous_question_clarification_without_sql():
    settings = Settings(llm_api_key="", analyst_auth_required=True, public_demo_mode=False)
    with TestClient(create_app(settings)) as client:
        client.post("/api/v1/analyst/session", json={"access_code": ""})
        # With auth disabled in dev or via session
    agent = AdTruthAnalystAgent(settings=Settings(llm_api_key=""), toolkit=_toolkit())
    # 16. Ambiguous question triggers clarification and executes no SQL
    res = agent.ask("How is performance?")
    assert res["sql"] is None
    assert res["chart"] is None
    assert res["tools_used"] == []
    assert "clarify" in res["answer"].lower() or "?" in res["answer"]
