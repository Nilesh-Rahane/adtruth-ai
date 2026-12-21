"""Reproducible DuckDB + Pandas data profiling script for AdTruth AI.

Inspects actual CSV files in backend/data/raw/ without altering them and writes
structured findings to backend/data/profiles/data_profile.json and data_profile.md.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import duckdb
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import EXPECTED_RAW_FILES, get_settings
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)

WAVE_1_CITIES = {"Bengaluru", "Hyderabad", "Pune", "Chennai"}
WAVE_1_LAUNCH = "2026-06-01"
WAVE_2_LAUNCH = "2026-07-27"


def _escape_sql_string(value: str) -> str:
    return value.replace("'", "''")


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _json_default(value: Any) -> Any:
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if pd.isna(value):
        return None
    return str(value)


def _scalar(conn: duckdb.DuckDBPyConnection, query: str) -> Any:
    row = conn.execute(query).fetchone()
    return row[0] if row else None


def _rows_as_dicts(conn: duckdb.DuckDBPyConnection, query: str) -> List[Dict[str, Any]]:
    df = conn.execute(query).fetchdf()
    if df.empty:
        return []
    return json.loads(df.to_json(orient="records", date_format="iso"))


def profile_table(conn: duckdb.DuckDBPyConnection, table_name: str, csv_path: Path) -> Dict[str, Any]:
    """Profile a single loaded DuckDB table for schema, nulls, ranges, and duplicates."""
    row_count = int(_scalar(conn, f"SELECT COUNT(*) FROM {table_name}"))
    schema_rows = conn.execute(f"DESCRIBE {table_name}").fetchall()
    columns_info: List[Dict[str, Any]] = []

    exact_distinct_rows = int(
        _scalar(conn, f"SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {table_name})")
    )
    exact_duplicate_rows = row_count - exact_distinct_rows

    for col_name, col_type, *_ in schema_rows:
        qcol = _quote_ident(col_name)
        is_text = "CHAR" in col_type.upper() or "VARCHAR" in col_type.upper()
        is_numeric = any(
            tok in col_type.upper() for tok in ("INT", "BIGINT", "DOUBLE", "FLOAT", "DECIMAL", "HUGEINT")
        )
        is_temporal = any(tok in col_type.upper() for tok in ("DATE", "TIME", "TIMESTAMP"))

        stats_query = f"""
            SELECT
                COUNT(*) - COUNT({qcol}) AS null_count,
                COUNT(DISTINCT {qcol}) AS distinct_count
            FROM {table_name}
        """
        null_count, distinct_count = conn.execute(stats_query).fetchone()
        null_count = int(null_count)
        distinct_count = int(distinct_count)

        empty_string_count = 0
        leading_trailing_ws_count = 0
        if is_text:
            ws_query = f"""
                SELECT
                    SUM(CASE WHEN {qcol} IS NOT NULL AND TRIM({qcol}) = '' THEN 1 ELSE 0 END),
                    SUM(CASE WHEN {qcol} IS NOT NULL AND {qcol} != TRIM({qcol}) THEN 1 ELSE 0 END)
                FROM {table_name}
            """
            empty_val, ws_val = conn.execute(ws_query).fetchone()
            empty_string_count = int(empty_val or 0)
            leading_trailing_ws_count = int(ws_val or 0)

        min_val = None
        max_val = None
        if is_numeric or is_temporal:
            min_raw, max_raw = conn.execute(
                f"SELECT MIN({qcol}), MAX({qcol}) FROM {table_name}"
            ).fetchone()
            min_val = _json_default(min_raw) if min_raw is not None else None
            max_val = _json_default(max_raw) if max_raw is not None else None

        samples = [
            _json_default(r[0]) if r[0] is not None else None
            for r in conn.execute(
                f"""
                SELECT DISTINCT {qcol}
                FROM {table_name}
                WHERE {qcol} IS NOT NULL
                LIMIT 5
                """
            ).fetchall()
        ]

        columns_info.append(
            {
                "column": col_name,
                "dtype": col_type,
                "null_count": null_count,
                "null_pct": round((null_count / row_count) * 100, 4) if row_count else 0.0,
                "empty_string_count": empty_string_count,
                "leading_trailing_ws_count": leading_trailing_ws_count,
                "distinct_count": distinct_count,
                "min": min_val,
                "max": max_val,
                "samples": samples,
            }
        )

    return {
        "table": table_name,
        "file": csv_path.name,
        "size_bytes": csv_path.stat().st_size,
        "size_mb": round(csv_path.stat().st_size / (1024 * 1024), 2),
        "row_count": row_count,
        "column_count": len(columns_info),
        "exact_duplicate_rows": exact_duplicate_rows,
        "columns": columns_info,
    }


def _duplicate_key_stats(
    conn: duckdb.DuckDBPyConnection, table: str, key_cols: List[str]
) -> Dict[str, Any]:
    cols_expr = ", ".join(_quote_ident(c) for c in key_cols)
    dup_groups = int(
        _scalar(
            conn,
            f"""
            SELECT COUNT(*) FROM (
                SELECT {cols_expr}, COUNT(*) AS cnt
                FROM {table}
                GROUP BY {cols_expr}
                HAVING COUNT(*) > 1
            )
            """,
        )
    )
    extra_rows = int(
        _scalar(
            conn,
            f"""
            SELECT COALESCE(SUM(cnt - 1), 0) FROM (
                SELECT {cols_expr}, COUNT(*) AS cnt
                FROM {table}
                GROUP BY {cols_expr}
                HAVING COUNT(*) > 1
            )
            """,
        )
    )
    samples = _rows_as_dicts(
        conn,
        f"""
        SELECT {cols_expr}, COUNT(*) AS cnt
        FROM {table}
        GROUP BY {cols_expr}
        HAVING COUNT(*) > 1
        ORDER BY cnt DESC, {cols_expr}
        LIMIT 10
        """,
    )
    return {
        "table": table,
        "key": key_cols,
        "duplicate_key_groups": dup_groups,
        "extra_duplicate_rows": extra_rows,
        "sample_duplicates": samples,
    }


def run_quality_checks(conn: duckdb.DuckDBPyConnection, loaded_tables: List[str]) -> Dict[str, Any]:
    """Run targeted data quality and cross-table integrity checks."""
    available = set(loaded_tables)
    checks: Dict[str, Any] = {
        "duplicate_keys": [],
        "city_consistency": {},
        "campaign_and_click_integrity": {},
        "impressions_integrity": {},
        "orders_integrity": {},
        "sessions_integrity": {},
        "calendar_integrity": {},
        "restaurants_integrity": {},
    }

    # 1. Duplicate primary / composite keys
    key_specs = [
        ("orders", ["order_id"]),
        ("ad_clicks", ["click_id"]),
        ("campaigns", ["campaign_id"]),
        ("restaurants", ["restaurant_id"]),
        ("ad_impressions", ["campaign_id", "date"]),
        ("calendar", ["date", "city"]),
        ("sessions", ["city", "date", "platform", "app_version"]),
    ]
    for tbl, cols in key_specs:
        if tbl in available:
            checks["duplicate_keys"].append(_duplicate_key_stats(conn, tbl, cols))

    # 2. Inconsistent city names across tables
    city_tables = [t for t in ("orders", "restaurants", "sessions", "calendar") if t in available]
    per_table_cities: Dict[str, List[Dict[str, Any]]] = {}
    normalized_map: Dict[str, set[str]] = {}
    for tbl in city_tables:
        rows = _rows_as_dicts(
            conn,
            f"""
            SELECT
                city AS raw_city,
                COUNT(*) AS row_count
            FROM {tbl}
            GROUP BY city
            ORDER BY LOWER(TRIM(COALESCE(city, ''))), city
            """,
        )
        per_table_cities[tbl] = rows
        for r in rows:
            raw = r["raw_city"]
            if raw is None:
                continue
            norm = raw.strip().lower()
            normalized_map.setdefault(norm, set()).add(raw)

    collisions = {norm: sorted(vals) for norm, vals in normalized_map.items() if len(vals) > 1}
    checks["city_consistency"] = {
        "distinct_raw_values_by_table": per_table_cities,
        "case_or_whitespace_variants": collisions,
        "distinct_normalized_count": len(normalized_map),
    }

    if {"orders", "restaurants"}.issubset(available):
        mismatches = _rows_as_dicts(
            conn,
            """
            SELECT
                o.city AS order_city,
                r.city AS restaurant_city,
                COUNT(*) AS order_count
            FROM orders o
            JOIN restaurants r ON o.restaurant_id = r.restaurant_id
            WHERE o.city IS DISTINCT FROM r.city
            GROUP BY o.city, r.city
            ORDER BY order_count DESC
            LIMIT 25
            """,
        )
        total_mismatch_orders = int(
            _scalar(
                conn,
                """
                SELECT COUNT(*)
                FROM orders o
                JOIN restaurants r ON o.restaurant_id = r.restaurant_id
                WHERE o.city IS DISTINCT FROM r.city
                """,
            )
        )
        checks["city_consistency"]["order_vs_restaurant_city_mismatch_count"] = total_mismatch_orders
        checks["city_consistency"]["order_vs_restaurant_city_mismatches"] = mismatches

    # 3. Orders integrity & distributions
    if "orders" in available:
        orders_info: Dict[str, Any] = {
            "status_distribution": _rows_as_dicts(
                conn,
                "SELECT status, COUNT(*) AS count FROM orders GROUP BY status ORDER BY count DESC",
            ),
            "platform_distribution": _rows_as_dicts(
                conn,
                "SELECT platform, COUNT(*) AS count FROM orders GROUP BY platform ORDER BY count DESC",
            ),
            "payment_method_distribution": _rows_as_dicts(
                conn,
                "SELECT payment_method, COUNT(*) AS count FROM orders GROUP BY payment_method ORDER BY count DESC",
            ),
            "app_version_distribution": _rows_as_dicts(
                conn,
                "SELECT platform, app_version, COUNT(*) AS count FROM orders GROUP BY platform, app_version ORDER BY platform, count DESC",
            ),
            "negative_items_value_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM orders WHERE items_value_inr < 0")
            ),
            "zero_items_value_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM orders WHERE items_value_inr = 0")
            ),
            "negative_delivery_fee_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM orders WHERE delivery_fee_inr < 0")
            ),
            "negative_discount_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM orders WHERE discount_inr < 0")
            ),
            "discount_exceeds_items_value_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM orders WHERE discount_inr > items_value_inr")
            ),
            "items_value_quantiles": _rows_as_dicts(
                conn,
                """
                SELECT
                    MIN(items_value_inr) AS min_val,
                    QUANTILE_CONT(items_value_inr, 0.01) AS p01,
                    QUANTILE_CONT(items_value_inr, 0.50) AS p50,
                    QUANTILE_CONT(items_value_inr, 0.99) AS p99,
                    MAX(items_value_inr) AS max_val
                FROM orders
                """,
            )[0],
            "near_duplicate_orders_same_rest_cust_ts_val": int(
                _scalar(
                    conn,
                    """
                    SELECT COALESCE(SUM(cnt - 1), 0) FROM (
                        SELECT restaurant_id, customer_id, order_ts, items_value_inr, COUNT(*) AS cnt
                        FROM orders
                        GROUP BY restaurant_id, customer_id, order_ts, items_value_inr
                        HAVING COUNT(*) > 1
                    )
                    """,
                )
            ),
        }
        if "restaurants" in available:
            orders_info["orphan_restaurant_id_rows"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM orders o
                    LEFT JOIN restaurants r ON o.restaurant_id = r.restaurant_id
                    WHERE r.restaurant_id IS NULL
                    """,
                )
            )
            orders_info["orders_before_restaurant_onboarding"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM orders o
                    JOIN restaurants r ON o.restaurant_id = r.restaurant_id
                    WHERE CAST(o.order_ts AS DATE) < CAST(r.onboarded_at AS DATE)
                    """,
                )
            )
        checks["orders_integrity"] = orders_info

    # 4. Campaign & click integrity
    if "campaigns" in available:
        camp_info: Dict[str, Any] = {
            "total_campaigns": int(_scalar(conn, "SELECT COUNT(*) FROM campaigns")),
            "end_before_start_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM campaigns WHERE end_date < start_date")
            ),
            "non_positive_cpc_bid_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM campaigns WHERE cpc_bid_inr <= 0")
            ),
            "non_positive_daily_budget_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM campaigns WHERE daily_budget_inr <= 0")
            ),
            "objective_distribution": _rows_as_dicts(
                conn,
                "SELECT objective, COUNT(*) AS count FROM campaigns GROUP BY objective ORDER BY count DESC",
            ),
        }
        if "restaurants" in available:
            camp_info["orphan_restaurant_id_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM campaigns c
                    LEFT JOIN restaurants r ON c.restaurant_id = r.restaurant_id
                    WHERE r.restaurant_id IS NULL
                    """,
                )
            )
        checks["campaign_and_click_integrity"]["campaigns"] = camp_info

    if "ad_clicks" in available:
        click_info: Dict[str, Any] = {
            "total_clicks": int(_scalar(conn, "SELECT COUNT(*) FROM ad_clicks")),
            "null_campaign_id_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM ad_clicks WHERE campaign_id IS NULL")
            ),
            "zero_cost_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM ad_clicks WHERE cost_inr = 0")
            ),
            "negative_cost_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM ad_clicks WHERE cost_inr < 0")
            ),
            "cost_quantiles": _rows_as_dicts(
                conn,
                """
                SELECT
                    MIN(cost_inr) AS min_val,
                    QUANTILE_CONT(cost_inr, 0.01) AS p01,
                    QUANTILE_CONT(cost_inr, 0.50) AS p50,
                    QUANTILE_CONT(cost_inr, 0.99) AS p99,
                    MAX(cost_inr) AS max_val
                FROM ad_clicks
                """,
            )[0],
            "platform_distribution": _rows_as_dicts(
                conn,
                "SELECT platform, COUNT(*) AS count FROM ad_clicks GROUP BY platform ORDER BY count DESC",
            ),
            "clicks_before_2026_06_01": int(
                _scalar(
                    conn,
                    f"SELECT COUNT(*) FROM ad_clicks WHERE CAST(click_ts AS DATE) < DATE '{WAVE_1_LAUNCH}'",
                )
            ),
            "earliest_click_dates": _rows_as_dicts(
                conn,
                """
                SELECT CAST(click_ts AS DATE) AS click_date, COUNT(*) AS clicks
                FROM ad_clicks
                GROUP BY click_date
                ORDER BY click_date
                LIMIT 10
                """,
            ),
            "duplicate_click_same_cust_rest_ts": int(
                _scalar(
                    conn,
                    """
                    SELECT COALESCE(SUM(cnt - 1), 0) FROM (
                        SELECT restaurant_id, customer_id, click_ts, campaign_id, COUNT(*) AS cnt
                        FROM ad_clicks
                        GROUP BY restaurant_id, customer_id, click_ts, campaign_id
                        HAVING COUNT(*) > 1
                    )
                    """,
                )
            ),
        }
        if "restaurants" in available:
            click_info["orphan_restaurant_id_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_clicks k
                    LEFT JOIN restaurants r ON k.restaurant_id = r.restaurant_id
                    WHERE r.restaurant_id IS NULL
                    """,
                )
            )
            wave1_sql = ", ".join(f"'{c}'" for c in sorted(WAVE_1_CITIES))
            click_info["clicks_before_city_wave_launch"] = int(
                _scalar(
                    conn,
                    f"""
                    SELECT COUNT(*) FROM ad_clicks k
                    JOIN restaurants r ON k.restaurant_id = r.restaurant_id
                    WHERE (r.city IN ({wave1_sql}) AND CAST(k.click_ts AS DATE) < DATE '{WAVE_1_LAUNCH}')
                       OR (r.city NOT IN ({wave1_sql}) AND CAST(k.click_ts AS DATE) < DATE '{WAVE_2_LAUNCH}')
                    """,
                )
            )
        if "campaigns" in available:
            click_info["invalid_campaign_id_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_clicks k
                    LEFT JOIN campaigns c ON k.campaign_id = c.campaign_id
                    WHERE k.campaign_id IS NOT NULL AND c.campaign_id IS NULL
                    """,
                )
            )
            click_info["invalid_campaign_id_samples"] = _rows_as_dicts(
                conn,
                """
                SELECT k.campaign_id, COUNT(*) AS click_count
                FROM ad_clicks k
                LEFT JOIN campaigns c ON k.campaign_id = c.campaign_id
                WHERE k.campaign_id IS NOT NULL AND c.campaign_id IS NULL
                GROUP BY k.campaign_id
                ORDER BY click_count DESC
                LIMIT 10
                """,
            )
            click_info["restaurant_mismatch_with_campaign_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_clicks k
                    JOIN campaigns c ON k.campaign_id = c.campaign_id
                    WHERE k.restaurant_id IS DISTINCT FROM c.restaurant_id
                    """,
                )
            )
            click_info["clicks_before_campaign_start_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_clicks k
                    JOIN campaigns c ON k.campaign_id = c.campaign_id
                    WHERE CAST(k.click_ts AS DATE) < CAST(c.start_date AS DATE)
                    """,
                )
            )
            click_info["clicks_after_campaign_end_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_clicks k
                    JOIN campaigns c ON k.campaign_id = c.campaign_id
                    WHERE CAST(k.click_ts AS DATE) > CAST(c.end_date AS DATE)
                    """,
                )
            )
            click_info["clicks_cost_gt_bid_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_clicks k
                    JOIN campaigns c ON k.campaign_id = c.campaign_id
                    WHERE k.cost_inr > c.cpc_bid_inr
                    """,
                )
            )
        checks["campaign_and_click_integrity"]["ad_clicks"] = click_info

    # 5. Ad impressions integrity
    if "ad_impressions" in available:
        imp_info: Dict[str, Any] = {
            "total_rows": int(_scalar(conn, "SELECT COUNT(*) FROM ad_impressions")),
            "negative_impressions_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM ad_impressions WHERE impressions < 0")
            ),
            "negative_viewable_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM ad_impressions WHERE viewable_impressions < 0")
            ),
            "viewable_gt_impressions_count": int(
                _scalar(
                    conn,
                    "SELECT COUNT(*) FROM ad_impressions WHERE viewable_impressions > impressions",
                )
            ),
            "zero_impressions_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM ad_impressions WHERE impressions = 0")
            ),
        }
        if "campaigns" in available:
            imp_info["invalid_campaign_id_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_impressions i
                    LEFT JOIN campaigns c ON i.campaign_id = c.campaign_id
                    WHERE c.campaign_id IS NULL
                    """,
                )
            )
            imp_info["before_campaign_start_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_impressions i
                    JOIN campaigns c ON i.campaign_id = c.campaign_id
                    WHERE CAST(i.date AS DATE) < CAST(c.start_date AS DATE)
                    """,
                )
            )
            imp_info["after_campaign_end_count"] = int(
                _scalar(
                    conn,
                    """
                    SELECT COUNT(*) FROM ad_impressions i
                    JOIN campaigns c ON i.campaign_id = c.campaign_id
                    WHERE CAST(i.date AS DATE) > CAST(c.end_date AS DATE)
                    """,
                )
            )
        checks["impressions_integrity"] = imp_info

    # 6. Restaurants integrity
    if "restaurants" in available:
        checks["restaurants_integrity"] = {
            "cuisine_distribution": _rows_as_dicts(
                conn,
                "SELECT cuisine, COUNT(*) AS count FROM restaurants GROUP BY cuisine ORDER BY count DESC",
            ),
            "rating_out_of_range_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM restaurants WHERE rating < 1 OR rating > 5")
            ),
            "non_positive_avg_price_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM restaurants WHERE avg_item_price <= 0")
            ),
        }

    # 7. Sessions integrity
    if "sessions" in available:
        checks["sessions_integrity"] = {
            "negative_or_zero_sessions_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM sessions WHERE sessions <= 0")
            ),
            "platform_app_version_distribution": _rows_as_dicts(
                conn,
                """
                SELECT platform, app_version, COUNT(*) AS rows, SUM(sessions) AS total_sessions
                FROM sessions
                GROUP BY platform, app_version
                ORDER BY platform, app_version
                """,
            ),
        }

    # 8. Calendar integrity
    if "calendar" in available:
        checks["calendar_integrity"] = {
            "distinct_dates": int(_scalar(conn, "SELECT COUNT(DISTINCT date) FROM calendar")),
            "distinct_cities": int(_scalar(conn, "SELECT COUNT(DISTINCT city) FROM calendar")),
            "negative_rain_count": int(
                _scalar(conn, "SELECT COUNT(*) FROM calendar WHERE rain_mm < 0")
            ),
            "festival_rows": int(
                _scalar(conn, "SELECT COUNT(*) FROM calendar WHERE is_festival = true")
            ),
            "festival_names": _rows_as_dicts(
                conn,
                """
                SELECT festival_name, COUNT(*) AS rows
                FROM calendar
                WHERE is_festival = true
                GROUP BY festival_name
                ORDER BY rows DESC
                """,
            ),
        }

    return checks


