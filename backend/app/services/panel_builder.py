"""Reproducible restaurant-week analytical panel builder in DuckDB (`analytics` schema)."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Any, Dict

from app.db.duckdb_manager import DuckDBManager

logger = logging.getLogger(__name__)


@dataclass
class PanelSummary:
    """Completeness and treatment-balance diagnostics for the restaurant-week panel."""

    table_name: str
    total_rows: int
    expected_rows: int
    is_balanced: bool
    distinct_restaurants: int
    distinct_weeks: int
    treated_restaurants: int
    never_treated_restaurants: int
    active_campaign_weeks: int
    post_start_itt_weeks: int
    post_end_inactive_weeks: int
    kolkata_v740_city_weeks: int
    missing_values_per_column: Dict[str, int]
    cohort_sizes: Dict[str, int]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class RestaurantWeekPanelBuilder:
    """Builds `analytics.restaurant_week_panel` from `clean.*` tables."""

    TABLE_NAME = "analytics.restaurant_week_panel"

    def __init__(self, db_manager: DuckDBManager) -> None:
        self.db_manager = db_manager

    def build(self) -> PanelSummary:
        """Materialize a balanced 1,080 × 26 restaurant-week panel inside DuckDB."""
        logger.info("Building %s from clean schema", self.TABLE_NAME)
        with self.db_manager.connect(read_only=False) as conn:
            conn.execute("CREATE SCHEMA IF NOT EXISTS analytics")
            conn.execute(
                f"""
                CREATE OR REPLACE TABLE {self.TABLE_NAME} AS
                WITH weeks AS (
                    SELECT
                        dataset_week,
                        iso_week,
                        MIN(date) AS week_start_date,
                        MAX(date) AS week_end_date,
                        COUNT(DISTINCT date)::INTEGER AS days_in_week
                    FROM clean.calendar
                    GROUP BY dataset_week, iso_week
                ),
                restaurant_weeks AS (
                    SELECT
                        r.restaurant_id,
                        r.name AS restaurant_name,
                        r.city,
                        r.cuisine,
                        r.rating,
                        r.avg_item_price,
                        r.onboarded_at,
                        r.wave_launch_date,
                        r.is_wave_1_city,
                        w.dataset_week,
                        w.iso_week,
                        w.week_start_date,
                        w.week_end_date,
                        w.days_in_week
                    FROM clean.restaurants r
                    CROSS JOIN weeks w
                ),
                camp_info AS (
                    SELECT
                        restaurant_id,
                        campaign_id,
                        start_date AS campaign_start_date,
                        end_date AS campaign_end_date,
                        cpc_bid_inr,
                        daily_budget_inr,
                        objective AS campaign_objective,
                        (CAST(FLOOR(DATEDIFF('day', DATE '2026-04-06', start_date) / 7.0) AS INTEGER) + 1) AS cohort_week,
                        (CAST(FLOOR(DATEDIFF('day', DATE '2026-04-06', end_date) / 7.0) AS INTEGER) + 1) AS campaign_end_week
                    FROM clean.campaigns
                ),
                orders_agg AS (
                    SELECT
                        restaurant_id,
                        dataset_week,
                        COUNT(*)::BIGINT AS total_order_attempts,
                        COUNT(*) FILTER (WHERE is_delivered)::BIGINT AS delivered_orders,
                        COUNT(*) FILTER (WHERE is_cancelled)::BIGINT AS cancelled_orders,
                        COUNT(*) FILTER (WHERE is_payment_failed)::BIGINT AS payment_failed_orders,
                        COALESCE(SUM(items_value_inr) FILTER (WHERE is_delivered), 0.0)::DOUBLE AS delivered_gmv_inr,
                        COALESCE(SUM(gross_order_value_inr) FILTER (WHERE is_delivered), 0.0)::DOUBLE AS delivered_gross_gmv_inr,
                        COALESCE(SUM(net_items_value_inr) FILTER (WHERE is_delivered), 0.0)::DOUBLE AS delivered_net_gmv_inr,
                        COALESCE(SUM(items_value_inr), 0.0)::DOUBLE AS attempted_gmv_inr,
                        COUNT(*) FILTER (WHERE is_delivered AND platform = 'android')::BIGINT AS delivered_orders_android,
                        COUNT(*) FILTER (WHERE is_delivered AND platform = 'ios')::BIGINT AS delivered_orders_ios,
                        COUNT(*) FILTER (WHERE is_delivered AND platform = 'web')::BIGINT AS delivered_orders_web,
                        COUNT(*) FILTER (WHERE is_kolkata_v740_incident)::BIGINT AS kolkata_v740_orders,
                        COUNT(*) FILTER (WHERE app_version = '7.4.1')::BIGINT AS app_v741_orders,
                        COUNT(*) FILTER (WHERE app_version = '7.3.5')::BIGINT AS app_v735_orders,
                        COUNT(*) FILTER (WHERE app_version = '7.3.2')::BIGINT AS app_v732_orders
                    FROM clean.orders
                    GROUP BY restaurant_id, dataset_week
                ),
                clicks_agg AS (
                    SELECT
                        restaurant_id,
                        dataset_week,
                        COUNT(*)::BIGINT AS ad_clicks,
                        COUNT(*) FILTER (WHERE is_in_campaign_window)::BIGINT AS ad_clicks_in_window,
                        COALESCE(SUM(cost_inr), 0.0)::DOUBLE AS ad_spend_inr,
                        COALESCE(SUM(cost_inr) FILTER (WHERE is_in_campaign_window), 0.0)::DOUBLE AS ad_spend_in_window_inr,
                        COUNT(*) FILTER (WHERE platform = 'android')::BIGINT AS ad_clicks_android,
                        COUNT(*) FILTER (WHERE platform = 'ios')::BIGINT AS ad_clicks_ios
                    FROM clean.ad_clicks
                    GROUP BY restaurant_id, dataset_week
                ),
                impressions_agg AS (
                    SELECT
                        restaurant_id,
                        dataset_week,
                        COALESCE(SUM(impressions), 0)::BIGINT AS impressions,
                        COALESCE(SUM(viewable_impressions), 0)::BIGINT AS viewable_impressions,
                        COALESCE(SUM(impressions) FILTER (WHERE is_in_campaign_window), 0)::BIGINT AS impressions_in_window,
                        COALESCE(SUM(viewable_impressions) FILTER (WHERE is_in_campaign_window), 0)::BIGINT AS viewable_impressions_in_window
                    FROM clean.ad_impressions
                    GROUP BY restaurant_id, dataset_week
                ),
                weather_agg AS (
                    SELECT
                        city,
                        dataset_week,
                        COALESCE(SUM(rain_mm), 0.0)::DOUBLE AS rain_mm_total,
                        COALESCE(AVG(rain_mm), 0.0)::DOUBLE AS rain_mm_avg,
                        COUNT(*) FILTER (WHERE rain_mm >= 10.0)::INTEGER AS heavy_rain_days,
                        BOOL_OR(is_festival)::BOOLEAN AS has_festival,
                        COUNT(*) FILTER (WHERE is_festival)::INTEGER AS festival_days,
                        COALESCE(STRING_AGG(DISTINCT festival_name, ', ') FILTER (WHERE is_festival), '') AS festival_names
                    FROM clean.calendar
                    GROUP BY city, dataset_week
                ),
                sessions_agg AS (
                    SELECT
                        city,
                        dataset_week,
                        SUM(sessions)::BIGINT AS city_sessions_total,
                        COALESCE(SUM(sessions) FILTER (WHERE platform = 'android'), 0)::BIGINT AS city_sessions_android,
                        COALESCE(SUM(sessions) FILTER (WHERE platform = 'ios'), 0)::BIGINT AS city_sessions_ios,
                        COALESCE(SUM(sessions) FILTER (WHERE platform = 'web'), 0)::BIGINT AS city_sessions_web,
                        BOOL_OR(app_version = '7.3.5')::BOOLEAN AS city_has_v735,
                        BOOL_OR(is_kolkata_v740_incident)::BOOLEAN AS city_has_kolkata_v740,
                        BOOL_OR(app_version = '7.4.1')::BOOLEAN AS city_has_v741,
                        COALESCE(SUM(sessions) FILTER (WHERE is_kolkata_v740_incident), 0)::BIGINT AS city_sessions_kolkata_v740
                    FROM clean.sessions
                    GROUP BY city, dataset_week
                )
                SELECT
                    rw.restaurant_id,
                    rw.restaurant_name,
                    rw.city,
                    rw.cuisine,
                    rw.rating,
                    rw.avg_item_price,
                    rw.onboarded_at,
                    rw.wave_launch_date,
                    rw.is_wave_1_city,
                    rw.dataset_week,
                    rw.iso_week,
                    rw.week_start_date,
                    rw.week_end_date,
                    rw.days_in_week,

                    -- Outcomes
                    COALESCE(o.total_order_attempts, 0)::BIGINT AS total_order_attempts,
                    COALESCE(o.delivered_orders, 0)::BIGINT AS delivered_orders,
                    COALESCE(o.cancelled_orders, 0)::BIGINT AS cancelled_orders,
                    COALESCE(o.payment_failed_orders, 0)::BIGINT AS payment_failed_orders,
                    COALESCE(o.delivered_gmv_inr, 0.0)::DOUBLE AS delivered_gmv_inr,
                    COALESCE(o.delivered_gross_gmv_inr, 0.0)::DOUBLE AS delivered_gross_gmv_inr,
                    COALESCE(o.delivered_net_gmv_inr, 0.0)::DOUBLE AS delivered_net_gmv_inr,
                    COALESCE(o.attempted_gmv_inr, 0.0)::DOUBLE AS attempted_gmv_inr,
                    LN(1.0 + COALESCE(o.delivered_orders, 0)::DOUBLE)::DOUBLE AS log_delivered_orders,
                    LN(1.0 + COALESCE(o.delivered_gmv_inr, 0.0)::DOUBLE)::DOUBLE AS log_delivered_gmv_inr,

                    -- Ads activity
                    COALESCE(k.ad_clicks, 0)::BIGINT AS ad_clicks,
                    COALESCE(k.ad_clicks_in_window, 0)::BIGINT AS ad_clicks_in_window,
                    COALESCE(k.ad_spend_inr, 0.0)::DOUBLE AS ad_spend_inr,
                    COALESCE(k.ad_spend_in_window_inr, 0.0)::DOUBLE AS ad_spend_in_window_inr,
                    COALESCE(im.impressions, 0)::BIGINT AS impressions,
                    COALESCE(im.viewable_impressions, 0)::BIGINT AS viewable_impressions,
                    COALESCE(im.impressions_in_window, 0)::BIGINT AS impressions_in_window,
                    COALESCE(im.viewable_impressions_in_window, 0)::BIGINT AS viewable_impressions_in_window,

                    -- Treatment & campaign status
                    ci.campaign_id,
                    ci.campaign_objective,
                    ci.campaign_start_date,
                    ci.campaign_end_date,
                    ci.cpc_bid_inr,
                    ci.daily_budget_inr,
                    (ci.campaign_id IS NOT NULL)::BOOLEAN AS ever_treated,
                    COALESCE(ci.cohort_week, 0)::INTEGER AS cohort_week,
                    CASE
                        WHEN ci.campaign_id IS NULL THEN NULL
                        ELSE (rw.dataset_week - ci.cohort_week)::INTEGER
                    END AS event_time,
                    CASE
                        WHEN ci.campaign_id IS NULL THEN 0
                        WHEN rw.week_end_date < ci.campaign_start_date OR rw.week_start_date > ci.campaign_end_date THEN 0
                        ELSE (
                            DATEDIFF(
                                'day',
                                GREATEST(rw.week_start_date, ci.campaign_start_date),
                                LEAST(rw.week_end_date, ci.campaign_end_date)
                            ) + 1
                        )::INTEGER
                    END AS active_campaign_days,
                    CASE
                        WHEN ci.campaign_id IS NULL THEN FALSE
                        WHEN rw.week_end_date < ci.campaign_start_date OR rw.week_start_date > ci.campaign_end_date THEN FALSE
                        ELSE TRUE
                    END AS is_active_campaign_week,
                    CASE
                        WHEN ci.campaign_id IS NULL THEN FALSE
                        WHEN GREATEST(rw.week_start_date, ci.campaign_start_date) <= LEAST(rw.week_end_date, ci.campaign_end_date)
                             AND (DATEDIFF('day', GREATEST(rw.week_start_date, ci.campaign_start_date), LEAST(rw.week_end_date, ci.campaign_end_date)) + 1) = rw.days_in_week
                        THEN TRUE
                        ELSE FALSE
                    END AS is_full_active_week,
                    (ci.campaign_id IS NOT NULL AND rw.dataset_week >= ci.cohort_week)::BOOLEAN AS is_post_start_itt,
                    (ci.campaign_id IS NOT NULL AND rw.week_start_date > ci.campaign_end_date)::BOOLEAN AS is_post_campaign_end,

                    -- Weather & festival controls
                    COALESCE(wth.rain_mm_total, 0.0)::DOUBLE AS rain_mm_total,
                    COALESCE(wth.rain_mm_avg, 0.0)::DOUBLE AS rain_mm_avg,
                    COALESCE(wth.heavy_rain_days, 0)::INTEGER AS heavy_rain_days,
                    COALESCE(wth.has_festival, FALSE)::BOOLEAN AS has_festival,
                    COALESCE(wth.festival_days, 0)::INTEGER AS festival_days,
                    COALESCE(wth.festival_names, '')::VARCHAR AS festival_names,

                    -- Platform & app-version indicators
                    COALESCE(o.delivered_orders_android, 0)::BIGINT AS delivered_orders_android,
                    COALESCE(o.delivered_orders_ios, 0)::BIGINT AS delivered_orders_ios,
                    COALESCE(o.delivered_orders_web, 0)::BIGINT AS delivered_orders_web,
                    COALESCE(k.ad_clicks_android, 0)::BIGINT AS ad_clicks_android,
                    COALESCE(k.ad_clicks_ios, 0)::BIGINT AS ad_clicks_ios,
                    COALESCE(o.app_v732_orders, 0)::BIGINT AS app_v732_orders,
                    COALESCE(o.app_v735_orders, 0)::BIGINT AS app_v735_orders,
                    COALESCE(o.kolkata_v740_orders, 0)::BIGINT AS kolkata_v740_orders,
                    COALESCE(o.app_v741_orders, 0)::BIGINT AS app_v741_orders,
                    COALESCE(ses.city_sessions_total, 0)::BIGINT AS city_sessions_total,
                    COALESCE(ses.city_sessions_android, 0)::BIGINT AS city_sessions_android,
                    COALESCE(ses.city_sessions_ios, 0)::BIGINT AS city_sessions_ios,
                    COALESCE(ses.city_sessions_web, 0)::BIGINT AS city_sessions_web,
                    COALESCE(ses.city_has_v735, FALSE)::BOOLEAN AS city_has_v735,
                    COALESCE(ses.city_has_kolkata_v740, FALSE)::BOOLEAN AS is_kolkata_v740_city_week,
                    COALESCE(ses.city_has_v741, FALSE)::BOOLEAN AS city_has_v741,
                    COALESCE(ses.city_sessions_kolkata_v740, 0)::BIGINT AS city_sessions_kolkata_v740,
                    (COALESCE(o.delivered_orders, 0) > 0)::BOOLEAN AS has_delivered_orders
                FROM restaurant_weeks rw
                LEFT JOIN camp_info ci ON rw.restaurant_id = ci.restaurant_id
                LEFT JOIN orders_agg o ON rw.restaurant_id = o.restaurant_id AND rw.dataset_week = o.dataset_week
                LEFT JOIN clicks_agg k ON rw.restaurant_id = k.restaurant_id AND rw.dataset_week = k.dataset_week
                LEFT JOIN impressions_agg im ON rw.restaurant_id = im.restaurant_id AND rw.dataset_week = im.dataset_week
                LEFT JOIN weather_agg wth ON rw.city = wth.city AND rw.dataset_week = wth.dataset_week
                LEFT JOIN sessions_agg ses ON rw.city = ses.city AND rw.dataset_week = ses.dataset_week
                ORDER BY rw.restaurant_id, rw.dataset_week
                """
            )

            total_rows = int(conn.execute(f"SELECT COUNT(*) FROM {self.TABLE_NAME}").fetchone()[0])
            distinct_rest = int(
                conn.execute(f"SELECT COUNT(DISTINCT restaurant_id) FROM {self.TABLE_NAME}").fetchone()[0]
            )
            distinct_weeks = int(
                conn.execute(f"SELECT COUNT(DISTINCT dataset_week) FROM {self.TABLE_NAME}").fetchone()[0]
            )
            treated_rest = int(
                conn.execute(
                    f"SELECT COUNT(DISTINCT restaurant_id) FROM {self.TABLE_NAME} WHERE ever_treated = TRUE"
                ).fetchone()[0]
            )
            never_treated = distinct_rest - treated_rest
            active_weeks = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM {self.TABLE_NAME} WHERE is_active_campaign_week = TRUE"
                ).fetchone()[0]
            )
            itt_weeks = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM {self.TABLE_NAME} WHERE is_post_start_itt = TRUE"
                ).fetchone()[0]
            )
            post_end_weeks = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM {self.TABLE_NAME} WHERE is_post_campaign_end = TRUE"
                ).fetchone()[0]
            )
            kol_incident = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM {self.TABLE_NAME} WHERE is_kolkata_v740_city_week = TRUE"
                ).fetchone()[0]
            )

            cohort_rows = conn.execute(
                f"""
                SELECT cohort_week, COUNT(DISTINCT restaurant_id) AS n
                FROM {self.TABLE_NAME}
                GROUP BY cohort_week
                ORDER BY cohort_week
                """
            ).fetchall()
            cohort_sizes = {str(g): int(n) for g, n in cohort_rows}

            # Check missing values across non-campaign columns
            non_nullable_cols = [
                "restaurant_id",
                "city",
                "cuisine",
                "dataset_week",
                "iso_week",
                "delivered_orders",
                "delivered_gmv_inr",
                "ad_spend_inr",
                "ad_clicks",
                "impressions",
                "viewable_impressions",
                "ever_treated",
                "is_active_campaign_week",
                "rain_mm_total",
                "has_festival",
                "city_sessions_total",
                "is_kolkata_v740_city_week",
            ]
            missing: Dict[str, int] = {}
            for col in non_nullable_cols:
                cnt = int(
                    conn.execute(
                        f"SELECT COUNT(*) - COUNT({col}) FROM {self.TABLE_NAME}"
                    ).fetchone()[0]
                )
                if cnt > 0:
                    missing[col] = cnt

            expected_rows = distinct_rest * distinct_weeks
            summary = PanelSummary(
                table_name=self.TABLE_NAME,
                total_rows=total_rows,
                expected_rows=expected_rows,
                is_balanced=(total_rows == expected_rows),
                distinct_restaurants=distinct_rest,
                distinct_weeks=distinct_weeks,
                treated_restaurants=treated_rest,
                never_treated_restaurants=never_treated,
                active_campaign_weeks=active_weeks,
                post_start_itt_weeks=itt_weeks,
                post_end_inactive_weeks=post_end_weeks,
                kolkata_v740_city_weeks=kol_incident,
                missing_values_per_column=missing,
                cohort_sizes=cohort_sizes,
            )

        logger.info(
            "Built %s: %d rows (%d restaurants x %d weeks, balanced=%s, treated=%d, control=%d)",
            self.TABLE_NAME,
            summary.total_rows,
            summary.distinct_restaurants,
            summary.distinct_weeks,
            summary.is_balanced,
            summary.treated_restaurants,
            summary.never_treated_restaurants,
        )
        return summary
