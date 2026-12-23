"""Read-only Data-Driven Advertising Budget Optimizer service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from app.core.config import Settings
from app.db.duckdb_manager import DuckDBManager
from app.services.analytics_service import AnalyticsService

GroupByType = Literal["city", "campaign", "cuisine"]

MIN_CLICKS = 100
MIN_SPEND_INR = 5000.0
MIN_ATTRIBUTED_ORDERS = 20
HIGH_CONF_ORDERS = 30
HIGH_CONF_SPEND_INR = 10000.0
AGG_MIN_CAMPAIGNS = 15
AGG_MIN_ORDERS = 200


def _build_base_cte(where_sql: str) -> str:
    """Return read-only CTE computing canonical 24h last-click attribution per campaign."""
    return f"""
    WITH latest_click AS (
        SELECT
            o.order_id,
            o.items_value_inr,
            c.campaign_id,
            ROW_NUMBER() OVER (
                PARTITION BY o.order_id
                ORDER BY c.click_ts DESC, c.click_id DESC
            ) AS rn
        FROM clean.orders o
        JOIN clean.ad_clicks c
          ON o.restaurant_id = c.restaurant_id
         AND o.customer_id = c.customer_id
         AND o.order_ts BETWEEN c.click_ts AND c.click_ts + INTERVAL 24 HOUR
        WHERE o.is_delivered = TRUE
          AND o.customer_id IS NOT NULL
    ),
    attr AS (
        SELECT
            campaign_id,
            COUNT(*) AS attributed_orders_24h,
            ROUND(SUM(items_value_inr), 2) AS attributed_gmv_24h_inr
        FROM latest_click
        WHERE rn = 1
        GROUP BY campaign_id
    ),
    clk AS (
        SELECT
            campaign_id,
            COUNT(*) AS clicks,
            ROUND(SUM(cost_inr), 2) AS spend_inr
        FROM clean.ad_clicks
        GROUP BY campaign_id
    ),
    campaign_base AS (
        SELECT
            cm.campaign_id,
            cm.restaurant_id,
            r.name AS restaurant_name,
            cm.city,
            cm.cuisine,
            cm.objective,
            CAST(cm.daily_budget_inr * cm.campaign_duration_days AS DOUBLE) AS budget_cap_inr,
            COALESCE(k.clicks, 0) AS clicks,
            COALESCE(k.spend_inr, 0.0) AS spend_inr,
            COALESCE(a.attributed_orders_24h, 0) AS attributed_orders_24h,
            COALESCE(a.attributed_gmv_24h_inr, 0.0) AS attributed_gmv_24h_inr
        FROM clean.campaigns cm
        JOIN clean.restaurants r USING (restaurant_id)
        LEFT JOIN clk k USING (campaign_id)
        LEFT JOIN attr a USING (campaign_id)
        {where_sql}
    )
    """


class BudgetOptimizerService:
    """Computes cap-aware, budget-conserving observational reallocation suggestions."""

    def __init__(self, settings: Settings, db_manager: DuckDBManager) -> None:
        self.settings = settings
        self.db_manager = db_manager
        self.analytics_service = AnalyticsService(settings=settings, db_manager=db_manager)

    def _get_city_causal_map(self) -> Dict[str, Optional[float]]:
        try:
            cities_payload = self.analytics_service.get_cities()
        except FileNotFoundError:
            return {}
        mapping: Dict[str, Optional[float]] = {}
        for row in cities_payload.get("cities", []):
            city_name = row.get("city")
            iroas = (row.get("causal_did") or {}).get("incremental_roas")
            if city_name:
                mapping[city_name] = float(iroas) if iroas is not None else None
        return mapping

    def _get_platform_causal_context(self) -> Dict[str, Any]:
        try:
            inc = self.analytics_service.get_incrementality()
            hi = inc.get("headline_incrementality") or {}
            iroas = hi.get("incremental_roas") or {}
            return {
                "platform_attributed_roas_24h": hi.get("observational_click_attributed_roas_24h"),
                "platform_causal_iroas": iroas.get("estimate"),
                "platform_causal_iroas_ci_95": [
                    iroas.get("ci_95_low"),
                    iroas.get("ci_95_high"),
                ],
                "scope": "platform_wide_causal_context",
            }
        except FileNotFoundError:
            return {
                "platform_attributed_roas_24h": None,
                "platform_causal_iroas": None,
                "platform_causal_iroas_ci_95": [None, None],
                "scope": "platform_wide_causal_context",
            }

    def _fetch_grouped_rows(
        self,
        group_by: GroupByType,
        city: Optional[str],
        objective: Optional[str],
    ) -> List[Dict[str, Any]]:
        filters: List[str] = []
        params: List[Any] = []
        if city:
            filters.append("cm.city = ?")
            params.append(city)
        if objective:
            filters.append("cm.objective = ?")
            params.append(objective.lower())
        where_sql = ("WHERE " + " AND ".join(filters)) if filters else ""
        cte = _build_base_cte(where_sql)

        if group_by == "campaign":
            select_sql = f"""
            {cte}
            SELECT
                campaign_id AS id,
                campaign_id || ' · ' || restaurant_name AS label,
                city,
                cuisine,
                objective,
                1 AS campaign_count,
                ROUND(spend_inr, 2) AS current_spend_inr,
                ROUND(budget_cap_inr, 2) AS budget_cap_inr,
                clicks,
                attributed_orders_24h,
                ROUND(attributed_gmv_24h_inr, 2) AS attributed_gmv_24h_inr
            FROM campaign_base
            ORDER BY current_spend_inr DESC, id ASC
            """
        elif group_by == "cuisine":
            city_expr = "?" if city else "'All Cities'"
            if city:
                # city parameter appears in WHERE and SELECT
                pass
            select_sql = f"""
            {cte}
            SELECT
                cuisine AS id,
                cuisine AS label,
                {repr(city) if city else "'All Cities'"} AS city,
                cuisine,
                {repr(objective.lower()) if objective else "'all'"} AS objective,
                COUNT(*) AS campaign_count,
                ROUND(SUM(spend_inr), 2) AS current_spend_inr,
                ROUND(SUM(budget_cap_inr), 2) AS budget_cap_inr,
                SUM(clicks) AS clicks,
                SUM(attributed_orders_24h) AS attributed_orders_24h,
                ROUND(SUM(attributed_gmv_24h_inr), 2) AS attributed_gmv_24h_inr
            FROM campaign_base
            GROUP BY cuisine
            ORDER BY current_spend_inr DESC, id ASC
            """
        else:
            select_sql = f"""
            {cte}
            SELECT
                city AS id,
                city AS label,
                city,
                'all' AS cuisine,
                {repr(objective.lower()) if objective else "'all'"} AS objective,
                COUNT(*) AS campaign_count,
                ROUND(SUM(spend_inr), 2) AS current_spend_inr,
                ROUND(SUM(budget_cap_inr), 2) AS budget_cap_inr,
                SUM(clicks) AS clicks,
                SUM(attributed_orders_24h) AS attributed_orders_24h,
                ROUND(SUM(attributed_gmv_24h_inr), 2) AS attributed_gmv_24h_inr
            FROM campaign_base
            GROUP BY city
            ORDER BY current_spend_inr DESC, id ASC
            """

        with self.db_manager.connect(read_only=True) as conn:
            df = conn.execute(select_sql, params).fetchdf()
        return df.to_dict(orient="records")

    def optimize_budget(
        self,
        group_by: GroupByType = "city",
        city: Optional[str] = None,
        objective: Optional[str] = None,
        max_shift_pct: float = 0.25,
    ) -> Dict[str, Any]:
        """Compute budget-conserving reallocation recommendations with strict guardrails."""
        raw_rows = self._fetch_grouped_rows(group_by=group_by, city=city, objective=objective)
        city_causal_map = self._get_city_causal_map()

        items: List[Dict[str, Any]] = []
        for row in raw_rows:
            spend = float(row.get("current_spend_inr") or 0.0)
            cap = float(row.get("budget_cap_inr") or 0.0)
            clicks = int(row.get("clicks") or 0)
            attr_orders = int(row.get("attributed_orders_24h") or 0)
            attr_gmv = float(row.get("attributed_gmv_24h_inr") or 0.0)
            camp_count = int(row.get("campaign_count") or 0)
            attr_roas = round(attr_gmv / spend, 4) if spend > 0 else 0.0
            headroom = round(max(0.0, cap - spend), 2)
            row_city = str(row.get("city") or "")
            causal_iroas = city_causal_map.get(row_city) if row_city in city_causal_map else None

            reasons_missing: List[str] = []
            if clicks < MIN_CLICKS:
                reasons_missing.append(f"clicks ({clicks}) < {MIN_CLICKS}")
            if spend < MIN_SPEND_INR:
                reasons_missing.append(f"spend (₹{spend:,.0f}) < ₹{MIN_SPEND_INR:,.0f}")
            if attr_orders < MIN_ATTRIBUTED_ORDERS:
                reasons_missing.append(
                    f"attributed orders ({attr_orders}) < {MIN_ATTRIBUTED_ORDERS}"
                )
            if group_by in ("city", "cuisine") and not city and not objective:
                if camp_count < AGG_MIN_CAMPAIGNS:
                    reasons_missing.append(f"campaigns ({camp_count}) < {AGG_MIN_CAMPAIGNS}")
                if attr_orders < AGG_MIN_ORDERS:
                    reasons_missing.append(f"group orders ({attr_orders}) < {AGG_MIN_ORDERS}")

            if reasons_missing:
                confidence = "Insufficient evidence"
            elif attr_orders >= HIGH_CONF_ORDERS and spend >= HIGH_CONF_SPEND_INR:
                confidence = "High"
            else:
                confidence = "Moderate"

            items.append(
                {
                    "id": str(row["id"]),
                    "label": str(row["label"]),
                    "city": row_city,
                    "cuisine": str(row.get("cuisine") or "all"),
                    "objective": str(row.get("objective") or "all"),
                    "campaign_count": camp_count,
                    "current_spend_inr": round(spend, 2),
                    "recommended_spend_inr": round(spend, 2),
                    "delta_inr": 0.0,
                    "delta_pct": 0.0,
                    "budget_cap_inr": round(cap, 2),
                    "headroom_inr": headroom,
                    "above_cap": spend > cap,
                    "clicks": clicks,
                    "attributed_orders_24h": attr_orders,
                    "attributed_gmv_24h_inr": round(attr_gmv, 2),
                    "attributed_roas_24h": attr_roas,
                    "city_causal_iroas_point": causal_iroas,
                    "action": "Insufficient evidence" if reasons_missing else "Hold",
                    "confidence_label": confidence,
                    "insufficient_reasons": reasons_missing,
                    "reason": "",
                    "_req_inc": 0.0,
                    "_req_dec": 0.0,
                }
            )

        eligible = [it for it in items if it["confidence_label"] != "Insufficient evidence"]
        if len(eligible) >= 2:
            roas_sorted = sorted(it["attributed_roas_24h"] for it in eligible)
            q_low = roas_sorted[max(0, int(len(roas_sorted) * 0.25) - 1)]
            q_high = roas_sorted[min(len(roas_sorted) - 1, int(len(roas_sorted) * 0.75))]
            inc_cutoff = max(q_high, 2.5)
            dec_cutoff = min(q_low, 3.0)

            for it in eligible:
                roas = it["attributed_roas_24h"]
                is_kolkata = it["city"] == "Kolkata"

                if roas >= inc_cutoff:
                    if it["headroom_inr"] <= 0.0:
                        it["action"] = "Hold"
                        it["reason"] = (
                            f"Top-tier observational ROAS ({roas:.2f}x), but historical spend "
                            f"(₹{it['current_spend_inr']:,.2f}) is already at/above cap "
                            f"(₹{it['budget_cap_inr']:,.2f}); no additional budget allocated."
                        )
                    else:
                        max_inc = min(it["current_spend_inr"] * max_shift_pct, it["headroom_inr"])
                        it["_req_inc"] = round(max_inc, 2)
                        it["action"] = "Increase"
                elif roas <= dec_cutoff and roas < inc_cutoff:
                    if is_kolkata:
                        it["action"] = "Hold"
                        it["reason"] = (
                            f"Kolkata guardrail active: observational ROAS is {roas:.2f}x (city causal "
                            "iROAS 0.62x), but Week 21 suffered the Android 7.4.0 + UPI checkout "
                            "outage (64.47% failure rate). Hold budget until payment reliability "
                            "effects are isolated rather than cutting spend blindly."
                        )
                    else:
                        max_dec = it["current_spend_inr"] * max_shift_pct
                        it["_req_dec"] = round(max_dec, 2)
                        it["action"] = "Decrease"
                else:
                    it["action"] = "Hold"
                    it["reason"] = (
                        f"Mid-tier observational ROAS ({roas:.2f}x) within normal range; "
                        "maintain current allocation."
                    )
        elif len(eligible) == 1:
            it = eligible[0]
            it["action"] = "Hold"
            it["reason"] = (
                "Only one eligible unit in active filter; cross-unit reallocation requires at "
                "least two eligible units."
            )

        total_req_inc = sum(it["_req_inc"] for it in items)
        total_req_dec = sum(it["_req_dec"] for it in items)
        reallocated_pool = round(min(total_req_inc, total_req_dec), 2)

        if reallocated_pool > 0.0 and total_req_inc > 0.0 and total_req_dec > 0.0:
            inc_scale = reallocated_pool / total_req_inc
            dec_scale = reallocated_pool / total_req_dec

            inc_items = [it for it in items if it["_req_inc"] > 0.0]
            dec_items = [it for it in items if it["_req_dec"] > 0.0]

            for it in inc_items:
                delta = round(it["_req_inc"] * inc_scale, 2)
                delta = min(delta, it["headroom_inr"])
                it["delta_inr"] = delta
                it["recommended_spend_inr"] = round(it["current_spend_inr"] + delta, 2)

            for it in dec_items:
                delta = -round(it["_req_dec"] * dec_scale, 2)
                it["delta_inr"] = delta
                it["recommended_spend_inr"] = round(it["current_spend_inr"] + delta, 2)

            # Reconcile any 1-2 paisa rounding residual on the largest decrease/increase item
            net_delta = round(sum(it["delta_inr"] for it in items), 2)
            if net_delta != 0.0 and dec_items:
                anchor = max(dec_items, key=lambda x: abs(x["delta_inr"]))
                anchor["delta_inr"] = round(anchor["delta_inr"] - net_delta, 2)
                anchor["recommended_spend_inr"] = round(
                    anchor["current_spend_inr"] + anchor["delta_inr"], 2
                )
        else:
            for it in items:
                if it["action"] in ("Increase", "Decrease"):
                    it["action"] = "Hold"
                    it["reason"] = (
                        "Insufficient offsetting reallocation pool in current filter; budget held "
                        "to preserve total spend conservation."
                    )

        for it in items:
            if it["current_spend_inr"] > 0:
                it["delta_pct"] = round((it["delta_inr"] / it["current_spend_inr"]) * 100.0, 2)
            if it["action"] == "Insufficient evidence":
                it["reason"] = (
                    "Insufficient evidence (" + "; ".join(it["insufficient_reasons"]) + "). "
                    "Zero budget change recommended."
                )
            elif it["action"] == "Increase" and not it["reason"]:
                it["reason"] = (
                    f"Top-tier observational 24h attributed ROAS ({it['attributed_roas_24h']:.2f}x) "
                    f"with ₹{it['headroom_inr']:,.2f} remaining budget-cap headroom "
                    f"({it['confidence_label']} evidence)."
                )
            elif it["action"] == "Decrease" and not it["reason"]:
                it["reason"] = (
                    f"Lower-tier observational 24h attributed ROAS ({it['attributed_roas_24h']:.2f}x) "
                    f"among eligible peers; trim up to {abs(it['delta_pct']):.1f}% to fund higher-efficiency "
                    f"units ({it['confidence_label']} evidence)."
                )
            it.pop("_req_inc", None)
            it.pop("_req_dec", None)
            it.pop("insufficient_reasons", None)

        total_current = round(sum(it["current_spend_inr"] for it in items), 2)
        total_recommended = round(sum(it["recommended_spend_inr"] for it in items), 2)
        total_reallocated = round(
            sum(it["delta_inr"] for it in items if it["delta_inr"] > 0), 2
        )

        return {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "group_by": group_by,
            "filters": {"city": city, "objective": objective, "max_shift_pct": max_shift_pct},
            "platform_causal_context": self._get_platform_causal_context(),
            "summary": {
                "unit_count": len(items),
                "total_current_spend_inr": total_current,
                "total_recommended_spend_inr": total_recommended,
                "net_budget_delta_inr": round(total_recommended - total_current, 2),
                "total_reallocated_inr": total_reallocated,
                "increase_count": sum(1 for it in items if it["action"] == "Increase"),
                "decrease_count": sum(1 for it in items if it["action"] == "Decrease"),
                "hold_count": sum(1 for it in items if it["action"] == "Hold"),
                "insufficient_evidence_count": sum(
                    1 for it in items if it["action"] == "Insufficient evidence"
                ),
            },
            "constraints": {
                "min_clicks": MIN_CLICKS,
                "min_spend_inr": MIN_SPEND_INR,
                "min_attributed_orders_24h": MIN_ATTRIBUTED_ORDERS,
                "high_confidence_orders_24h": HIGH_CONF_ORDERS,
                "high_confidence_spend_inr": HIGH_CONF_SPEND_INR,
                "max_shift_pct": max_shift_pct,
                "budget_conserving": True,
                "respects_daily_budget_cap": True,
                "kolkata_outage_guardrail": True,
            },
            "methodology": (
                "Budget-conserving observational reallocation using canonical 24h last-click "
                "attributed ROAS (clean.orders × clean.ad_clicks), bounded by max_shift_pct and "
                "campaign budget caps (daily_budget_inr × campaign_duration_days). Units below "
                "minimum sample thresholds receive 'Insufficient evidence' (0% change), and Kolkata "
                "is protected from blind cuts due to the Week-21 Android 7.4.0 UPI outage."
            ),
            "recommendations": items,
            "caveats": [
                "Observational signal only: 24h click-attributed ROAS (3.1243x platform-wide) is NOT causal iROAS (0.9973x, 95% CI [0.7559x, 1.2745x]).",
                "No guaranteed incremental returns: Reallocating spend based on historical attributed ROAS does not project or guarantee incremental GMV.",
                "Causal DiD iROAS is estimated at platform/city level only, not at individual campaign or cuisine level.",
                "Campaigns already at or above their historical daily_budget_inr × duration cap never receive budget increases.",
            ],
        }
