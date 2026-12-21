"""Evidence-based data audit covering all AdTruth AI Round 2 anomaly investigations."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import duckdb

from app.db.duckdb_manager import DuckDBManager
from app.pipeline.cleaning import (
    CITY_ALIAS_MAP,
    WAVE_1_CITIES,
    WAVE_1_LAUNCH_DATE,
    WAVE_2_LAUNCH_DATE,
)

logger = logging.getLogger(__name__)


def _query_dicts(conn: duckdb.DuckDBPyConnection, sql: str) -> List[Dict[str, Any]]:
    df = conn.execute(sql).fetchdf()
    if df.empty:
        return []
    return json.loads(df.to_json(orient="records", date_format="iso"))


class DataAuditor:
    """Runs deep-dive audit queries against DuckDB's immutable `raw` schema."""

    def __init__(self, db_manager: DuckDBManager) -> None:
        self.db_manager = db_manager

    def run_audit(self, output_path: Path | None = None) -> Dict[str, Any]:
        """Execute all 8 anomaly investigations and optionally persist JSON output."""
        logger.info("Running deep-dive audit against %s", self.db_manager.db_path)
        with self.db_manager.connect(read_only=True) as conn:
            audit: Dict[str, Any] = {
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "db_path": str(self.db_manager.db_path),
                "findings": {
                    "duplicate_orders": self._audit_duplicate_orders(conn),
                    "missing_customer_ids": self._audit_missing_customer_ids(conn),
                    "legacy_city_aliases": self._audit_city_aliases(conn),
                    "pre_campaign_start_clicks": self._audit_pre_start_clicks(conn),
                    "pre_campaign_start_impressions": self._audit_pre_start_impressions(conn),
                    "campaign_and_city_rollout": self._audit_rollout_timing(conn),
                    "kolkata_week21_app_version_anomaly": self._audit_kolkata_week21_anomaly(conn),
                    "duplicate_click_burst": self._audit_duplicate_click_burst(conn),
                },
            }

        if output_path is not None:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(json.dumps(audit, indent=2), encoding="utf-8")
            logger.info("Audit report written to %s", output_path)
        return audit

    def _audit_duplicate_orders(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        dup_summary = _query_dicts(
            conn,
            """
            WITH dup_ids AS (
                SELECT order_id FROM raw.orders GROUP BY order_id HAVING COUNT(*) > 1
            ),
            dup_rows AS (
                SELECT o.* FROM raw.orders o JOIN dup_ids USING (order_id)
            ),
            per_id AS (
                SELECT
                    order_id,
                    COUNT(*) AS row_count,
                    COUNT(DISTINCT (restaurant_id, customer_id, city, order_ts, platform, app_version, payment_method, items_value_inr, delivery_fee_inr, discount_inr, status)) AS distinct_payloads
                FROM dup_rows
                GROUP BY order_id
            )
            SELECT
                COUNT(*) AS duplicate_order_id_groups,
                SUM(row_count) AS total_rows_in_groups,
                SUM(row_count - 1) AS extra_rows,
                SUM(CASE WHEN distinct_payloads = 1 THEN 1 ELSE 0 END) AS exact_identical_groups,
                SUM(CASE WHEN distinct_payloads > 1 THEN 1 ELSE 0 END) AS non_identical_groups
            FROM per_id
            """,
        )[0]

        non_identical_rows = _query_dicts(
            conn,
            """
            WITH dup_ids AS (
                SELECT order_id FROM raw.orders GROUP BY order_id HAVING COUNT(*) > 1
            ),
            per_id AS (
                SELECT order_id
                FROM raw.orders o
                JOIN dup_ids USING (order_id)
                GROUP BY order_id
                HAVING COUNT(DISTINCT (restaurant_id, customer_id, city, order_ts, platform, app_version, payment_method, items_value_inr, delivery_fee_inr, discount_inr, status)) > 1
            )
            SELECT o.*
            FROM raw.orders o
            JOIN per_id USING (order_id)
            ORDER BY o.order_id, o.customer_id NULLS LAST, o.city
            """,
        )

        # Group non-identical pairs and list exact differing columns
        by_id: Dict[str, List[Dict[str, Any]]] = {}
        for row in non_identical_rows:
            by_id.setdefault(row["order_id"], []).append(row)

        non_identical_details: List[Dict[str, Any]] = []
        for oid, rows in by_id.items():
            cols = list(rows[0].keys())
            diff_cols = [c for c in cols if len({r[c] for r in rows}) > 1]
            non_identical_details.append(
                {
                    "order_id": oid,
                    "differing_columns": diff_cols,
                    "rows": rows,
                }
            )

        status_breakdown = _query_dicts(
            conn,
            """
            WITH dup_ids AS (
                SELECT order_id FROM raw.orders GROUP BY order_id HAVING COUNT(*) > 1
            )
            SELECT o.status, COUNT(*) AS rows
            FROM raw.orders o JOIN dup_ids USING (order_id)
            GROUP BY o.status ORDER BY rows DESC
            """,
        )

        return {
            "summary": dup_summary,
            "status_breakdown": status_breakdown,
            "non_identical_groups": non_identical_details,
            "decision": (
                "Reconcile all 1,200 duplicate order_id groups deterministically in clean.orders "
                "(813,135 -> 811,935). Prioritize non-NULL customer_id and canonical city names, "
                "recovering 3 missing customer_ids and resolving 2 legacy-city pairs with zero "
                "conflicting financials/timestamps. Retain all 1,200 removed rows in "
                "clean.orders_rejected_duplicates for full auditability."
            ),
        }

    def _audit_missing_customer_ids(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        overall = _query_dicts(
            conn,
            """
            SELECT
                COUNT(*) AS raw_null_customer_rows,
                COUNT(DISTINCT order_id) AS distinct_order_ids,
                COUNT(DISTINCT restaurant_id) AS distinct_restaurants,
                SUM(CASE WHEN status = 'delivered' THEN 1 ELSE 0 END) AS delivered,
                SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled,
                SUM(CASE WHEN status = 'payment_failed' THEN 1 ELSE 0 END) AS payment_failed,
                ROUND(SUM(items_value_inr), 2) AS total_items_value_inr,
                ROUND(AVG(items_value_inr), 2) AS avg_items_value_inr,
                MIN(order_ts) AS min_order_ts,
                MAX(order_ts) AS max_order_ts
            FROM raw.orders
            WHERE customer_id IS NULL
            """,
        )[0]
        by_city = _query_dicts(
            conn,
            """
            SELECT city, COUNT(*) AS rows
            FROM raw.orders
            WHERE customer_id IS NULL
            GROUP BY city ORDER BY rows DESC
            """,
        )
        return {
            "summary": overall,
            "by_city": by_city,
            "decision": (
                "Recover 3 customer_ids from their populated duplicate order_id pairs "
                "(O0258968, O0657796, O0727467). Preserve the remaining 397 unique orders "
                "with customer_id = NULL and flag is_missing_customer_id = TRUE. Do NOT drop "
                "them (preserves accurate GMV and order counts) and do NOT impute synthetic IDs "
                "(prevents inflating distinct customer counts or corrupting ad attribution)."
            ),
        }

    def _audit_city_aliases(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        alias_rows = _query_dicts(
            conn,
            """
            SELECT
                o.city AS raw_city,
                r.city AS canonical_city,
                COUNT(*) AS raw_orders,
                MIN(o.order_ts) AS min_order_ts,
                MAX(o.order_ts) AS max_order_ts
            FROM raw.orders o
            JOIN raw.restaurants r ON o.restaurant_id = r.restaurant_id
            WHERE o.city IS DISTINCT FROM r.city
            GROUP BY o.city, r.city
            ORDER BY raw_orders DESC
            """,
        )
        return {
            "alias_map": CITY_ALIAS_MAP,
            "observed_mismatches": alias_rows,
            "total_raw_mismatched_rows": int(sum(r["raw_orders"] for r in alias_rows)),
            "decision": (
                "Standardize the 4 legacy city aliases across clean tables using CITY_ALIAS_MAP "
                "while retaining city_raw and city_was_standardized for lineage."
            ),
        }

    def _audit_pre_start_clicks(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        by_lead_days = _query_dicts(
            conn,
            """
            SELECT
                DATEDIFF('day', CAST(k.click_ts AS DATE), c.start_date) AS days_before_start,
                COUNT(*) AS clicks,
                COUNT(DISTINCT k.campaign_id) AS campaigns,
                ROUND(SUM(k.cost_inr), 2) AS total_cost_inr,
                MIN(k.click_ts) AS min_click_ts,
                MAX(k.click_ts) AS max_click_ts
            FROM raw.ad_clicks k
            JOIN raw.campaigns c ON k.campaign_id = c.campaign_id
            WHERE CAST(k.click_ts AS DATE) < c.start_date
            GROUP BY 1 ORDER BY 1
            """,
        )
        matching_impressions = _query_dicts(
            conn,
            """
            SELECT
                COUNT(*) AS total_pre_start_clicks,
                SUM(CASE WHEN i.campaign_id IS NOT NULL THEN 1 ELSE 0 END) AS with_matching_impression_row
            FROM raw.ad_clicks k
            JOIN raw.campaigns c ON k.campaign_id = c.campaign_id
            LEFT JOIN raw.ad_impressions i
              ON k.campaign_id = i.campaign_id AND CAST(k.click_ts AS DATE) = i.date
            WHERE CAST(k.click_ts AS DATE) < c.start_date
            """,
        )[0]
        return {
            "by_days_before_start": by_lead_days,
            "matching_impressions": matching_impressions,
            "decision": (
                "Preserve all 368 pre-campaign-start clicks in clean.ad_clicks with explicit flags "
                "(is_pre_campaign_start=TRUE, days_before_campaign_start in 1..3, is_in_campaign_window=FALSE). "
                "Because 100% (368/368) align with real ad_impressions rows and cost INR 3,560.54, they "
                "reflect pre-launch soft-serving / start_date drift rather than corrupted records. "
                "Semantic metrics should report headline totals (consistent with billed spend) while "
                "enabling strict in-window sensitivity filtering."
            ),
        }

    def _audit_pre_start_impressions(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        by_lead_days = _query_dicts(
            conn,
            """
            SELECT
                DATEDIFF('day', i.date, c.start_date) AS days_before_start,
                COUNT(*) AS impression_rows,
                COUNT(DISTINCT i.campaign_id) AS campaigns,
                SUM(i.impressions) AS impressions,
                SUM(i.viewable_impressions) AS viewable_impressions
            FROM raw.ad_impressions i
            JOIN raw.campaigns c ON i.campaign_id = c.campaign_id
            WHERE i.date < c.start_date
            GROUP BY 1 ORDER BY 1
            """,
        )
        return {
            "by_days_before_start": by_lead_days,
            "decision": (
                "Preserve all 271 pre-campaign-start impression rows in clean.ad_impressions with "
                "is_pre_campaign_start=TRUE and is_in_campaign_window=FALSE. They match the exact "
                "1-3 day warm-up pattern observed in ad_clicks (15,400 impressions, 10,010 viewable)."
            ),
        }

    def _audit_rollout_timing(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        city_rollout = _query_dicts(
            conn,
            """
            SELECT
                r.city,
                COUNT(*) AS campaigns,
                MIN(c.start_date) AS min_start_date,
                MAX(c.start_date) AS max_start_date,
                MIN(c.end_date) AS min_end_date,
                MAX(c.end_date) AS max_end_date
            FROM raw.campaigns c
            JOIN raw.restaurants r ON c.restaurant_id = r.restaurant_id
            GROUP BY r.city
            ORDER BY min_start_date, r.city
            """,
        )
        wave1_sql = ", ".join(f"'{c}'" for c in WAVE_1_CITIES)
        pre_wave_clicks = _query_dicts(
            conn,
            f"""
            SELECT
                r.city,
                COUNT(*) AS pre_wave_clicks,
                MIN(k.click_ts) AS min_click_ts,
                MAX(k.click_ts) AS max_click_ts
            FROM raw.ad_clicks k
            JOIN raw.restaurants r ON k.restaurant_id = r.restaurant_id
            WHERE (r.city IN ({wave1_sql}) AND CAST(k.click_ts AS DATE) < DATE '{WAVE_1_LAUNCH_DATE}')
               OR (r.city NOT IN ({wave1_sql}) AND CAST(k.click_ts AS DATE) < DATE '{WAVE_2_LAUNCH_DATE}')
            GROUP BY r.city
            ORDER BY r.city
            """,
        )
        return {
            "wave_1_cities": list(WAVE_1_CITIES),
            "wave_1_launch_date": WAVE_1_LAUNCH_DATE,
            "wave_2_launch_date": WAVE_2_LAUNCH_DATE,
            "city_campaign_windows": city_rollout,
            "pre_wave_clicks_by_city": pre_wave_clicks,
            "decision": (
                "All 411 campaigns start on or after their city wave launch date. Pre-wave clicks "
                "(36 total: 6 in Wave 1 before 2026-06-01, 30 in Wave 2 before 2026-07-27) are a subset "
                "of the 368 pre-campaign-start clicks and are flagged via is_pre_city_wave_launch."
            ),
        }

    def _audit_kolkata_week21_anomaly(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        weekly = _query_dicts(
            conn,
            """
            SELECT
                CAST(FLOOR(DATEDIFF('day', DATE '2026-04-06', CAST(order_ts AS DATE)) / 7.0) AS INTEGER) + 1 AS dataset_week,
                STRFTIME(CAST(order_ts AS DATE), '%G-W%V') AS iso_week,
                MIN(CAST(order_ts AS DATE)) AS week_start,
                MAX(CAST(order_ts AS DATE)) AS week_end,
                COUNT(*) AS raw_orders,
                SUM(CASE WHEN status = 'delivered' THEN 1 ELSE 0 END) AS delivered,
                SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled,
                SUM(CASE WHEN status = 'payment_failed' THEN 1 ELSE 0 END) AS payment_failed,
                ROUND(100.0 * SUM(CASE WHEN status = 'payment_failed' THEN 1 ELSE 0 END) / COUNT(*), 2) AS payment_fail_pct,
                ROUND(SUM(CASE WHEN status = 'delivered' THEN items_value_inr ELSE 0 END), 2) AS delivered_items_gmv
            FROM raw.orders
            WHERE city IN ('Kolkata', 'Calcutta')
              AND CAST(order_ts AS DATE) BETWEEN DATE '2026-08-10' AND DATE '2026-09-13'
            GROUP BY 1, 2
            ORDER BY 1, 2
            """,
        )
        v740_by_payment = _query_dicts(
            conn,
            """
            SELECT
                payment_method,
                COUNT(*) AS total_orders,
                SUM(CASE WHEN status = 'payment_failed' THEN 1 ELSE 0 END) AS payment_failed,
                ROUND(100.0 * SUM(CASE WHEN status = 'payment_failed' THEN 1 ELSE 0 END) / COUNT(*), 2) AS fail_pct
            FROM raw.orders
            WHERE app_version = '7.4.0'
            GROUP BY payment_method
            ORDER BY fail_pct DESC
            """,
        )
        daily_versions = _query_dicts(
            conn,
            """
            SELECT
                CAST(order_ts AS DATE) AS date,
                app_version,
                COUNT(*) AS raw_orders,
                SUM(CASE WHEN status = 'payment_failed' THEN 1 ELSE 0 END) AS payment_failed,
                ROUND(100.0 * SUM(CASE WHEN status = 'payment_failed' THEN 1 ELSE 0 END) / COUNT(*), 2) AS fail_pct
            FROM raw.orders
            WHERE city IN ('Kolkata', 'Calcutta')
              AND platform = 'android'
              AND CAST(order_ts AS DATE) BETWEEN DATE '2026-08-23' AND DATE '2026-08-31'
            GROUP BY 1, 2
            ORDER BY 1, 2
            """,
        )
        sessions_v74x = _query_dicts(
            conn,
            """
            SELECT city, date, platform, app_version, sessions
            FROM raw.sessions
            WHERE app_version IN ('7.4.0', '7.4.1')
            ORDER BY date, app_version
            """,
        )
        return {
            "note_week_numbering": (
                "Dataset week 21 runs 2026-08-24 to 2026-08-30 (ISO week 2026-W35). "
                "Always state the week numbering convention explicitly."
            ),
            "kolkata_weeks_19_to_23": weekly,
            "v740_payment_method_failure_rates": v740_by_payment,
            "kolkata_android_daily_2026_08_23_to_31": daily_versions,
            "sessions_v740_and_v741": sessions_v74x,
            "decision": (
                "Preserve all orders and sessions during the incident (these are real failed "
                "checkout attempts, not ETL corruption) and flag them with "
                "is_kolkata_v740_incident=TRUE. Exclude or control for Kolkata 2026-08-24..2026-08-29 "
                "as a known operational confounder in subsequent causal inference (DiD) analyses."
            ),
        }

    def _audit_duplicate_click_burst(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        rows = _query_dicts(
            conn,
            """
            WITH d AS (
                SELECT restaurant_id, customer_id, click_ts, campaign_id
                FROM raw.ad_clicks
                GROUP BY 1, 2, 3, 4
                HAVING COUNT(*) > 1
            )
            SELECT k.*
            FROM raw.ad_clicks k
            JOIN d USING (restaurant_id, customer_id, click_ts, campaign_id)
            ORDER BY k.click_id
            """,
        )
        return {
            "pair_count": len(rows) // 2,
            "rows": rows,
            "decision": (
                "Both rows have distinct click_ids and distinct cost_inr (12.46 vs 12.73 INR), "
                "consistent with two rapid taps within the same minute timestamp resolution. "
                "Preserve both and flag with is_potential_duplicate_burst=TRUE."
            ),
        }
