"""Read-only Restaurant Portal analytics service strictly scoped by restaurant_id."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import Settings
from app.db.duckdb_manager import DuckDBManager


def _read_causal_summary(profiles_dir: Path) -> Dict[str, Any]:
    path = profiles_dir / "causal_results.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    hi = data.get("headline_incrementality") or {}
    iroas = hi.get("incremental_roas") or {}
    inc_ord = hi.get("incremental_orders") or {}
    inc_gmv = hi.get("incremental_gmv_inr") or {}
    return {
        "scope": "platform_wide_not_restaurant_level",
        "platform_causal_iroas": iroas.get("estimate"),
        "platform_causal_iroas_ci_95": [iroas.get("ci_95_low"), iroas.get("ci_95_high")]
        if iroas.get("ci_95_low") is not None and iroas.get("ci_95_high") is not None
        else None,
        "platform_incremental_orders": round(float(inc_ord["estimate"]))
        if inc_ord.get("estimate") is not None
        else None,
        "platform_incremental_gmv_inr": round(float(inc_gmv["estimate"]))
        if inc_gmv.get("estimate") is not None
        else None,
        "note": (
            "Platform-wide Callaway & Sant'Anna staggered DiD causal evidence across all 1,080 "
            "restaurants — NOT an individual restaurant causal estimate. Restaurant-level causal "
            "iROAS cannot be reliably estimated from a single restaurant (4–18 active weeks). "
            "Restaurant-level ROAS below is 24-hour click-attributed (observational) and includes "
            "repeat or organic buyers who may have ordered without an ad click."
        ),
    }


class RestaurantPortalService:
    """Provides strictly read-only, single-restaurant analytics scoped to verified restaurant_id."""

    def __init__(self, settings: Settings, db_manager: DuckDBManager) -> None:
        self.settings = settings
        self.db_manager = db_manager
        self.profiles_dir = settings.resolved_profiles_dir

    def get_restaurant_identity(self, restaurant_id: str) -> Optional[Dict[str, Any]]:
        """Validate restaurant_id against clean.restaurants and return safe identity metadata."""
        rid = restaurant_id.strip()
        if not rid:
            return None
        with self.db_manager.connect(read_only=True) as conn:
            row = conn.execute(
                """
                SELECT restaurant_id, name, city, cuisine, rating
                FROM clean.restaurants
                WHERE restaurant_id = ?
                """,
                [rid],
            ).fetchone()
        if not row:
            return None
        return {
            "restaurant_id": str(row[0]),
            "name": str(row[1]),
            "city": str(row[2]),
            "cuisine": str(row[3]),
            "rating": float(row[4]) if row[4] is not None else None,
        }

    def get_restaurant_portal(self, restaurant_id: str) -> Dict[str, Any]:
        """Return strictly scoped metrics, weekly series, campaign summary, and causal guardrails."""
        rid = restaurant_id.strip()
        with self.db_manager.connect(read_only=True) as conn:
            rest_row = conn.execute(
                """
                SELECT
                    restaurant_id,
                    name,
                    city,
                    cuisine,
                    rating,
                    CAST(onboarded_at AS VARCHAR) AS onboarded_at,
                    CAST(wave_launch_date AS VARCHAR) AS wave_launch_date
                FROM clean.restaurants
                WHERE restaurant_id = ?
                """,
                [rid],
            ).fetchone()
            if not rest_row:
                raise KeyError(f"Restaurant '{rid}' not found.")

            # Overall panel totals (clean, deduplicated delivered orders & GMV, clicks, spend, impressions)
            totals_row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(delivered_orders), 0)::BIGINT AS delivered_orders,
                    ROUND(COALESCE(SUM(delivered_gmv_inr), 0.0), 2) AS delivered_gmv_inr,
                    COALESCE(SUM(ad_clicks), 0)::BIGINT AS ad_clicks,
                    ROUND(COALESCE(SUM(ad_spend_inr), 0.0), 2) AS ad_spend_inr,
                    COALESCE(SUM(impressions), 0)::BIGINT AS impressions,
                    COALESCE(SUM(viewable_impressions), 0)::BIGINT AS viewable_impressions
                FROM analytics.restaurant_week_panel
                WHERE restaurant_id = ?
                """,
                [rid],
            ).fetchone()

            # Canonical 24-hour last-click attribution (matches business_questions.py Q4 & Q6)
            attr_total_row = conn.execute(
                """
                WITH last_click_24h AS (
                    SELECT
                        o.order_id,
                        o.items_value_inr,
                        ROW_NUMBER() OVER (
                            PARTITION BY o.order_id
                            ORDER BY k.click_ts DESC, k.click_id DESC
                        ) AS rn
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                     AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                    WHERE o.restaurant_id = ?
                      AND k.restaurant_id = ?
                      AND o.is_delivered
                      AND o.customer_id IS NOT NULL
                      AND k.customer_id IS NOT NULL
                )
                SELECT
                    COUNT(*)::BIGINT AS attributed_orders_24h,
                    ROUND(COALESCE(SUM(items_value_inr), 0.0), 2) AS attributed_gmv_24h_inr
                FROM last_click_24h
                WHERE rn = 1
                """,
                [rid, rid],
            ).fetchone()

            attr_weekly_rows = conn.execute(
                """
                WITH last_click_24h AS (
                    SELECT
                        o.order_id,
                        o.dataset_week,
                        o.items_value_inr,
                        ROW_NUMBER() OVER (
                            PARTITION BY o.order_id
                            ORDER BY k.click_ts DESC, k.click_id DESC
                        ) AS rn
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                     AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                    WHERE o.restaurant_id = ?
                      AND k.restaurant_id = ?
                      AND o.is_delivered
                      AND o.customer_id IS NOT NULL
                      AND k.customer_id IS NOT NULL
                )
                SELECT
                    dataset_week,
                    COUNT(*)::BIGINT AS attributed_orders_24h,
                    ROUND(COALESCE(SUM(items_value_inr), 0.0), 2) AS attributed_gmv_24h_inr
                FROM last_click_24h
                WHERE rn = 1
                GROUP BY dataset_week
                """,
                [rid, rid],
            ).fetchall()
            attr_by_wk = {
                int(r[0]): {"orders": int(r[1]), "gmv": float(r[2])}
                for r in attr_weekly_rows
            }

            weekly_rows = conn.execute(
                """
                SELECT
                    dataset_week,
                    iso_week,
                    CAST(week_start_date AS VARCHAR) AS week_start_date,
                    delivered_orders,
                    ROUND(delivered_gmv_inr, 2) AS delivered_gmv_inr,
                    ad_clicks,
                    ROUND(ad_spend_inr, 2) AS ad_spend_inr,
                    impressions,
                    viewable_impressions,
                    is_active_campaign_week
                FROM analytics.restaurant_week_panel
                WHERE restaurant_id = ?
                ORDER BY dataset_week
                """,
                [rid],
            ).fetchall()

            camp_row = conn.execute(
                """
                SELECT
                    campaign_id,
                    objective,
                    CAST(start_date AS VARCHAR) AS start_date,
                    CAST(end_date AS VARCHAR) AS end_date,
                    campaign_duration_days,
                    cpc_bid_inr,
                    daily_budget_inr
                FROM clean.campaigns
                WHERE restaurant_id = ?
                """,
                [rid],
            ).fetchone()

        delivered_orders = int(totals_row[0])
        delivered_gmv = float(totals_row[1])
        ad_clicks = int(totals_row[2])
        ad_spend = float(totals_row[3])
        impressions = int(totals_row[4])
        viewable_impressions = int(totals_row[5])

        attr_orders = int(attr_total_row[0])
        attr_gmv = float(attr_total_row[1])

        roas = round(attr_gmv / ad_spend, 4) if ad_spend > 0 else None
        viewable_ctr = round(ad_clicks / viewable_impressions, 6) if viewable_impressions > 0 else None

        weekly_series: List[Dict[str, Any]] = []
        for r in weekly_rows:
            wk = int(r[0])
            aw = attr_by_wk.get(wk, {"orders": 0, "gmv": 0.0})
            weekly_series.append(
                {
                    "dataset_week": wk,
                    "iso_week": str(r[1]),
                    "week_start_date": str(r[2]),
                    "delivered_orders": int(r[3]),
                    "delivered_gmv_inr": float(r[4]),
                    "ad_clicks": int(r[5]),
                    "ad_spend_inr": float(r[6]),
                    "impressions": int(r[7]),
                    "viewable_impressions": int(r[8]),
                    "attributed_orders_24h": aw["orders"],
                    "attributed_gmv_24h_inr": aw["gmv"],
                    "is_active_campaign_week": bool(r[9]),
                }
            )

        campaign_info: Optional[Dict[str, Any]] = None
        if camp_row:
            end_str = str(camp_row[3])
            campaign_info = {
                "campaign_id": str(camp_row[0]),
                "objective": str(camp_row[1]),
                "start_date": str(camp_row[2]),
                "end_date": end_str,
                "duration_days": int(camp_row[4]),
                "cpc_bid_inr": float(camp_row[5]),
                "daily_budget_inr": int(camp_row[6]),
                "status": "completed_early" if end_str < "2026-10-04" else "active_through_period_end",
            }

        return {
            "restaurant": {
                "restaurant_id": str(rest_row[0]),
                "name": str(rest_row[1]),
                "city": str(rest_row[2]),
                "cuisine": str(rest_row[3]),
                "rating": float(rest_row[4]) if rest_row[4] is not None else None,
                "onboarded_at": str(rest_row[5]),
                "wave_launch_date": str(rest_row[6]),
                "participated_in_boost": campaign_info is not None,
            },
            "summary": {
                "delivered_orders": delivered_orders,
                "delivered_gmv_inr": delivered_gmv,
                "ad_spend_inr": ad_spend,
                "ad_clicks": ad_clicks,
                "impressions": impressions,
                "viewable_impressions": viewable_impressions,
                "viewable_ctr": viewable_ctr,
                "attributed_orders_24h": attr_orders,
                "attributed_gmv_24h_inr": attr_gmv,
                "click_attributed_roas": roas,
                "roas_type": "observational_24h_last_click",
            },
            "campaign": campaign_info,
            "weekly_performance": weekly_series,
            "platform_causal_context": _read_causal_summary(self.profiles_dir),
        }
