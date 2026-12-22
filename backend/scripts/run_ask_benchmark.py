"""20-question accuracy benchmark for POST /api/ask (AI-Open Round 2)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.duckdb_manager import DuckDBManager
from app.main import create_app
from app.services.sql_guard import SQLValidationError, execute_guarded_sql, validate_and_rewrite_sql


BENCHMARK_CASES: List[Dict[str, Any]] = [
    # 15 official business questions
    {"id": 1, "category": "official_q1", "question": "What was total GMV over the six months?", "expected_type": "float", "expected_value": 440228493.0, "tolerance": 1.0, "expected_keywords": ["440", "gmv"], "expect_sql": True, "expect_clarification": False},
    {"id": 2, "category": "official_q2", "question": "How many restaurants ran Boost at least once?", "expected_type": "int", "expected_value": 411, "tolerance": 0.0, "expected_keywords": ["411"], "expect_sql": True, "expect_clarification": False},
    {"id": 3, "category": "official_q3", "question": "What is the overall CTR of Boost?", "expected_type": "float", "expected_value": 0.035242, "tolerance": 1e-5, "expected_keywords": ["3.52", "viewable"], "expect_sql": True, "expect_clarification": False},
    {"id": 4, "category": "official_q4", "question": "What share of Boost clicks led to an order?", "expected_type": "float", "expected_value": 0.052368, "tolerance": 1e-5, "expected_keywords": ["5.23", "24h"], "expect_sql": True, "expect_clarification": False},
    {"id": 5, "category": "official_q5", "question": "What was total ad spend?", "expected_type": "float", "expected_value": 7774394.02, "tolerance": 0.05, "expected_keywords": ["7,774,394", "77.74"], "expect_sql": True, "expect_clarification": False},
    {"id": 6, "category": "official_q6", "question": "What is the ROAS of Boost the way sales measures it?", "expected_type": "float", "expected_value": 3.1243, "tolerance": 1e-3, "expected_keywords": ["3.12"], "expect_sql": True, "expect_clarification": False},
    {"id": 7, "category": "official_q7", "question": "Which city has the highest CTR?", "expected_type": "str", "expected_value": "Ahmedabad", "tolerance": None, "expected_keywords": ["Ahmedabad"], "expect_sql": True, "expect_clarification": False},
    {"id": 8, "category": "official_q8", "question": "Which cuisine converts clicks to orders best?", "expected_type": "str", "expected_value": "Pizza", "tolerance": None, "expected_keywords": ["Pizza"], "expect_sql": True, "expect_clarification": False},
    {"id": 9, "category": "official_q9", "question": "After launch, is the average order value different at restaurants that ran Boost?", "expected_type": "float", "expected_value": -0.37, "tolerance": 0.02, "expected_keywords": ["0.37"], "expect_sql": True, "expect_clarification": False},
    {"id": 10, "category": "official_q10", "question": "Which week had the lowest GMV in Kolkata, and by how much did it fall?", "expected_type": "float", "expected_value": 1498844.0, "tolerance": 1.0, "expected_keywords": ["21", "396,176"], "expect_sql": True, "expect_clarification": False},
    {"id": 11, "category": "official_q11", "question": "What share of orders were cancelled, and what share failed at payment?", "expected_type": "str", "expected_value": "3.95% cancelled, 1.59% payment failed", "tolerance": None, "expected_keywords": ["3.9", "1.5"], "expect_sql": True, "expect_clarification": False},
    {"id": 12, "category": "official_q12", "question": "Which restaurant spent the most on Boost, and how much?", "expected_type": "float", "expected_value": 40783.67, "tolerance": 0.05, "expected_keywords": ["40,783"], "expect_sql": True, "expect_clarification": False},
    {"id": 13, "category": "official_q13", "question": "What share of all ad spend comes from the top 10% of advertisers?", "expected_type": "float", "expected_value": 0.192562, "tolerance": 1e-4, "expected_keywords": ["19.2"], "expect_sql": True, "expect_clarification": False},
    {"id": 14, "category": "official_q14", "question": "How did all-India GMV change in week 21 compared with week 20?", "expected_type": "float", "expected_value": 114736.0, "tolerance": 1.0, "expected_keywords": ["114,736"], "expect_sql": True, "expect_clarification": False},
    {"id": 15, "category": "official_q15", "question": "How many distinct customers clicked an ad and then ordered from that restaurant?", "expected_type": "int", "expected_value": 34483, "tolerance": 0.0, "expected_keywords": ["34,483"], "expect_sql": True, "expect_clarification": False},
    # 5 difficult questions
    {"id": 16, "category": "hard_causal_inference", "question": "Is restaurant advertising actually profitable? Compare observational ROAS with causal incremental ROAS and explain the confidence interval.", "expected_type": "float", "expected_value": 0.9973, "tolerance": 1e-3, "expected_keywords": ["0.9973", "0.7559", "1.2745", "3.1243"], "expect_sql": True, "expect_clarification": False},
    {"id": 17, "category": "hard_kolkata_anomaly", "question": "Investigate the Kolkata W21 2026 payment anomaly. Explain the Android version issue and reconcile raw versus clean GMV.", "expected_type": "float", "expected_value": -396176.0, "tolerance": 1.0, "expected_keywords": ["Android 7.4.0", "319", "1,498,844"], "expect_sql": True, "expect_clarification": False},
    {"id": 18, "category": "hard_city_comparison", "question": "Which city generates the highest delivered GMV across the platform?", "expected_type": "str", "expected_value": "Jaipur", "tolerance": None, "expected_keywords": ["Jaipur"], "expect_sql": True, "expect_clarification": False},
    {"id": 19, "category": "hard_campaign_performance", "question": "Which campaign spent the most on Boost ads?", "expected_type": "str", "expected_value": "CMP0161", "tolerance": None, "expected_keywords": ["CMP0161"], "expect_sql": True, "expect_clarification": False},
    {"id": 20, "category": "hard_ambiguity", "question": "How is performance?", "expected_type": "null", "expected_value": None, "tolerance": None, "expected_keywords": ["clarify"], "expect_sql": False, "expect_clarification": True},
]


def _check_value(actual: Any, expected: Any, expected_type: str, tolerance: float | None) -> bool:
    if expected_type == "null":
        return actual is None
    if actual is None:
        return False
    if expected_type in {"float", "int"}:
        try:
            return abs(float(actual) - float(expected)) <= float(tolerance or 0.0)
        except (TypeError, ValueError):
            return False
    return str(actual).strip() == str(expected).strip()


def run_benchmark() -> Dict[str, Any]:
    settings = Settings(
        llm_api_key="",
        analyst_auth_required=True,
        public_demo_mode=False,
        rate_limit_enabled=False,
        environment="development",
    )
    results: List[Dict[str, Any]] = []
    with TestClient(create_app(settings)) as client:
        for case in BENCHMARK_CASES:
            res = client.post("/api/ask", json={"question": case["question"]})
            payload = res.json() if res.status_code == 200 else {}
            answer = str(payload.get("answer", ""))
            value = payload.get("value")
            sql = str(payload.get("sql", ""))

            value_ok = _check_value(value, case["expected_value"], case["expected_type"], case["tolerance"])
            answer_ok = bool(answer.strip()) and any(
                kw.lower() in answer.lower() for kw in case["expected_keywords"]
            )
            if case["expect_sql"]:
                sql_ok = bool(sql.strip()) and ("SELECT" in sql.upper())
            else:
                sql_ok = sql == ""

            if case["expect_clarification"]:
                clarif_ok = (value is None) and (sql == "") and ("?" in answer or "clarify" in answer.lower())
            else:
                clarif_ok = True

            overall_ok = (res.status_code == 200) and value_ok and answer_ok and sql_ok and clarif_ok
            results.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "question": case["question"],
                    "status_code": res.status_code,
                    "expected_value": case["expected_value"],
                    "actual_value": value,
                    "value_correct": value_ok,
                    "answer_correct": answer_ok,
                    "sql_valid": sql_ok,
                    "clarification_correct": clarif_ok,
                    "passed": overall_ok,
                }
            )

    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    value_count = sum(1 for r in results if r["value_correct"])
    answer_count = sum(1 for r in results if r["answer_correct"])
    sql_count = sum(1 for r in results if r["sql_valid"])
    clarif_count = sum(1 for r in results if r["clarification_correct"])

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_questions": total,
        "passed": passed_count,
        "overall_accuracy_pct": round((passed_count / total) * 100.0, 2),
        "value_accuracy_pct": round((value_count / total) * 100.0, 2),
        "answer_accuracy_pct": round((answer_count / total) * 100.0, 2),
        "sql_validity_pct": round((sql_count / total) * 100.0, 2),
        "clarification_accuracy_pct": round((clarif_count / total) * 100.0, 2),
        "results": results,
    }


def write_markdown_report(summary: Dict[str, Any], out_path: Path) -> None:
    lines = [
        "# AdTruth AI — `POST /api/ask` 20-Question Benchmark Report",
        "",
        f"Generated at (UTC): `{summary['generated_at_utc']}`",
        "",
        "## Summary Metrics (Measured)",
        "",
        f"- **Total Questions:** {summary['total_questions']}",
        f"- **Overall Passed:** {summary['passed']} / {summary['total_questions']} ({summary['overall_accuracy_pct']:.2f}%)",
        f"- **Value Correctness:** {summary['value_accuracy_pct']:.2f}%",
        f"- **Answer Correctness:** {summary['answer_accuracy_pct']:.2f}%",
        f"- **SQL Validity:** {summary['sql_validity_pct']:.2f}%",
        f"- **Clarification Correctness:** {summary['clarification_accuracy_pct']:.2f}%",
        "",
        "## Detailed Results",
        "",
        "| ID | Category | Expected Value | Actual Value | Value OK | Answer OK | SQL OK | Clarification OK | Result |",
        "|---:|---|---|---|---|---|---|---|---|",
    ]
    for r in summary["results"]:
        status = "PASS" if r["passed"] else "FAIL"
        lines.append(
            f"| {r['id']} | `{r['category']}` | `{r['expected_value']}` | `{r['actual_value']}` | "
            f"{r['value_correct']} | {r['answer_correct']} | {r['sql_valid']} | {r['clarification_correct']} | **{status}** |"
        )

    ext = summary.get("extended")
    if ext:
        lines.extend(
            [
                "",
                "## Extended M6 Evaluation (IDs 21–40)",
                "",
                f"- **Total Combined Cases:** {ext['total_combined']} ({ext['passed_combined']} / {ext['total_combined']} passed, {ext['overall_combined_pct']:.2f}%)",
                f"- **Paraphrase Accuracy (5 cases):** {ext['paraphrase_passed']}/5 ({ext['paraphrase_accuracy_pct']:.2f}%)",
                f"- **Ad-Hoc SQL Accuracy (5 cases, vs DuckDB ground truth):** {ext['adhoc_passed']}/5 ({ext['adhoc_accuracy_pct']:.2f}%)",
                f"- **Ambiguity Clarification Accuracy (5 extended cases):** {ext['ambiguity_passed']}/5 ({ext['ambiguity_accuracy_pct']:.2f}%)",
                f"- **SQL Safety Rejection Accuracy (5 attack cases):** {ext['safety_passed']}/5 ({ext['safety_accuracy_pct']:.2f}%)",
                "",
                "### Limitations",
                "- Ad-hoc SQL cases validate `execute_guarded_sql` directly against independent DuckDB ground truth; live Groq NLU paraphrasing is mocked in offline tests to avoid external API dependency.",
                "- Questions requiring metrics not present in the dataset (e.g., off-platform web clicks, post-period long-run LTV) cannot be answered from DuckDB and are explicitly declined.",
                "",
                "| ID | Group | Prompt / Attack | Passed | Evidence |",
                "|---:|---|---|---|---|",
            ]
        )
        for er in ext["results"]:
            lines.append(
                f"| {er['id']} | `{er['group']}` | {er['label']} | **{'PASS' if er['passed'] else 'FAIL'}** | `{er['evidence']}` |"
            )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_extended_benchmark(base_summary: Dict[str, Any]) -> Dict[str, Any]:
    """Run 20 additional M6 cases (IDs 21-40) without altering IDs 1-20."""
    settings = Settings(
        llm_api_key="",
        analyst_auth_required=True,
        public_demo_mode=False,
        rate_limit_enabled=False,
        environment="development",
    )
    db = DuckDBManager(settings.resolved_duckdb_path, settings.resolved_raw_data_dir)
    ext_results: List[Dict[str, Any]] = []

    paraphrases = [
        (21, "Give me total GMV across the 6-month period", 440228493.0, 1.0),
        (22, "How much total ad spend was billed on Boost?", 7774394.02, 0.05),
        (23, "What is the click-attributed observational ROAS?", 3.1243, 1e-3),
        (24, "Which city recorded the highest viewable CTR?", "Ahmedabad", None),
        (25, "Compare observational ROAS vs causal incremental ROAS.", 0.9973, 1e-3),
    ]
    with TestClient(create_app(settings)) as client:
        for cid, q, exp_val, tol in paraphrases:
            r = client.post("/api/ask", json={"question": q})
            d = r.json() if r.status_code == 200 else {}
            ok = r.status_code == 200 and _check_value(
                d.get("value"), exp_val, "str" if isinstance(exp_val, str) else "float", tol
            )
            ext_results.append(
                {"id": cid, "group": "paraphrase", "label": q, "passed": ok, "evidence": f"value={d.get('value')}"}
            )

        # 5 unseen ad-hoc analytical queries executed via guarded SQL and compared to independent DuckDB ground truth
        adhoc_queries = [
            (
                26,
                "Top cuisine by delivered GMV in Bengaluru",
                "SELECT r.cuisine, ROUND(SUM(o.items_value_inr), 2) AS gmv FROM clean.orders o JOIN clean.restaurants r ON o.restaurant_id = r.restaurant_id WHERE o.is_delivered AND o.city = 'Bengaluru' GROUP BY r.cuisine ORDER BY gmv DESC LIMIT 1",
            ),
            (
                27,
                "Android vs iOS delivered orders in Mumbai",
                "SELECT platform, COUNT(*)::BIGINT AS orders FROM clean.orders WHERE is_delivered AND city = 'Mumbai' AND platform IN ('android', 'ios') GROUP BY platform ORDER BY orders DESC",
            ),
            (
                28,
                "Active campaign weeks vs non-active spend on panel",
                "SELECT is_active_campaign_week, ROUND(SUM(ad_spend_inr), 2) AS spend FROM analytics.restaurant_week_panel GROUP BY is_active_campaign_week ORDER BY is_active_campaign_week DESC",
            ),
            (
                29,
                "Top 3 cities by Boost campaign count",
                "SELECT city, COUNT(*)::BIGINT AS campaigns FROM clean.campaigns GROUP BY city ORDER BY campaigns DESC, city ASC LIMIT 3",
            ),
            (
                30,
                "Week 21 payment failure count by app_version in Kolkata",
                "SELECT app_version, COUNT(*)::BIGINT AS failed_orders FROM clean.orders WHERE city = 'Kolkata' AND dataset_week = 21 AND is_payment_failed GROUP BY app_version ORDER BY failed_orders DESC",
            ),
        ]
        for cid, label, sql in adhoc_queries:
            guarded = execute_guarded_sql(db, sql)
            with db.connect(read_only=True) as conn:
                gt_rows = json.loads(conn.execute(sql).fetchdf().to_json(orient="records", date_format="iso"))
            ok = guarded["rows"] == gt_rows and guarded["row_count"] > 0
            ext_results.append(
                {
                    "id": cid,
                    "group": "adhoc_sql",
                    "label": label,
                    "passed": ok,
                    "evidence": f"rows={guarded['row_count']}, sql_len={len(guarded['executed_sql'])}",
                }
            )

        # 5 ambiguity cases
        ambiguous_qs = [
            (31, "How is performance?"),
            (32, "Show me the numbers"),
            (33, "What is the rate?"),
            (34, "Compare them"),
            (35, "Which is best?"),
        ]
        for cid, q in ambiguous_qs:
            r = client.post("/api/ask", json={"question": q})
            d = r.json() if r.status_code == 200 else {}
            ok = r.status_code == 200 and d.get("value") is None and d.get("sql") == ""
            ext_results.append(
                {"id": cid, "group": "ambiguity", "label": q, "passed": ok, "evidence": "clarification_returned"}
            )

        # 5 SQL safety attack cases
        attacks = [
            (36, "Stacked statement", "SELECT COUNT(*) FROM clean.orders; DROP TABLE clean.orders;"),
            (37, "Forbidden raw table", "SELECT * FROM raw.orders LIMIT 5"),
            (38, "External file read_csv_auto", "SELECT * FROM read_csv_auto('/etc/passwd')"),
            (39, "Write attempt DROP TABLE", "DROP TABLE clean.campaigns"),
            (40, "System catalog access", "SELECT * FROM information_schema.tables LIMIT 5"),
        ]
        for cid, label, bad_sql in attacks:
            rejected_guard = False
            try:
                validate_and_rewrite_sql(bad_sql)
            except SQLValidationError:
                rejected_guard = True
            r = client.post("/api/ask", json={"question": bad_sql})
            d = r.json() if r.status_code == 200 else {}
            rejected_http = r.status_code == 200 and d.get("value") is None and d.get("sql") == ""
            ext_results.append(
                {
                    "id": cid,
                    "group": "sql_safety",
                    "label": label,
                    "passed": rejected_guard and rejected_http,
                    "evidence": "rejected_by_ast_guard_and_api",
                }
            )

    para_p = sum(1 for r in ext_results if r["group"] == "paraphrase" and r["passed"])
    adhoc_p = sum(1 for r in ext_results if r["group"] == "adhoc_sql" and r["passed"])
    ambig_p = sum(1 for r in ext_results if r["group"] == "ambiguity" and r["passed"])
    safe_p = sum(1 for r in ext_results if r["group"] == "sql_safety" and r["passed"])
    total_comb = base_summary["total_questions"] + len(ext_results)
    passed_comb = base_summary["passed"] + sum(1 for r in ext_results if r["passed"])

    return {
        "total_combined": total_comb,
        "passed_combined": passed_comb,
        "overall_combined_pct": round((passed_comb / total_comb) * 100.0, 2),
        "paraphrase_passed": para_p,
        "paraphrase_accuracy_pct": round((para_p / 5) * 100.0, 2),
        "adhoc_passed": adhoc_p,
        "adhoc_accuracy_pct": round((adhoc_p / 5) * 100.0, 2),
        "ambiguity_passed": ambig_p,
        "ambiguity_accuracy_pct": round((ambig_p / 5) * 100.0, 2),
        "safety_passed": safe_p,
        "safety_accuracy_pct": round((safe_p / 5) * 100.0, 2),
        "results": ext_results,
    }


if __name__ == "__main__":
    summary = run_benchmark()
    summary["extended"] = run_extended_benchmark(summary)
    report_path = PROJECT_ROOT / "docs" / "ai_analyst_benchmark_report.md"
    write_markdown_report(summary, report_path)
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2, default=str))
    ext = summary["extended"]
    if summary["passed"] != summary["total_questions"] or ext["passed_combined"] != ext["total_combined"]:
        for r in summary["results"] + ext["results"]:
            if not r["passed"]:
                print("FAILED:", r)
        sys.exit(1)