def render_markdown_report(profile: Dict[str, Any]) -> str:
    """Render profiling JSON dictionary into a concise, scannable Markdown report."""
    lines: List[str] = [
        "# AdTruth AI — Raw Data Profile Report",
        "",
        f"- **Generated (UTC):** {profile['generated_at_utc']}",
        f"- **Raw directory:** `{profile['raw_data_dir']}`",
        f"- **Expected files:** {profile['expected_file_count']} | **Found:** {profile['present_file_count']} | **Missing:** {len(profile['missing_files'])}",
        "",
    ]

    if profile["missing_files"]:
        lines.append("## Missing Files")
        for f in profile["missing_files"]:
            lines.append(f"- `{f}`")
        lines.append("")

    if profile["errors"]:
        lines.append("## Errors")
        for tbl, err in profile["errors"].items():
            lines.append(f"- `{tbl}`: {err}")
        lines.append("")

    lines.append("## Table Summary")
    lines.append("")
    lines.append("| Table | File | Size (MB) | Rows | Cols | Exact Dup Rows |")
    lines.append("|---|---|---:|---:|---:|---:|")
    for t in profile["tables"]:
        lines.append(
            f"| `{t['table']}` | `{t['file']}` | {t['size_mb']:.2f} | {t['row_count']:,} | {t['column_count']} | {t['exact_duplicate_rows']:,} |"
        )
    lines.append("")

    lines.append("## Actual Schemas & Column Stats")
    lines.append("")
    for t in profile["tables"]:
        lines.append(f"### `{t['table']}` ({t['row_count']:,} rows)")
        lines.append("")
        lines.append("| Column | Type | Nulls | Null % | Empty Str | Trim WS | Distinct | Min | Max |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---|---|")
        for c in t["columns"]:
            min_s = "" if c["min"] is None else str(c["min"])
            max_s = "" if c["max"] is None else str(c["max"])
            lines.append(
                f"| `{c['column']}` | `{c['dtype']}` | {c['null_count']:,} | {c['null_pct']:.2f}% | "
                f"{c['empty_string_count']:,} | {c['leading_trailing_ws_count']:,} | {c['distinct_count']:,} | {min_s} | {max_s} |"
            )
        lines.append("")

    qc = profile["quality_checks"]
    lines.append("## Key Uniqueness / Duplicate IDs")
    lines.append("")
    lines.append("| Table | Key | Duplicate Groups | Extra Duplicate Rows |")
    lines.append("|---|---|---:|---:|")
    for dk in qc["duplicate_keys"]:
        key_str = ", ".join(dk["key"])
        lines.append(
            f"| `{dk['table']}` | `{key_str}` | {dk['duplicate_key_groups']:,} | {dk['extra_duplicate_rows']:,} |"
        )
    lines.append("")

    cc = qc.get("city_consistency", {})
    if cc:
        lines.append("## City Name Consistency")
        lines.append("")
        variants = cc.get("case_or_whitespace_variants", {})
        lines.append(f"- Distinct normalized city names: **{cc.get('distinct_normalized_count', 0)}**")
        lines.append(f"- Case/whitespace variants detected: **{len(variants)}**")
        for norm, raw_list in variants.items():
            lines.append(f"  - `{norm}`: {raw_list}")
        if "order_vs_restaurant_city_mismatch_count" in cc:
            lines.append(
                f"- `orders.city != restaurants.city` rows: **{cc['order_vs_restaurant_city_mismatch_count']:,}**"
            )
        lines.append("")

    ci = qc.get("campaign_and_click_integrity", {})
    if ci:
        lines.append("## Campaign & Click Integrity")
        lines.append("")
        if "campaigns" in ci:
            c = ci["campaigns"]
            lines.append(f"- Campaigns total: **{c['total_campaigns']:,}** | `end < start`: **{c['end_before_start_count']:,}** | orphan `restaurant_id`: **{c.get('orphan_restaurant_id_count', 'N/A')}**")
        if "ad_clicks" in ci:
            k = ci["ad_clicks"]
            lines.append(f"- Clicks total: **{k['total_clicks']:,}**")
            lines.append(f"- Null `campaign_id`: **{k['null_campaign_id_count']:,}**")
            lines.append(f"- Invalid `campaign_id` (not in campaigns): **{k.get('invalid_campaign_id_count', 'N/A')}**")
            lines.append(f"- Orphan `restaurant_id`: **{k.get('orphan_restaurant_id_count', 'N/A')}**")
            lines.append(f"- `click.restaurant_id != campaign.restaurant_id`: **{k.get('restaurant_mismatch_with_campaign_count', 'N/A')}**")
            lines.append(f"- Clicks before campaign `start_date`: **{k.get('clicks_before_campaign_start_count', 'N/A')}**")
            lines.append(f"- Clicks after campaign `end_date`: **{k.get('clicks_after_campaign_end_count', 'N/A')}**")
            lines.append(f"- Clicks before `2026-06-01`: **{k['clicks_before_2026_06_01']:,}**")
            lines.append(f"- Clicks before city wave launch: **{k.get('clicks_before_city_wave_launch', 'N/A')}**")
            lines.append(f"- Zero cost: **{k['zero_cost_count']:,}** | Negative cost: **{k['negative_cost_count']:,}** | Cost > CPC bid: **{k.get('clicks_cost_gt_bid_count', 'N/A')}**")
            lines.append(f"- Duplicate `(restaurant_id, customer_id, click_ts, campaign_id)` extra rows: **{k['duplicate_click_same_cust_rest_ts']:,}**")
        lines.append("")

    imp = qc.get("impressions_integrity", {})
    if imp:
        lines.append("## Ad Impressions Integrity")
        lines.append("")
        lines.append(f"- Rows: **{imp['total_rows']:,}** | Invalid `campaign_id`: **{imp.get('invalid_campaign_id_count', 'N/A')}**")
        lines.append(f"- `viewable_impressions > impressions`: **{imp['viewable_gt_impressions_count']:,}**")
        lines.append(f"- Negative impressions: **{imp['negative_impressions_count']:,}** | Zero impressions: **{imp['zero_impressions_count']:,}**")
        lines.append(f"- Before campaign `start_date`: **{imp.get('before_campaign_start_count', 'N/A')}** | After `end_date`: **{imp.get('after_campaign_end_count', 'N/A')}**")
        lines.append("")

    oi = qc.get("orders_integrity", {})
    if oi:
        lines.append("## Orders Integrity")
        lines.append("")
        lines.append(f"- Negative `items_value_inr`: **{oi['negative_items_value_count']:,}** | Zero: **{oi['zero_items_value_count']:,}**")
        lines.append(f"- Negative `delivery_fee_inr`: **{oi['negative_delivery_fee_count']:,}** | Negative `discount_inr`: **{oi['negative_discount_count']:,}**")
        lines.append(f"- `discount_inr > items_value_inr`: **{oi['discount_exceeds_items_value_count']:,}**")
        lines.append(f"- Orphan `restaurant_id`: **{oi.get('orphan_restaurant_id_rows', 'N/A')}**")
        lines.append(f"- Near-dup `(restaurant_id, customer_id, order_ts, items_value_inr)` extra rows: **{oi['near_duplicate_orders_same_rest_cust_ts_val']:,}**")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)

    raw_dir = settings.resolved_raw_data_dir
    profiles_dir = settings.resolved_profiles_dir
    profiles_dir.mkdir(parents=True, exist_ok=True)

    missing_files: List[str] = []
    errors: Dict[str, str] = {}
    table_profiles: List[Dict[str, Any]] = []
    loaded_tables: List[str] = []

    logger.info("Starting raw data profiling in %s", raw_dir)
    conn = duckdb.connect(":memory:")
    try:
        for table_name, filename in EXPECTED_RAW_FILES.items():
            csv_path = raw_dir / filename
            if not csv_path.is_file():
                logger.warning("Missing raw file: %s", csv_path)
                missing_files.append(filename)
                continue
            try:
                escaped = _escape_sql_string(csv_path.resolve().as_posix())
                conn.execute(
                    f"""
                    CREATE OR REPLACE TABLE {table_name} AS
                    SELECT * FROM read_csv_auto('{escaped}', header = true, sample_size = -1)
                    """
                )
                loaded_tables.append(table_name)
                logger.info("Profiling %s (%s)...", table_name, filename)
                table_profiles.append(profile_table(conn, table_name, csv_path))
            except Exception as exc:
                logger.exception("Failed to profile %s", filename)
                errors[table_name] = str(exc)

        quality_checks = run_quality_checks(conn, loaded_tables)
    finally:
        conn.close()

    profile_report: Dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "raw_data_dir": str(raw_dir),
        "expected_file_count": len(EXPECTED_RAW_FILES),
        "present_file_count": len(EXPECTED_RAW_FILES) - len(missing_files),
        "missing_files": missing_files,
        "errors": errors,
        "tables": table_profiles,
        "quality_checks": quality_checks,
    }

    json_path = profiles_dir / "data_profile.json"
    md_path = profiles_dir / "data_profile.md"
    json_path.write_text(json.dumps(profile_report, indent=2, default=_json_default), encoding="utf-8")
    md_path.write_text(render_markdown_report(profile_report), encoding="utf-8")

    logger.info("Saved JSON profile to %s", json_path)
    logger.info("Saved Markdown profile to %s", md_path)

    print(f"Profile generated:\n  - {json_path}\n  - {md_path}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
