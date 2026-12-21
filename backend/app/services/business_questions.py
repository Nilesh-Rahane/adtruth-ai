"""Independent computation and documentation of all 15 business questions from questions.md."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

import duckdb

from app.db.duckdb_manager import DuckDBManager

logger = logging.getLogger(__name__)


def _query_records(conn: duckdb.DuckDBPyConnection, sql: str) -> List[Dict[str, Any]]:
    df = conn.execute(sql).fetchdf()
    if df.empty:
        return []
    return json.loads(df.to_json(orient="records", date_format="iso"))


class BusinessQuestionsService:
    """Computes all 15 questions directly against DuckDB `clean.*` tables."""

    def __init__(self, db_manager: DuckDBManager) -> None:
        self.db_manager = db_manager

    def answer_all(self) -> Dict[str, Any]:
        logger.info("Computing all 15 business questions against clean schema")
        with self.db_manager.connect(read_only=True) as conn:
            answers = [
                self._q1_total_gmv(conn),
                self._q2_boost_restaurants(conn),
                self._q3_overall_ctr(conn),
                self._q4_click_conversion_rate(conn),
                self._q5_total_ad_spend(conn),
                self._q6_sales_roas(conn),
                self._q7_highest_ctr_city(conn),
                self._q8_best_converting_cuisine(conn),
                self._q9_post_launch_aov(conn),
                self._q10_kolkata_lowest_gmv_week(conn),
                self._q11_cancellation_and_payment_failure(conn),
                self._q12_top_spending_restaurant(conn),
                self._q13_top_10pct_advertiser_spend_share(conn),
                self._q14_all_india_week21_vs_week20(conn),
                self._q15_distinct_click_and_order_customers(conn),
            ]
        return {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_schema": "clean",
            "period": "2026-04-06 to 2026-10-04 (26 complete ISO weeks, IST)",
            "question_count": len(answers),
            "questions": answers,
        }

    def _q1_total_gmv(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            SELECT
                ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered), 2) AS gmv_delivered_items_inr,
                ROUND(SUM(gross_order_value_inr) FILTER (WHERE is_delivered), 2) AS gmv_delivered_incl_delivery_inr,
                ROUND(SUM(net_items_value_inr) FILTER (WHERE is_delivered), 2) AS gmv_delivered_net_after_discount_inr,
                ROUND(SUM(items_value_inr), 2) AS gmv_all_attempts_items_inr,
                COUNT(*) FILTER (WHERE is_delivered) AS delivered_orders,
                COUNT(*) AS total_unique_orders
            FROM clean.orders
        """
        row = _query_records(conn, sql)[0]
        return {
            "id": 1,
            "question": "What was total GMV over the six months?",
            "metric_key": "gmv",
            "answer": f"INR {row['gmv_delivered_items_inr']:,.2f}",
            "value": row["gmv_delivered_items_inr"],
            "unit": "INR",
            "details": row,
            "filters": "clean.orders deduplicated on order_id; is_delivered = TRUE; items_value_inr (pre-discount food value).",
            "caveat": "Excludes cancelled (32,060) and payment_failed (12,900) attempts, excludes delivery fees (INR 12.59M), and does not deduct discounts (INR 14.67M). See details for alternative bases.",
            "sql": sql.strip(),
        }

    def _q2_boost_restaurants(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            SELECT
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.campaigns) AS restaurants_with_campaign,
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.ad_clicks) AS restaurants_with_clicks,
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.ad_impressions) AS restaurants_with_impressions,
                (SELECT COUNT(*) FROM clean.restaurants) AS total_restaurants,
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.campaigns WHERE objective = 'orders') AS objective_orders,
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.campaigns WHERE objective = 'visibility') AS objective_visibility
        """
        row = _query_records(conn, sql)[0]
        share = row["restaurants_with_campaign"] / row["total_restaurants"]
        return {
            "id": 2,
            "question": "How many restaurants ran Boost at least once?",
            "metric_key": "boost_restaurant_count",
            "answer": f"{row['restaurants_with_campaign']} of {row['total_restaurants']} restaurants ({share*100:.2f}%)",
            "value": row["restaurants_with_campaign"],
            "unit": "restaurants",
            "details": {**row, "share_of_all_restaurants": round(share, 6)},
            "filters": "Distinct restaurant_id in clean.campaigns (1:1 match with clean.ad_clicks and clean.ad_impressions).",
            "caveat": "All 411 restaurants ran exactly 1 campaign each (317 orders objective, 94 visibility objective).",
            "sql": sql.strip(),
        }

    def _q3_overall_ctr(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            SELECT
                (SELECT COUNT(*) FROM clean.ad_clicks) AS total_clicks,
                (SELECT SUM(viewable_impressions) FROM clean.ad_impressions) AS viewable_impressions,
                (SELECT SUM(impressions) FROM clean.ad_impressions) AS served_impressions,
                CAST((SELECT COUNT(*) FROM clean.ad_clicks) AS DOUBLE) /
                    NULLIF((SELECT SUM(viewable_impressions) FROM clean.ad_impressions), 0) AS ctr_viewable,
                CAST((SELECT COUNT(*) FROM clean.ad_clicks) AS DOUBLE) /
                    NULLIF((SELECT SUM(impressions) FROM clean.ad_impressions), 0) AS ctr_served,
                CAST((SELECT COUNT(*) FROM clean.ad_clicks WHERE is_in_campaign_window) AS DOUBLE) /
                    NULLIF((SELECT SUM(viewable_impressions) FROM clean.ad_impressions WHERE is_in_campaign_window), 0) AS ctr_viewable_in_window
        """
        row = _query_records(conn, sql)[0]
        return {
            "id": 3,
            "question": "What is the overall CTR of Boost?",
            "metric_key": "ctr",
            "answer": f"{row['ctr_viewable']*100:.4f}% (viewable impressions) | {row['ctr_served']*100:.4f}% (served impressions)",
            "value": round(row["ctr_viewable"], 6),
            "unit": "ratio",
            "details": row,
            "filters": "Canonical CTR = total clicks / SUM(viewable_impressions) across clean.ad_clicks and clean.ad_impressions.",
            "caveat": "Served-impressions CTR is ~35% lower because only 65.1% of served impressions were viewable. Pre-campaign-start rows barely move CTR (0.0001 pp).",
            "sql": sql.strip(),
        }

    def _q4_click_conversion_rate(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            WITH last_click_24h AS (
                SELECT
                    o.order_id,
                    k.click_id,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id
                 AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts
                 AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            any_touch_24h AS (
                SELECT COUNT(DISTINCT k.click_id) AS any_touch_clicks_24h
                FROM clean.ad_clicks k
                JOIN clean.orders o
                  ON o.customer_id = k.customer_id
                 AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts
                 AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            any_touch_1h AS (
                SELECT COUNT(DISTINCT k.click_id) AS any_touch_clicks_1h
                FROM clean.ad_clicks k
                JOIN clean.orders o
                  ON o.customer_id = k.customer_id
                 AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts
                 AND o.order_ts <= k.click_ts + INTERVAL 1 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            )
            SELECT
                (SELECT COUNT(*) FROM clean.ad_clicks) AS total_clicks,
                (SELECT COUNT(DISTINCT click_id) FROM last_click_24h WHERE rn = 1) AS winning_last_clicks_24h,
                (SELECT COUNT(*) FROM last_click_24h WHERE rn = 1) AS attributed_orders_24h,
                (SELECT any_touch_clicks_24h FROM any_touch_24h) AS any_touch_clicks_24h,
                (SELECT any_touch_clicks_1h FROM any_touch_1h) AS any_touch_clicks_1h,
                CAST((SELECT COUNT(DISTINCT click_id) FROM last_click_24h WHERE rn = 1) AS DOUBLE) /
                    (SELECT COUNT(*) FROM clean.ad_clicks) AS conv_rate_last_click_24h,
                CAST((SELECT any_touch_clicks_24h FROM any_touch_24h) AS DOUBLE) /
                    (SELECT COUNT(*) FROM clean.ad_clicks) AS conv_rate_any_touch_24h,
                CAST((SELECT any_touch_clicks_1h FROM any_touch_1h) AS DOUBLE) /
                    (SELECT COUNT(*) FROM clean.ad_clicks) AS conv_rate_any_touch_1h
        """
        row = _query_records(conn, sql)[0]
        return {
            "id": 4,
            "question": "What share of Boost clicks led to an order?",
            "metric_key": "click_conversion_rate",
            "answer": f"{row['conv_rate_last_click_24h']*100:.4f}% (24h last-click winning clicks; {row['conv_rate_any_touch_24h']*100:.2f}% any-touch 24h)",
            "value": round(row["conv_rate_last_click_24h"], 6),
            "unit": "ratio",
            "details": row,
            "filters": "Delivered orders matched to same (customer_id, restaurant_id) click within 0..24h (last-click tie-break).",
            "caveat": "Observational correlation only — includes loyal/repeat buyers who would have ordered organically. Excludes 397 orders with NULL customer_id.",
            "sql": sql.strip(),
        }

    def _q5_total_ad_spend(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            SELECT
                ROUND(SUM(cost_inr), 2) AS total_ad_spend_inr,
                ROUND(SUM(cost_inr) FILTER (WHERE is_in_campaign_window), 2) AS in_window_ad_spend_inr,
                ROUND(SUM(cost_inr) FILTER (WHERE is_pre_campaign_start), 2) AS pre_start_ad_spend_inr,
                COUNT(*) AS total_clicks,
                ROUND(AVG(cost_inr), 4) AS avg_cpc_inr
            FROM clean.ad_clicks
        """
        row = _query_records(conn, sql)[0]
        return {
            "id": 5,
            "question": "What was total ad spend?",
            "metric_key": "ad_spend",
            "answer": f"INR {row['total_ad_spend_inr']:,.2f}",
            "value": row["total_ad_spend_inr"],
            "unit": "INR",
            "details": row,
            "filters": "SUM(cost_inr) across all 804,876 rows in clean.ad_clicks.",
            "caveat": "Includes INR 3,560.54 (0.046%) from 368 pre-campaign-start clicks that align with real impressions.",
            "sql": sql.strip(),
        }

    def _q6_sales_roas(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            WITH spend AS (
                SELECT SUM(cost_inr) AS total_spend FROM clean.ad_clicks
            ),
            lc_24h AS (
                SELECT o.order_id, o.items_value_inr, o.gross_order_value_inr, o.net_items_value_inr,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            lc_7d AS (
                SELECT o.order_id, o.items_value_inr,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 7 DAY
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            lc_1h AS (
                SELECT o.order_id, o.items_value_inr,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 1 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            )
            SELECT
                ROUND((SELECT total_spend FROM spend), 2) AS total_ad_spend_inr,
                ROUND((SELECT SUM(items_value_inr) FROM lc_24h WHERE rn = 1), 2) AS attributed_gmv_24h_inr,
                (SELECT SUM(items_value_inr) FROM lc_24h WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_24h_items_value,
                (SELECT SUM(gross_order_value_inr) FROM lc_24h WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_24h_gross_value,
                (SELECT SUM(net_items_value_inr) FROM lc_24h WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_24h_net_value,
                (SELECT SUM(items_value_inr) FROM lc_1h WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_1h_items_value,
                (SELECT SUM(items_value_inr) FROM lc_7d WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_7d_items_value
        """
        row = _query_records(conn, sql)[0]
        return {
            "id": 6,
            "question": "What is the ROAS of Boost the way sales measures it?",
            "metric_key": "click_attributed_roas",
            "answer": f"{row['roas_24h_items_value']:.2f}x (24h last-click delivered items_value_inr)",
            "value": round(row["roas_24h_items_value"], 4),
            "unit": "x",
            "details": row,
            "filters": "Last-click 24h window, same customer & restaurant, delivered orders, items_value_inr / total ad_spend.",
            "caveat": "Matches sales' ~3x claim, but observational click attribution severely overstates true incrementality due to organic/repeat self-selection. See /api/v1/analytics/incrementality for causal DiD estimates.",
            "sql": sql.strip(),
        }

    def _q7_highest_ctr_city(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            WITH clicks AS (
                SELECT city, COUNT(*) AS clicks FROM clean.ad_clicks GROUP BY city
            ),
            impr AS (
                SELECT city, SUM(impressions) AS served_impressions, SUM(viewable_impressions) AS viewable_impressions
                FROM clean.ad_impressions GROUP BY city
            )
            SELECT
                c.city,
                c.clicks,
                i.viewable_impressions,
                i.served_impressions,
                CAST(c.clicks AS DOUBLE) / NULLIF(i.viewable_impressions, 0) AS ctr_viewable,
                CAST(c.clicks AS DOUBLE) / NULLIF(i.served_impressions, 0) AS ctr_served
            FROM clicks c
            JOIN impr i ON c.city = i.city
            ORDER BY ctr_viewable DESC
        """
        rows = _query_records(conn, sql)
        top = rows[0]
        top_served = max(rows, key=lambda r: r["ctr_served"])
        return {
            "id": 7,
            "question": "Which city has the highest CTR?",
            "metric_key": "ctr_by_city",
            "answer": f"{top['city']} ({top['ctr_viewable']*100:.4f}% viewable CTR; served CTR leader: {top_served['city']} at {top_served['ctr_served']*100:.4f}%)",
            "value": top["city"],
            "unit": "city",
            "details": {"top_city": top, "all_cities": rows},
            "filters": "Aggregated from clean.ad_clicks and clean.ad_impressions joined via canonical restaurant city.",
            "caveat": "Differences across cities are relatively narrow — report both viewable and served CTR rankings.",
            "sql": sql.strip(),
        }

    def _q8_best_converting_cuisine(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            WITH clicks_by_cuisine AS (
                SELECT cuisine, COUNT(*) AS total_clicks
                FROM clean.ad_clicks GROUP BY cuisine
            ),
            matched AS (
                SELECT o.order_id, k.click_id, k.cuisine,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            conv_by_cuisine AS (
                SELECT cuisine, COUNT(DISTINCT click_id) AS winning_clicks, COUNT(*) AS attributed_orders
                FROM matched WHERE rn = 1 GROUP BY cuisine
            )
            SELECT
                c.cuisine,
                c.total_clicks,
                COALESCE(v.winning_clicks, 0) AS winning_clicks,
                COALESCE(v.attributed_orders, 0) AS attributed_orders,
                CAST(COALESCE(v.winning_clicks, 0) AS DOUBLE) / NULLIF(c.total_clicks, 0) AS click_conversion_rate
            FROM clicks_by_cuisine c
            LEFT JOIN conv_by_cuisine v ON c.cuisine = v.cuisine
            ORDER BY click_conversion_rate DESC
        """
        rows = _query_records(conn, sql)
        top = rows[0]
        return {
            "id": 8,
            "question": "Which cuisine converts clicks to orders best?",
            "metric_key": "conversion_by_cuisine",
            "answer": f"{top['cuisine']} ({top['click_conversion_rate']*100:.4f}% 24h last-click conversion)",
            "value": top["cuisine"],
            "unit": "cuisine",
            "details": {"top_cuisine": top, "all_cuisines": rows},
            "filters": "24h last-click attribution, delivered orders, clean.ad_clicks enriched with restaurant cuisine.",
            "caveat": "Conversion rate reflects observational repeat/purchase propensity and cuisine price point, not causal ad lift.",
            "sql": sql.strip(),
        }

    def _q9_post_launch_aov(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            WITH tagged AS (
                SELECT
                    o.order_id,
                    o.items_value_inr,
                    o.order_date,
                    r.wave_launch_date,
                    (c.campaign_id IS NOT NULL) AS ever_treated
                FROM clean.orders o
                JOIN clean.restaurants r ON o.restaurant_id = r.restaurant_id
                LEFT JOIN clean.campaigns c ON o.restaurant_id = c.restaurant_id
                WHERE o.is_delivered
            )
            SELECT
                CASE WHEN order_date < wave_launch_date THEN 'pre_wave_launch' ELSE 'post_wave_launch' END AS period,
                ever_treated,
                COUNT(*) AS delivered_orders,
                ROUND(AVG(items_value_inr), 2) AS avg_order_value_inr,
                ROUND(STDDEV(items_value_inr), 2) AS sd_order_value_inr
            FROM tagged
            GROUP BY 1, 2
            ORDER BY 1, 2
        """
        rows = _query_records(conn, sql)
        lookup = {(r["period"], r["ever_treated"]): r for r in rows}
        post_diff = (
            lookup[("post_wave_launch", True)]["avg_order_value_inr"]
            - lookup[("post_wave_launch", False)]["avg_order_value_inr"]
        )
        pre_diff = (
            lookup[("pre_wave_launch", True)]["avg_order_value_inr"]
            - lookup[("pre_wave_launch", False)]["avg_order_value_inr"]
        )
        did_aov = post_diff - pre_diff
        return {
            "id": 9,
            "question": "After launch, is the average order value different at restaurants that ran Boost?",
            "metric_key": "average_order_value_comparison",
            "answer": (
                f"Post-launch Boost AOV = INR {lookup[('post_wave_launch', True)]['avg_order_value_inr']:.2f} vs "
                f"Non-Boost = INR {lookup[('post_wave_launch', False)]['avg_order_value_inr']:.2f} "
                f"(raw diff = INR {post_diff:+.2f}; pre-launch baseline diff = INR {pre_diff:+.2f}; naive DiD = INR {did_aov:+.2f})"
            ),
            "value": round(post_diff, 2),
            "unit": "INR",
            "details": {
                "groups": rows,
                "pre_launch_diff_inr": round(pre_diff, 2),
                "post_launch_diff_inr": round(post_diff, 2),
                "naive_did_aov_inr": round(did_aov, 2),
            },
            "filters": "clean.orders (is_delivered = TRUE), split by city wave launch date (2026-06-01 Wave 1, 2026-07-27 Wave 2).",
            "caveat": "Most of the post-launch AOV difference already existed pre-launch (restaurant selection mix). Do not attribute raw AOV gap to Boost.",
            "sql": sql.strip(),
        }

    def _q10_kolkata_lowest_gmv_week(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            WITH wk AS (
                SELECT
                    dataset_week,
                    iso_week,
                    MIN(order_date) AS week_start,
                    MAX(order_date) AS week_end,
                    COUNT(*) AS total_attempts,
                    COUNT(*) FILTER (WHERE is_delivered) AS delivered_orders,
                    COUNT(*) FILTER (WHERE is_payment_failed) AS payment_failed_orders,
                    ROUND(100.0 * COUNT(*) FILTER (WHERE is_payment_failed) / COUNT(*), 2) AS payment_fail_pct,
                    ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered), 2) AS delivered_gmv_inr
                FROM clean.orders
                WHERE city = 'Kolkata'
                GROUP BY dataset_week, iso_week
            ),
            with_prev AS (
                SELECT *,
                    LAG(delivered_gmv_inr) OVER (ORDER BY dataset_week) AS prev_week_gmv_inr,
                    ROUND(delivered_gmv_inr - LAG(delivered_gmv_inr) OVER (ORDER BY dataset_week), 2) AS wow_diff_inr,
                    ROUND(100.0 * (delivered_gmv_inr - LAG(delivered_gmv_inr) OVER (ORDER BY dataset_week)) /
                        NULLIF(LAG(delivered_gmv_inr) OVER (ORDER BY dataset_week), 0), 2) AS wow_pct_change
                FROM wk
            )
            SELECT * FROM with_prev ORDER BY delivered_gmv_inr ASC LIMIT 5
        """
        rows = _query_records(conn, sql)
        low = rows[0]
        return {
            "id": 10,
            "question": "Which week had the lowest GMV in Kolkata, and by how much did it fall?",
            "metric_key": "kolkata_lowest_gmv_week",
            "answer": (
                f"Dataset Week {low['dataset_week']} ({low['iso_week']}, {low['week_start']} to {low['week_end']}): "
                f"INR {low['delivered_gmv_inr']:,.2f} — fell INR {abs(low['wow_diff_inr']):,.2f} ({low['wow_pct_change']:.2f}%) vs Week {low['dataset_week']-1}"
            ),
            "value": low["delivered_gmv_inr"],
            "unit": "INR",
            "details": {"lowest_week": low, "bottom_5_weeks": rows},
            "filters": "clean.orders WHERE city = 'Kolkata' (includes 100 standardized Calcutta rows) AND is_delivered = TRUE.",
            "caveat": "Driven by the Kolkata-only Android 7.4.0 UPI payment failure outage (2026-08-24..2026-08-29; 64.47% UPI failure rate), NOT by Boost ads.",
            "sql": sql.strip(),
        }

    def _q11_cancellation_and_payment_failure(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            SELECT
                COUNT(*) AS total_unique_attempts,
                COUNT(*) FILTER (WHERE is_delivered) AS delivered,
                COUNT(*) FILTER (WHERE is_cancelled) AS cancelled,
                COUNT(*) FILTER (WHERE is_payment_failed) AS payment_failed,
                CAST(COUNT(*) FILTER (WHERE is_cancelled) AS DOUBLE) / COUNT(*) AS cancellation_rate,
                CAST(COUNT(*) FILTER (WHERE is_payment_failed) AS DOUBLE) / COUNT(*) AS payment_failure_rate,
                CAST(COUNT(*) FILTER (WHERE is_payment_failed AND NOT is_kolkata_v740_incident) AS DOUBLE) /
                    NULLIF(COUNT(*) FILTER (WHERE NOT is_kolkata_v740_incident), 0) AS payment_failure_rate_excl_kolkata_v740
            FROM clean.orders
        """
        row = _query_records(conn, sql)[0]
        return {
            "id": 11,
            "question": "What share of orders were cancelled, and what share failed at payment?",
            "metric_key": "cancellation_and_payment_failure_rates",
            "answer": (
                f"Cancelled: {row['cancellation_rate']*100:.4f}% ({row['cancelled']:,}); "
                f"Payment failed: {row['payment_failure_rate']*100:.4f}% ({row['payment_failed']:,}) "
                f"[{row['payment_failure_rate_excl_kolkata_v740']*100:.4f}% excl. Kolkata v7.4.0]"
            ),
            "value": {
                "cancellation_rate": round(row["cancellation_rate"], 6),
                "payment_failure_rate": round(row["payment_failure_rate"], 6),
            },
            "unit": "ratio",
            "details": row,
            "filters": "All 811,935 deduplicated order attempts in clean.orders.",
            "caveat": "Payment failure rate includes 618 failures during Kolkata Android 7.4.0 UPI outage.",
            "sql": sql.strip(),
        }

    def _q12_top_spending_restaurant(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            SELECT
                k.restaurant_id,
                r.name,
                r.city,
                r.cuisine,
                r.rating,
                COUNT(*) AS clicks,
                ROUND(SUM(k.cost_inr), 2) AS total_spend_inr
            FROM clean.ad_clicks k
            JOIN clean.restaurants r ON k.restaurant_id = r.restaurant_id
            GROUP BY 1, 2, 3, 4, 5
            ORDER BY total_spend_inr DESC
            LIMIT 5
        """
        rows = _query_records(conn, sql)
        top = rows[0]
        return {
            "id": 12,
            "question": "Which restaurant spent the most on Boost, and how much?",
            "metric_key": "top_spending_restaurant",
            "answer": f"{top['restaurant_id']} — {top['name']} ({top['city']}, {top['cuisine']}): INR {top['total_spend_inr']:,.2f}",
            "value": top["total_spend_inr"],
            "unit": "INR",
            "details": {"top_restaurant": top, "top_5": rows},
            "filters": "SUM(cost_inr) grouped by restaurant_id across clean.ad_clicks.",
            "caveat": "Reflects full 6-month recorded click spend including any pre-start clicks.",
            "sql": sql.strip(),
        }

    def _q13_top_10pct_advertiser_spend_share(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            WITH rest_spend AS (
                SELECT restaurant_id, SUM(cost_inr) AS spend_inr
                FROM clean.ad_clicks
                GROUP BY restaurant_id
            ),
            ranked AS (
                SELECT
                    restaurant_id,
                    spend_inr,
                    ROW_NUMBER() OVER (ORDER BY spend_inr DESC, restaurant_id ASC) AS rn,
                    COUNT(*) OVER () AS n_advertisers,
                    SUM(spend_inr) OVER () AS total_spend
                FROM rest_spend
            )
            SELECT
                MAX(n_advertisers) AS total_advertisers,
                CAST(CEIL(MAX(n_advertisers) * 0.10) AS INTEGER) AS top_10pct_count_ceil,
                CAST(FLOOR(MAX(n_advertisers) * 0.10) AS INTEGER) AS top_10pct_count_floor,
                ROUND(SUM(spend_inr) FILTER (WHERE rn <= CEIL(n_advertisers * 0.10)), 2) AS top_10pct_spend_ceil_inr,
                ROUND(MAX(total_spend), 2) AS total_spend_inr,
                SUM(spend_inr) FILTER (WHERE rn <= CEIL(n_advertisers * 0.10)) / MAX(total_spend) AS share_ceil_42,
                SUM(spend_inr) FILTER (WHERE rn <= FLOOR(n_advertisers * 0.10)) / MAX(total_spend) AS share_floor_41
            FROM ranked
        """
        row = _query_records(conn, sql)[0]
        return {
            "id": 13,
            "question": "What share of all ad spend comes from the top 10% of advertisers?",
            "metric_key": "top_10pct_spend_share",
            "answer": f"{row['share_ceil_42']*100:.2f}% (top 42 of 411; {row['share_floor_41']*100:.2f}% using floor=41)",
            "value": round(row["share_ceil_42"], 6),
            "unit": "ratio",
            "details": row,
            "filters": "Ranked by total Boost ad spend across 411 distinct advertising restaurants.",
            "caveat": "Because 10% of 411 = 41.1, both CEIL (42) and FLOOR (41) shares are reported for transparency.",
            "sql": sql.strip(),
        }

    def _q14_all_india_week21_vs_week20(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            WITH wk AS (
                SELECT
                    dataset_week,
                    iso_week,
                    MIN(order_date) AS week_start,
                    MAX(order_date) AS week_end,
                    COUNT(*) AS total_attempts,
                    COUNT(*) FILTER (WHERE is_delivered) AS delivered_orders,
                    COUNT(*) FILTER (WHERE is_payment_failed) AS payment_failed_orders,
                    ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered), 2) AS delivered_gmv_inr,
                    ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered AND city != 'Kolkata'), 2) AS delivered_gmv_excl_kolkata_inr
                FROM clean.orders
                WHERE dataset_week IN (20, 21)
                GROUP BY dataset_week, iso_week
                ORDER BY dataset_week
            )
            SELECT * FROM wk
        """
        rows = _query_records(conn, sql)
        w20, w21 = rows[0], rows[1]
        diff = w21["delivered_gmv_inr"] - w20["delivered_gmv_inr"]
        pct = (diff / w20["delivered_gmv_inr"]) * 100
        diff_ex = w21["delivered_gmv_excl_kolkata_inr"] - w20["delivered_gmv_excl_kolkata_inr"]
        pct_ex = (diff_ex / w20["delivered_gmv_excl_kolkata_inr"]) * 100
        return {
            "id": 14,
            "question": "How did all-India GMV change in week 21 compared with week 20?",
            "metric_key": "all_india_week21_vs_week20_gmv",
            "answer": (
                f"INR {diff:+,.2f} ({pct:+.2f}%) all-India delivered GMV "
                f"[INR {w20['delivered_gmv_inr']:,.2f} → INR {w21['delivered_gmv_inr']:,.2f}]; "
                f"excl. Kolkata: INR {diff_ex:+,.2f} ({pct_ex:+.2f}%)"
            ),
            "value": round(diff, 2),
            "unit": "INR",
            "details": {
                "week_20": w20,
                "week_21": w21,
                "diff_inr": round(diff, 2),
                "pct_change": round(pct, 4),
                "diff_excl_kolkata_inr": round(diff_ex, 2),
                "pct_change_excl_kolkata": round(pct_ex, 4),
                "week_numbering_note": "Dataset weeks 20 (2026-W34: Aug 17-23) and 21 (2026-W35: Aug 24-30).",
            },
            "filters": "clean.orders (is_delivered = TRUE) for dataset_week 20 and 21.",
            "caveat": "All-India drop is heavily masked/driven by the Kolkata Android 7.4.0 UPI outage in week 21 (INR -396,176 in Kolkata alone) while the rest of India actually grew slightly.",
            "sql": sql.strip(),
        }

    def _q15_distinct_click_and_order_customers(self, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
        sql = """
            SELECT
                (
                    SELECT COUNT(DISTINCT o.customer_id)
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                     AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                    WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
                ) AS distinct_customers_24h_delivered,
                (
                    SELECT COUNT(DISTINCT o.customer_id)
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                     AND o.order_ts <= k.click_ts + INTERVAL 7 DAY
                    WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
                ) AS distinct_customers_7d_delivered,
                (
                    SELECT COUNT(DISTINCT o.customer_id)
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                    WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
                ) AS distinct_customers_any_time_after_delivered,
                (
                    SELECT COUNT(DISTINCT o.customer_id)
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                    WHERE o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
                ) AS distinct_customers_any_time_all_statuses
        """
        row = _query_records(conn, sql)[0]
        return {
            "id": 15,
            "question": "How many distinct customers clicked an ad and then ordered from that restaurant?",
            "metric_key": "distinct_converting_customers",
            "answer": (
                f"{row['distinct_customers_24h_delivered']:,} customers (24h window, delivered); "
                f"{row['distinct_customers_any_time_after_delivered']:,} (any time after click, delivered)"
            ),
            "value": row["distinct_customers_24h_delivered"],
            "unit": "customers",
            "details": row,
            "filters": "Distinct non-NULL customer_id matching same restaurant_id with order_ts >= click_ts.",
            "caveat": "Headline uses 24h delivered window consistent with semantic layer; wider windows increase overlap with organic repeat orders.",
            "sql": sql.strip(),
        }
