"""Reproducible, idempotent data cleaning pipeline for AdTruth AI.

Reads exclusively from DuckDB's `raw` schema (never modifying raw CSVs or `raw.*`
tables) and materializes reconciled, typed, enriched tables in the `clean`
schema plus an explicit audit table (`clean.orders_rejected_duplicates`) for
reconciled duplicate order records.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List

import duckdb

from app.db.duckdb_manager import DuckDBManager

logger = logging.getLogger(__name__)

PIPELINE_VERSION = "1.0.0"

CITY_ALIAS_MAP: Dict[str, str] = {
    "Bangalore": "Bengaluru",
    "Bombay": "Mumbai",
    "Calcutta": "Kolkata",
    "New Delhi": "Delhi",
}

WAVE_1_CITIES = ("Bengaluru", "Hyderabad", "Pune", "Chennai")
WAVE_1_LAUNCH_DATE = "2026-06-01"
WAVE_2_LAUNCH_DATE = "2026-07-27"
DATASET_START_DATE = "2026-04-06"


def _city_case_sql(column_expr: str) -> str:
    """Build deterministic SQL CASE expression for legacy city alias mapping."""
    when_clauses = "\n".join(
        f"        WHEN TRIM({column_expr}) = '{alias}' THEN '{canonical}'"
        for alias, canonical in CITY_ALIAS_MAP.items()
    )
    return f"CASE\n{when_clauses}\n        ELSE TRIM({column_expr})\n    END"


def _wave_launch_case_sql(city_expr: str) -> str:
    wave1 = ", ".join(f"'{c}'" for c in WAVE_1_CITIES)
    return (
        f"CASE WHEN {city_expr} IN ({wave1}) "
        f"THEN DATE '{WAVE_1_LAUNCH_DATE}' ELSE DATE '{WAVE_2_LAUNCH_DATE}' END"
    )


def _dataset_week_sql(date_expr: str) -> str:
    """Dataset week 1..27 indexed from Monday 2026-04-06 (start of dataset)."""
    return (
        f"CAST(FLOOR(DATEDIFF('day', DATE '{DATASET_START_DATE}', {date_expr}) / 7.0) AS INTEGER) + 1"
    )


def _week_start_sql(date_expr: str) -> str:
    """Monday start of ISO calendar week containing `date_expr`."""
    return f"DATE_TRUNC('week', {date_expr})::DATE"


@dataclass
class CleaningSummary:
    """Summary metrics produced by a single pipeline run."""

    pipeline_version: str
    run_timestamp_utc: str
    raw_counts: Dict[str, int] = field(default_factory=dict)
    clean_counts: Dict[str, int] = field(default_factory=dict)
    rejected_duplicate_orders: int = 0
    recovered_customer_ids: int = 0
    standardized_city_orders: int = 0
    remaining_null_customer_ids: int = 0
    flagged_pre_start_clicks: int = 0
    flagged_pre_start_impressions: int = 0
    flagged_kolkata_v740_orders: int = 0
    steps_executed: List[str] = field(default_factory=list)


class CleaningPipeline:
    """Builds idempotent `clean` schema tables from immutable `raw` schema tables."""

    def __init__(self, db_manager: DuckDBManager) -> None:
        self.db_manager = db_manager

    def run(self) -> CleaningSummary:
        """Execute all cleaning stages inside DuckDB and return a structured summary."""
        run_ts = datetime.now(timezone.utc).isoformat()
        summary = CleaningSummary(
            pipeline_version=PIPELINE_VERSION,
            run_timestamp_utc=run_ts,
        )

        logger.info("Starting AdTruth AI cleaning pipeline v%s", PIPELINE_VERSION)
        with self.db_manager.connect(read_only=False) as conn:
            self._verify_raw_tables_exist(conn)
            for tbl in (
                "orders",
                "ad_clicks",
                "ad_impressions",
                "campaigns",
                "restaurants",
                "sessions",
                "calendar",
            ):
                summary.raw_counts[tbl] = int(
                    conn.execute(f"SELECT COUNT(*) FROM raw.{tbl}").fetchone()[0]
                )

            conn.execute("CREATE SCHEMA IF NOT EXISTS clean")
            conn.execute("BEGIN TRANSACTION")
            try:
                self._build_clean_restaurants(conn)
                summary.steps_executed.append("clean.restaurants")

                self._build_clean_calendar(conn)
                summary.steps_executed.append("clean.calendar")

                self._build_clean_sessions(conn)
                summary.steps_executed.append("clean.sessions")

                self._build_clean_campaigns(conn)
                summary.steps_executed.append("clean.campaigns")

                self._build_clean_orders(conn)
                summary.steps_executed.append("clean.orders")
                summary.steps_executed.append("clean.orders_rejected_duplicates")

                self._build_clean_ad_clicks(conn)
                summary.steps_executed.append("clean.ad_clicks")

                self._build_clean_ad_impressions(conn)
                summary.steps_executed.append("clean.ad_impressions")

                # Compute reconciliation statistics
                for tbl in (
                    "orders",
                    "orders_rejected_duplicates",
                    "ad_clicks",
                    "ad_impressions",
                    "campaigns",
                    "restaurants",
                    "sessions",
                    "calendar",
                ):
                    summary.clean_counts[tbl] = int(
                        conn.execute(f"SELECT COUNT(*) FROM clean.{tbl}").fetchone()[0]
                    )

                summary.rejected_duplicate_orders = summary.clean_counts[
                    "orders_rejected_duplicates"
                ]
                summary.recovered_customer_ids = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM clean.orders WHERE customer_id_status = 'recovered_from_duplicate'"
                    ).fetchone()[0]
                )
                summary.standardized_city_orders = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM clean.orders WHERE city_was_standardized = TRUE"
                    ).fetchone()[0]
                )
                summary.remaining_null_customer_ids = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM clean.orders WHERE is_missing_customer_id = TRUE"
                    ).fetchone()[0]
                )
                summary.flagged_pre_start_clicks = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM clean.ad_clicks WHERE is_pre_campaign_start = TRUE"
                    ).fetchone()[0]
                )
                summary.flagged_pre_start_impressions = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM clean.ad_impressions WHERE is_pre_campaign_start = TRUE"
                    ).fetchone()[0]
                )
                summary.flagged_kolkata_v740_orders = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM clean.orders WHERE is_kolkata_v740_incident = TRUE"
                    ).fetchone()[0]
                )

                self._write_pipeline_metadata(conn, summary)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                logger.exception("Cleaning pipeline failed; transaction rolled back")
                raise

        logger.info(
            "Cleaning pipeline completed: orders raw=%d -> clean=%d (rejected_dups=%d, "
            "recovered_customers=%d, city_standardized=%d, remaining_null_customers=%d)",
            summary.raw_counts["orders"],
            summary.clean_counts["orders"],
            summary.rejected_duplicate_orders,
            summary.recovered_customer_ids,
            summary.standardized_city_orders,
            summary.remaining_null_customer_ids,
        )
        return summary

    def _verify_raw_tables_exist(self, conn: duckdb.DuckDBPyConnection) -> None:
        required = set(self.db_manager.expected_files.keys())
        existing = {
            row[0]
            for row in conn.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'raw'
                """
            ).fetchall()
        }
        missing = sorted(required - existing)
        if missing:
            raise RuntimeError(f"Missing required raw DuckDB tables: {missing}")

    def _build_clean_restaurants(self, conn: duckdb.DuckDBPyConnection) -> None:
        city_sql = _city_case_sql("city")
        wave_sql = _wave_launch_case_sql("clean_city")
        conn.execute(
            f"""
            CREATE OR REPLACE TABLE clean.restaurants AS
            WITH standardized AS (
                SELECT
                    TRIM(restaurant_id)::VARCHAR AS restaurant_id,
                    TRIM(name)::VARCHAR AS name,
                    city::VARCHAR AS city_raw,
                    ({city_sql})::VARCHAR AS clean_city,
                    TRIM(cuisine)::VARCHAR AS cuisine,
                    CAST(rating AS DOUBLE) AS rating,
                    CAST(avg_item_price AS BIGINT) AS avg_item_price,
                    CAST(onboarded_at AS DATE) AS onboarded_at
                FROM raw.restaurants
            )
            SELECT
                restaurant_id,
                name,
                clean_city AS city,
                city_raw,
                (clean_city IS DISTINCT FROM city_raw) AS city_was_standardized,
                cuisine,
                rating,
                avg_item_price,
                onboarded_at,
                ({wave_sql})::DATE AS wave_launch_date,
                (clean_city IN ({', '.join(f"'{c}'" for c in WAVE_1_CITIES)})) AS is_wave_1_city,
                (rating >= 1.0 AND rating <= 5.0 AND avg_item_price > 0) AS is_valid_record
            FROM standardized
            """
        )

    def _build_clean_calendar(self, conn: duckdb.DuckDBPyConnection) -> None:
        city_sql = _city_case_sql("city")
        conn.execute(
            f"""
            CREATE OR REPLACE TABLE clean.calendar AS
            SELECT
                CAST(date AS DATE) AS date,
                ({city_sql})::VARCHAR AS city,
                city::VARCHAR AS city_raw,
                CAST(rain_mm AS DOUBLE) AS rain_mm,
                CAST(is_festival AS BOOLEAN) AS is_festival,
                NULLIF(TRIM(festival_name), '')::VARCHAR AS festival_name,
                {_dataset_week_sql('CAST(date AS DATE)')} AS dataset_week,
                STRFTIME(CAST(date AS DATE), '%G-W%V') AS iso_week,
                {_week_start_sql('CAST(date AS DATE)')} AS week_start_date,
                (rain_mm >= 0.0) AS is_rain_valid
            FROM raw.calendar
            """
        )

    def _build_clean_sessions(self, conn: duckdb.DuckDBPyConnection) -> None:
        city_sql = _city_case_sql("city")
        conn.execute(
            f"""
            CREATE OR REPLACE TABLE clean.sessions AS
            SELECT
                ({city_sql})::VARCHAR AS city,
                city::VARCHAR AS city_raw,
                CAST(date AS DATE) AS date,
                LOWER(TRIM(platform))::VARCHAR AS platform,
                TRIM(app_version)::VARCHAR AS app_version,
                CAST(sessions AS BIGINT) AS sessions,
                {_dataset_week_sql('CAST(date AS DATE)')} AS dataset_week,
                STRFTIME(CAST(date AS DATE), '%G-W%V') AS iso_week,
                {_week_start_sql('CAST(date AS DATE)')} AS week_start_date,
                (TRIM(app_version) = '7.4.0' AND ({city_sql}) = 'Kolkata') AS is_kolkata_v740_incident,
                (sessions > 0) AS is_valid_record
            FROM raw.sessions
            """
        )

    def _build_clean_campaigns(self, conn: duckdb.DuckDBPyConnection) -> None:
        conn.execute(
            """
            CREATE OR REPLACE TABLE clean.campaigns AS
            SELECT
                TRIM(c.campaign_id)::VARCHAR AS campaign_id,
                TRIM(c.restaurant_id)::VARCHAR AS restaurant_id,
                r.city,
                r.cuisine,
                r.wave_launch_date,
                r.is_wave_1_city,
                CAST(c.start_date AS DATE) AS start_date,
                CAST(c.end_date AS DATE) AS end_date,
                (DATEDIFF('day', CAST(c.start_date AS DATE), CAST(c.end_date AS DATE)) + 1)::INTEGER AS campaign_duration_days,
                CAST(c.cpc_bid_inr AS DOUBLE) AS cpc_bid_inr,
                CAST(c.daily_budget_inr AS BIGINT) AS daily_budget_inr,
                LOWER(TRIM(c.objective))::VARCHAR AS objective,
                (r.restaurant_id IS NOT NULL) AS is_valid_restaurant_id,
                (CAST(c.end_date AS DATE) >= CAST(c.start_date AS DATE)) AS is_valid_date_range,
                (CAST(c.start_date AS DATE) < r.wave_launch_date) AS is_pre_wave_start,
                (c.cpc_bid_inr > 0 AND c.daily_budget_inr > 0) AS is_financial_valid
            FROM raw.campaigns c
            LEFT JOIN clean.restaurants r ON TRIM(c.restaurant_id) = r.restaurant_id
            """
        )

    def _build_clean_orders(self, conn: duckdb.DuckDBPyConnection) -> None:
        city_sql = _city_case_sql("o.city")
        # Create staged reconciliation CTE table once so both clean.orders and
        # clean.orders_rejected_duplicates derive from the exact same deterministic ranking.
        conn.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _orders_reconciled AS
            WITH base AS (
                SELECT
                    TRIM(o.order_id)::VARCHAR AS order_id,
                    TRIM(o.restaurant_id)::VARCHAR AS restaurant_id,
                    NULLIF(TRIM(o.customer_id), '')::VARCHAR AS customer_id,
                    o.city::VARCHAR AS city_raw,
                    ({city_sql})::VARCHAR AS city_standardized,
                    r.city AS restaurant_city,
                    CAST(o.order_ts AS TIMESTAMP) AS order_ts,
                    LOWER(TRIM(o.platform))::VARCHAR AS platform,
                    TRIM(o.app_version)::VARCHAR AS app_version,
                    TRIM(o.payment_method)::VARCHAR AS payment_method,
                    CAST(o.items_value_inr AS DOUBLE) AS items_value_inr,
                    CAST(o.delivery_fee_inr AS BIGINT) AS delivery_fee_inr,
                    CAST(o.discount_inr AS DOUBLE) AS discount_inr,
                    LOWER(TRIM(o.status))::VARCHAR AS status,
                    (r.restaurant_id IS NOT NULL) AS is_valid_restaurant_id,
                    (COUNT(*) OVER (PARTITION BY TRIM(o.order_id)))::INTEGER AS duplicate_group_size,
                    (BOOL_OR(NULLIF(TRIM(o.customer_id), '') IS NULL) OVER (PARTITION BY TRIM(o.order_id))) AS group_had_null_customer_id
                FROM raw.orders o
                LEFT JOIN clean.restaurants r ON TRIM(o.restaurant_id) = r.restaurant_id
            ),
            ranked AS (
                SELECT
                    *,
                    (city_standardized IS DISTINCT FROM city_raw) AS city_was_standardized,
                    (city_standardized IS NOT DISTINCT FROM restaurant_city) AS city_matches_restaurant,
                    ROW_NUMBER() OVER (
                        PARTITION BY order_id
                        ORDER BY
                            CASE WHEN customer_id IS NULL THEN 1 ELSE 0 END ASC,
                            CASE WHEN city_standardized IS DISTINCT FROM city_raw THEN 1 ELSE 0 END ASC,
                            CASE WHEN city_standardized IS NOT DISTINCT FROM restaurant_city THEN 0 ELSE 1 END ASC,
                            CASE status
                                WHEN 'delivered' THEN 0
                                WHEN 'cancelled' THEN 1
                                WHEN 'payment_failed' THEN 2
                                ELSE 3
                            END ASC,
                            order_ts ASC,
                            items_value_inr DESC,
                            delivery_fee_inr DESC,
                            discount_inr ASC
                    ) AS dup_rank
                FROM base
            )
            SELECT
                order_id,
                restaurant_id,
                customer_id,
                CASE
                    WHEN customer_id IS NULL THEN 'missing'
                    WHEN group_had_null_customer_id AND duplicate_group_size > 1 THEN 'recovered_from_duplicate'
                    ELSE 'present'
                END::VARCHAR AS customer_id_status,
                (customer_id IS NULL) AS is_missing_customer_id,
                city_standardized AS city,
                city_raw,
                restaurant_city,
                city_was_standardized,
                city_matches_restaurant,
                order_ts,
                CAST(order_ts AS DATE) AS order_date,
                {_dataset_week_sql('CAST(order_ts AS DATE)')} AS dataset_week,
                STRFTIME(CAST(order_ts AS DATE), '%G-W%V') AS iso_week,
                {_week_start_sql('CAST(order_ts AS DATE)')} AS week_start_date,
                platform,
                app_version,
                payment_method,
                items_value_inr,
                delivery_fee_inr,
                discount_inr,
                (items_value_inr + delivery_fee_inr)::DOUBLE AS gross_order_value_inr,
                (items_value_inr - discount_inr)::DOUBLE AS net_items_value_inr,
                (items_value_inr + delivery_fee_inr - discount_inr)::DOUBLE AS net_customer_payable_inr,
                status,
                (status = 'delivered') AS is_delivered,
                (status = 'cancelled') AS is_cancelled,
                (status = 'payment_failed') AS is_payment_failed,
                (city_standardized = 'Kolkata' AND app_version = '7.4.0') AS is_kolkata_v740_incident,
                is_valid_restaurant_id,
                (
                    items_value_inr > 0
                    AND delivery_fee_inr >= 0
                    AND discount_inr >= 0
                    AND discount_inr <= items_value_inr
                ) AS is_financially_valid,
                duplicate_group_size,
                (duplicate_group_size > 1) AS was_deduplicated,
                dup_rank
            FROM ranked
            """
        )

        conn.execute(
            """
            CREATE OR REPLACE TABLE clean.orders AS
            SELECT * EXCLUDE (dup_rank)
            FROM _orders_reconciled
            WHERE dup_rank = 1
            """
        )

        conn.execute(
            """
            CREATE OR REPLACE TABLE clean.orders_rejected_duplicates AS
            SELECT
                * EXCLUDE (dup_rank),
                dup_rank,
                CASE
                    WHEN city_was_standardized THEN 'duplicate_order_id_legacy_city_alias_superseded'
                    WHEN is_missing_customer_id THEN 'duplicate_order_id_null_customer_superseded'
                    ELSE 'duplicate_order_id_exact_or_secondary_row'
                END::VARCHAR AS rejection_reason
            FROM _orders_reconciled
            WHERE dup_rank > 1
            """
        )

        conn.execute("DROP TABLE IF EXISTS _orders_reconciled")

    def _build_clean_ad_clicks(self, conn: duckdb.DuckDBPyConnection) -> None:
        conn.execute(
            f"""
            CREATE OR REPLACE TABLE clean.ad_clicks AS
            WITH enriched AS (
                SELECT
                    TRIM(k.click_id)::VARCHAR AS click_id,
                    TRIM(k.restaurant_id)::VARCHAR AS restaurant_id,
                    NULLIF(TRIM(k.customer_id), '')::VARCHAR AS customer_id,
                    (NULLIF(TRIM(k.customer_id), '') IS NULL) AS is_missing_customer_id,
                    CAST(k.click_ts AS TIMESTAMP) AS click_ts,
                    CAST(k.click_ts AS DATE) AS click_date,
                    {_dataset_week_sql('CAST(k.click_ts AS DATE)')} AS dataset_week,
                    STRFTIME(CAST(k.click_ts AS DATE), '%G-W%V') AS iso_week,
                    {_week_start_sql('CAST(k.click_ts AS DATE)')} AS week_start_date,
                    NULLIF(TRIM(k.campaign_id), '')::VARCHAR AS campaign_id,
                    CAST(k.cost_inr AS DOUBLE) AS cost_inr,
                    LOWER(TRIM(k.platform))::VARCHAR AS platform,
                    r.city,
                    r.cuisine,
                    r.wave_launch_date,
                    c.start_date AS campaign_start_date,
                    c.end_date AS campaign_end_date,
                    c.cpc_bid_inr,
                    c.objective AS campaign_objective,
                    (c.campaign_id IS NOT NULL) AS is_valid_campaign_id,
                    (r.restaurant_id IS NOT NULL) AS is_valid_restaurant_id,
                    (c.campaign_id IS NOT NULL AND TRIM(k.restaurant_id) = c.restaurant_id) AS restaurant_matches_campaign,
                    (c.campaign_id IS NOT NULL AND CAST(k.click_ts AS DATE) < c.start_date) AS is_pre_campaign_start,
                    CASE
                        WHEN c.campaign_id IS NOT NULL AND CAST(k.click_ts AS DATE) < c.start_date
                        THEN DATEDIFF('day', CAST(k.click_ts AS DATE), c.start_date)::INTEGER
                        ELSE 0
                    END AS days_before_campaign_start,
                    (c.campaign_id IS NOT NULL AND CAST(k.click_ts AS DATE) > c.end_date) AS is_after_campaign_end,
                    (
                        c.campaign_id IS NOT NULL
                        AND CAST(k.click_ts AS DATE) >= c.start_date
                        AND CAST(k.click_ts AS DATE) <= c.end_date
                    ) AS is_in_campaign_window,
                    (r.restaurant_id IS NOT NULL AND CAST(k.click_ts AS DATE) < r.wave_launch_date) AS is_pre_city_wave_launch,
                    (
                        k.cost_inr > 0
                        AND (c.campaign_id IS NULL OR k.cost_inr <= c.cpc_bid_inr)
                    ) AS is_cost_valid,
                    (
                        COUNT(*) OVER (
                            PARTITION BY
                                TRIM(k.restaurant_id),
                                NULLIF(TRIM(k.customer_id), ''),
                                CAST(k.click_ts AS TIMESTAMP),
                                NULLIF(TRIM(k.campaign_id), '')
                        ) > 1
                    ) AS is_potential_duplicate_burst
                FROM raw.ad_clicks k
                LEFT JOIN clean.campaigns c ON NULLIF(TRIM(k.campaign_id), '') = c.campaign_id
                LEFT JOIN clean.restaurants r ON TRIM(k.restaurant_id) = r.restaurant_id
            )
            SELECT * FROM enriched
            """
        )

    def _build_clean_ad_impressions(self, conn: duckdb.DuckDBPyConnection) -> None:
        conn.execute(
            f"""
            CREATE OR REPLACE TABLE clean.ad_impressions AS
            SELECT
                TRIM(i.campaign_id)::VARCHAR AS campaign_id,
                CAST(i.date AS DATE) AS date,
                {_dataset_week_sql('CAST(i.date AS DATE)')} AS dataset_week,
                STRFTIME(CAST(i.date AS DATE), '%G-W%V') AS iso_week,
                {_week_start_sql('CAST(i.date AS DATE)')} AS week_start_date,
                CAST(i.impressions AS BIGINT) AS impressions,
                CAST(i.viewable_impressions AS BIGINT) AS viewable_impressions,
                (CAST(i.impressions AS BIGINT) - CAST(i.viewable_impressions AS BIGINT)) AS non_viewable_impressions,
                c.restaurant_id,
                c.city,
                c.cuisine,
                c.wave_launch_date,
                c.start_date AS campaign_start_date,
                c.end_date AS campaign_end_date,
                c.objective AS campaign_objective,
                (c.campaign_id IS NOT NULL) AS is_valid_campaign_id,
                (c.campaign_id IS NOT NULL AND CAST(i.date AS DATE) < c.start_date) AS is_pre_campaign_start,
                CASE
                    WHEN c.campaign_id IS NOT NULL AND CAST(i.date AS DATE) < c.start_date
                    THEN DATEDIFF('day', CAST(i.date AS DATE), c.start_date)::INTEGER
                    ELSE 0
                END AS days_before_campaign_start,
                (c.campaign_id IS NOT NULL AND CAST(i.date AS DATE) > c.end_date) AS is_after_campaign_end,
                (
                    c.campaign_id IS NOT NULL
                    AND CAST(i.date AS DATE) >= c.start_date
                    AND CAST(i.date AS DATE) <= c.end_date
                ) AS is_in_campaign_window,
                (c.campaign_id IS NOT NULL AND CAST(i.date AS DATE) < c.wave_launch_date) AS is_pre_city_wave_launch,
                (
                    i.impressions >= 0
                    AND i.viewable_impressions >= 0
                    AND i.viewable_impressions <= i.impressions
                ) AS is_viewable_valid
            FROM raw.ad_impressions i
            LEFT JOIN clean.campaigns c ON TRIM(i.campaign_id) = c.campaign_id
            """
        )

    def _write_pipeline_metadata(
        self, conn: duckdb.DuckDBPyConnection, summary: CleaningSummary
    ) -> None:
        conn.execute(
            """
            CREATE OR REPLACE TABLE clean.pipeline_metadata (
                pipeline_version VARCHAR,
                run_timestamp_utc VARCHAR,
                orders_raw BIGINT,
                orders_clean BIGINT,
                orders_rejected_duplicates BIGINT,
                recovered_customer_ids BIGINT,
                standardized_city_orders BIGINT,
                remaining_null_customer_ids BIGINT,
                flagged_pre_start_clicks BIGINT,
                flagged_pre_start_impressions BIGINT,
                flagged_kolkata_v740_orders BIGINT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO clean.pipeline_metadata VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                summary.pipeline_version,
                summary.run_timestamp_utc,
                summary.raw_counts["orders"],
                summary.clean_counts["orders"],
                summary.rejected_duplicate_orders,
                summary.recovered_customer_ids,
                summary.standardized_city_orders,
                summary.remaining_null_customer_ids,
                summary.flagged_pre_start_clicks,
                summary.flagged_pre_start_impressions,
                summary.flagged_kolkata_v740_orders,
            ],
        )
