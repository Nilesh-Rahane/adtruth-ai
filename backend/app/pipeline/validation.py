"""Automated data validation checks for AdTruth AI `raw` and `clean` schemas."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List

import duckdb

from app.db.duckdb_manager import DuckDBManager

logger = logging.getLogger(__name__)

CANONICAL_CITIES = {
    "Ahmedabad",
    "Bengaluru",
    "Chennai",
    "Delhi",
    "Hyderabad",
    "Jaipur",
    "Kolkata",
    "Mumbai",
    "Pune",
}


@dataclass
class ValidationCheck:
    """Single validation assertion outcome."""

    name: str
    category: str
    status: str  # PASS | WARN | FAIL
    actual: Any
    expected: Any
    message: str


@dataclass
class ValidationReport:
    """Collection of validation checks executed against DuckDB."""

    checks: List[ValidationCheck] = field(default_factory=list)

    @property
    def passed_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "PASS")

    @property
    def warn_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "WARN")

    @property
    def fail_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "FAIL")

    @property
    def all_passed(self) -> bool:
        return self.fail_count == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "all_passed": self.all_passed,
            "passed_count": self.passed_count,
            "warn_count": self.warn_count,
            "fail_count": self.fail_count,
            "checks": [asdict(c) for c in self.checks],
        }


class DataValidator:
    """Executes schema, integrity, uniqueness, financial, and preservation checks."""

    def __init__(self, db_manager: DuckDBManager) -> None:
        self.db_manager = db_manager

    def validate(self) -> ValidationReport:
        report = ValidationReport()
        with self.db_manager.connect(read_only=True) as conn:
            self._check_order_conservation(conn, report)
            self._check_non_order_preservation(conn, report)
            self._check_primary_key_uniqueness(conn, report)
            self._check_city_standardization(conn, report)
            self._check_missing_customers(conn, report)
            self._check_campaign_and_click_integrity(conn, report)
            self._check_impressions_integrity(conn, report)
            self._check_financial_sanity(conn, report)
            self._check_column_types(conn, report)

        logger.info(
            "Validation finished: %d PASS, %d WARN, %d FAIL",
            report.passed_count,
            report.warn_count,
            report.fail_count,
        )
        return report

    def _scalar(self, conn: duckdb.DuckDBPyConnection, query: str) -> Any:
        row = conn.execute(query).fetchone()
        return row[0] if row else None

    def _check_order_conservation(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        raw_orders = int(self._scalar(conn, "SELECT COUNT(*) FROM raw.orders"))
        clean_orders = int(self._scalar(conn, "SELECT COUNT(*) FROM clean.orders"))
        rejected = int(
            self._scalar(conn, "SELECT COUNT(*) FROM clean.orders_rejected_duplicates")
        )
        ok = (clean_orders + rejected) == raw_orders
        report.checks.append(
            ValidationCheck(
                name="orders_row_conservation",
                category="preservation",
                status="PASS" if ok else "FAIL",
                actual=clean_orders + rejected,
                expected=raw_orders,
                message=(
                    f"clean.orders ({clean_orders:,}) + rejected_duplicates ({rejected:,}) "
                    f"= {clean_orders + rejected:,} vs raw.orders ({raw_orders:,})"
                ),
            )
        )

    def _check_non_order_preservation(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        for table in (
            "ad_clicks",
            "ad_impressions",
            "campaigns",
            "restaurants",
            "sessions",
            "calendar",
        ):
            raw_cnt = int(self._scalar(conn, f"SELECT COUNT(*) FROM raw.{table}"))
            clean_cnt = int(self._scalar(conn, f"SELECT COUNT(*) FROM clean.{table}"))
            report.checks.append(
                ValidationCheck(
                    name=f"{table}_row_preservation",
                    category="preservation",
                    status="PASS" if raw_cnt == clean_cnt else "FAIL",
                    actual=clean_cnt,
                    expected=raw_cnt,
                    message=f"clean.{table} retains all raw rows ({clean_cnt:,}/{raw_cnt:,})",
                )
            )

    def _check_primary_key_uniqueness(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        specs = [
            ("clean.orders", ["order_id"]),
            ("clean.ad_clicks", ["click_id"]),
            ("clean.campaigns", ["campaign_id"]),
            ("clean.restaurants", ["restaurant_id"]),
            ("clean.ad_impressions", ["campaign_id", "date"]),
            ("clean.calendar", ["date", "city"]),
            ("clean.sessions", ["city", "date", "platform", "app_version"]),
        ]
        for table, keys in specs:
            key_expr = ", ".join(keys)
            dups = int(
                self._scalar(
                    conn,
                    f"""
                    SELECT COUNT(*) FROM (
                        SELECT {key_expr}, COUNT(*) AS cnt
                        FROM {table}
                        GROUP BY {key_expr}
                        HAVING COUNT(*) > 1
                    )
                    """,
                )
            )
            report.checks.append(
                ValidationCheck(
                    name=f"{table}_unique_key",
                    category="uniqueness",
                    status="PASS" if dups == 0 else "FAIL",
                    actual=dups,
                    expected=0,
                    message=f"Duplicate groups on {table}({key_expr}): {dups}",
                )
            )

    def _check_city_standardization(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        for table in ("orders", "restaurants", "sessions", "calendar"):
            distinct_cities = {
                row[0]
                for row in conn.execute(
                    f"SELECT DISTINCT city FROM clean.{table}"
                ).fetchall()
            }
            unexpected = sorted(distinct_cities - CANONICAL_CITIES)
            report.checks.append(
                ValidationCheck(
                    name=f"clean.{table}_canonical_cities",
                    category="city_standardization",
                    status="PASS" if not unexpected and distinct_cities == CANONICAL_CITIES else "FAIL",
                    actual=sorted(distinct_cities),
                    expected=sorted(CANONICAL_CITIES),
                    message=(
                        f"clean.{table} has {len(distinct_cities)} canonical cities"
                        + (f"; unexpected={unexpected}" if unexpected else "")
                    ),
                )
            )

        mismatches = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.orders WHERE city_matches_restaurant = FALSE",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="orders_match_restaurant_city",
                category="city_standardization",
                status="PASS" if mismatches == 0 else "FAIL",
                actual=mismatches,
                expected=0,
                message=f"clean.orders rows where city != restaurant_city: {mismatches}",
            )
        )

    def _check_missing_customers(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        null_cust = int(
            self._scalar(
                conn, "SELECT COUNT(*) FROM clean.orders WHERE customer_id IS NULL"
            )
        )
        flag_mismatch = int(
            self._scalar(
                conn,
                """
                SELECT COUNT(*) FROM clean.orders
                WHERE (customer_id IS NULL) != is_missing_customer_id
                """,
            )
        )
        report.checks.append(
            ValidationCheck(
                name="missing_customer_flag_consistency",
                category="missing_values",
                status="PASS" if flag_mismatch == 0 else "FAIL",
                actual=flag_mismatch,
                expected=0,
                message=f"NULL customer_id rows preserved and flagged: {null_cust} (flag mismatches: {flag_mismatch})",
            )
        )

    def _check_campaign_and_click_integrity(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        bad_camp_dates = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.campaigns WHERE is_valid_date_range = FALSE",
            )
        )
        invalid_click_camp = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_clicks WHERE is_valid_campaign_id = FALSE",
            )
        )
        rest_mismatch = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_clicks WHERE restaurant_matches_campaign = FALSE",
            )
        )
        after_end = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_clicks WHERE is_after_campaign_end = TRUE",
            )
        )
        pre_start = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_clicks WHERE is_pre_campaign_start = TRUE",
            )
        )
        dup_burst = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_clicks WHERE is_potential_duplicate_burst = TRUE",
            )
        )

        report.checks.append(
            ValidationCheck(
                name="campaign_date_ranges_valid",
                category="campaign_integrity",
                status="PASS" if bad_camp_dates == 0 else "FAIL",
                actual=bad_camp_dates,
                expected=0,
                message=f"Campaigns with end_date < start_date: {bad_camp_dates}",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="clicks_valid_campaign_fk",
                category="click_integrity",
                status="PASS" if invalid_click_camp == 0 else "FAIL",
                actual=invalid_click_camp,
                expected=0,
                message=f"Clicks referencing invalid campaign_id: {invalid_click_camp}",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="clicks_restaurant_matches_campaign",
                category="click_integrity",
                status="PASS" if rest_mismatch == 0 else "FAIL",
                actual=rest_mismatch,
                expected=0,
                message=f"Clicks with restaurant_id != campaign.restaurant_id: {rest_mismatch}",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="clicks_after_campaign_end",
                category="click_integrity",
                status="PASS" if after_end == 0 else "FAIL",
                actual=after_end,
                expected=0,
                message=f"Clicks after campaign end_date: {after_end}",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="clicks_pre_campaign_start_flagged",
                category="click_integrity",
                status="WARN" if pre_start > 0 else "PASS",
                actual=pre_start,
                expected=0,
                message=(
                    f"Pre-campaign-start clicks preserved & flagged (is_pre_campaign_start=TRUE): {pre_start}"
                ),
            )
        )
        report.checks.append(
            ValidationCheck(
                name="clicks_potential_duplicate_burst_flagged",
                category="click_integrity",
                status="WARN" if dup_burst > 0 else "PASS",
                actual=dup_burst,
                expected=0,
                message=f"Clicks sharing (restaurant, customer, click_ts, campaign) flagged: {dup_burst}",
            )
        )

    def _check_impressions_integrity(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        invalid_fk = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_impressions WHERE is_valid_campaign_id = FALSE",
            )
        )
        invalid_viewable = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_impressions WHERE is_viewable_valid = FALSE",
            )
        )
        pre_start = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_impressions WHERE is_pre_campaign_start = TRUE",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="impressions_valid_campaign_fk",
                category="impression_integrity",
                status="PASS" if invalid_fk == 0 else "FAIL",
                actual=invalid_fk,
                expected=0,
                message=f"Impression rows with invalid campaign_id: {invalid_fk}",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="impressions_viewable_bounds",
                category="impression_integrity",
                status="PASS" if invalid_viewable == 0 else "FAIL",
                actual=invalid_viewable,
                expected=0,
                message=f"Impression rows violating 0 <= viewable <= impressions: {invalid_viewable}",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="impressions_pre_campaign_start_flagged",
                category="impression_integrity",
                status="WARN" if pre_start > 0 else "PASS",
                actual=pre_start,
                expected=0,
                message=(
                    f"Pre-campaign-start impression rows preserved & flagged (is_pre_campaign_start=TRUE): {pre_start}"
                ),
            )
        )

    def _check_financial_sanity(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        bad_orders = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.orders WHERE is_financially_valid = FALSE",
            )
        )
        bad_clicks = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.ad_clicks WHERE is_cost_valid = FALSE",
            )
        )
        bad_campaigns = int(
            self._scalar(
                conn,
                "SELECT COUNT(*) FROM clean.campaigns WHERE is_financial_valid = FALSE",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="orders_financial_sanity",
                category="financial",
                status="PASS" if bad_orders == 0 else "FAIL",
                actual=bad_orders,
                expected=0,
                message=f"Orders violating positive value / valid discount bounds: {bad_orders}",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="clicks_cost_sanity",
                category="financial",
                status="PASS" if bad_clicks == 0 else "FAIL",
                actual=bad_clicks,
                expected=0,
                message=f"Clicks violating 0 < cost_inr <= cpc_bid_inr: {bad_clicks}",
            )
        )
        report.checks.append(
            ValidationCheck(
                name="campaigns_financial_sanity",
                category="financial",
                status="PASS" if bad_campaigns == 0 else "FAIL",
                actual=bad_campaigns,
                expected=0,
                message=f"Campaigns with non-positive bid or daily budget: {bad_campaigns}",
            )
        )

    def _check_column_types(
        self, conn: duckdb.DuckDBPyConnection, report: ValidationReport
    ) -> None:
        expected_types = {
            ("orders", "order_ts"): "TIMESTAMP",
            ("orders", "order_date"): "DATE",
            ("orders", "items_value_inr"): "DOUBLE",
            ("orders", "delivery_fee_inr"): "BIGINT",
            ("orders", "discount_inr"): "DOUBLE",
            ("orders", "is_delivered"): "BOOLEAN",
            ("ad_clicks", "click_ts"): "TIMESTAMP",
            ("ad_clicks", "cost_inr"): "DOUBLE",
            ("ad_clicks", "is_pre_campaign_start"): "BOOLEAN",
            ("ad_impressions", "date"): "DATE",
            ("ad_impressions", "impressions"): "BIGINT",
            ("ad_impressions", "viewable_impressions"): "BIGINT",
            ("campaigns", "start_date"): "DATE",
            ("campaigns", "end_date"): "DATE",
            ("campaigns", "cpc_bid_inr"): "DOUBLE",
            ("restaurants", "rating"): "DOUBLE",
            ("restaurants", "onboarded_at"): "DATE",
            ("sessions", "date"): "DATE",
            ("sessions", "sessions"): "BIGINT",
            ("calendar", "date"): "DATE",
            ("calendar", "is_festival"): "BOOLEAN",
        }
        mismatches: List[str] = []
        for (tbl, col), expected_type in expected_types.items():
            row = conn.execute(
                """
                SELECT data_type
                FROM information_schema.columns
                WHERE table_schema = 'clean' AND table_name = ? AND column_name = ?
                """,
                [tbl, col],
            ).fetchone()
            actual_type = row[0] if row else None
            if actual_type != expected_type:
                mismatches.append(f"clean.{tbl}.{col}: expected {expected_type}, got {actual_type}")

        report.checks.append(
            ValidationCheck(
                name="clean_schema_column_types",
                category="schema_types",
                status="PASS" if not mismatches else "FAIL",
                actual=mismatches,
                expected=[],
                message=(
                    f"Verified {len(expected_types)} key column types in clean schema"
                    + (f"; mismatches={mismatches}" if mismatches else "")
                ),
            )
        )
