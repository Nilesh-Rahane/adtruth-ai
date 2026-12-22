"""Service layer serving AdTruth AI analytics API endpoints from DuckDB and persisted artifacts."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List

import duckdb

from app.core.config import Settings
from app.db.duckdb_manager import DuckDBManager
from app.semantic.loader import evaluate_all_metrics, load_semantic_layer
from app.services.anomaly_alerts import compute_anomaly_alerts
from app.services.week21_decomposition import compute_week21_gmv_decomposition

logger = logging.getLogger(__name__)


def _query_records(conn: duckdb.DuckDBPyConnection, sql: str) -> List[Dict[str, Any]]:
    df = conn.execute(sql).fetchdf()
    if df.empty:
        return []
    return json.loads(df.to_json(orient="records", date_format="iso"))


def _read_json_if_exists(path: Path) -> Dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


class AnalyticsService:
    """Queries DuckDB `clean` / `analytics` schemas and persisted causal outputs."""

    def __init__(self, settings: Settings, db_manager: DuckDBManager) -> None:
        self.settings = settings
        self.db_manager = db_manager
        self.profiles_dir = settings.resolved_profiles_dir

    def _require_causal(self) -> Dict[str, Any]:
        data = _read_json_if_exists(self.profiles_dir / "causal_results.json")
        if data is None:
            raise FileNotFoundError(
                "causal_results.json not found. Run `python scripts/run_analytics.py` first."
            )
        return data

    def _require_questions(self) -> Dict[str, Any]:
        data = _read_json_if_exists(self.profiles_dir / "business_questions.json")
        if data is None:
            raise FileNotFoundError(
                "business_questions.json not found. Run `python scripts/run_analytics.py` first."
            )
        return data

    def get_overview(
        self,
        city: str | None = None,
        start_week: int = 1,
        end_week: int = 26,
        objective: str | None = None,
    ) -> Dict[str, Any]:
        layer = load_semantic_layer()
        metrics_list = evaluate_all_metrics(self.db_manager)
        metrics_by_key = {m["metric"]: m for m in metrics_list}

        where_clauses = ["dataset_week BETWEEN ? AND ?"]
        params: List[Any] = [start_week, end_week]
        if city:
            where_clauses.append("city = ?")
            params.append(city)
        if objective:
            # When filtering by objective, keep campaigns with that objective (and show their orders/spend)
            where_clauses.append("campaign_objective = ?")
            params.append(objective.lower())
        where_sql = " AND ".join(where_clauses)

        with self.db_manager.connect(read_only=True) as conn:
            df_sum = conn.execute(
                f"""
                SELECT
                    SUM(total_order_attempts)::BIGINT AS unique_order_attempts,
                    SUM(delivered_orders)::BIGINT AS delivered_orders,
                    ROUND(SUM(delivered_gmv_inr), 2) AS filtered_delivered_gmv_inr,
                    ROUND(SUM(ad_spend_inr), 2) AS filtered_ad_spend_inr,
                    COUNT(DISTINCT restaurant_id)::BIGINT AS total_restaurants,
                    COUNT(DISTINCT restaurant_id) FILTER (WHERE ever_treated)::BIGINT AS boost_restaurants,
                    COUNT(DISTINCT campaign_id) FILTER (WHERE campaign_id IS NOT NULL)::BIGINT AS total_campaigns,
                    SUM(ad_clicks)::BIGINT AS total_clicks,
                    SUM(impressions)::BIGINT AS total_served_impressions,
                    SUM(viewable_impressions)::BIGINT AS total_viewable_impressions
                FROM analytics.restaurant_week_panel
                WHERE {where_sql}
                """,
                params,
            ).fetchdf()
            summary = json.loads(df_sum.to_json(orient="records", date_format="iso"))[0]

            df_trend = conn.execute(
                f"""
                SELECT
                    dataset_week,
                    iso_week,
                    MIN(week_start_date) AS week_start,
                    MAX(week_end_date) AS week_end,
                    SUM(delivered_orders)::BIGINT AS delivered_orders,
                    ROUND(SUM(delivered_gmv_inr), 2) AS delivered_gmv_inr,
                    ROUND(SUM(ad_spend_inr), 2) AS ad_spend_inr,
                    SUM(ad_clicks)::BIGINT AS ad_clicks,
                    SUM(viewable_impressions)::BIGINT AS viewable_impressions,
                    BOOL_OR(is_kolkata_v740_city_week) AS has_kolkata_v740_incident
                FROM analytics.restaurant_week_panel
                WHERE {where_sql}
                GROUP BY dataset_week, iso_week
                ORDER BY dataset_week
                """,
                params,
            ).fetchdf()
            weekly_trend = json.loads(df_trend.to_json(orient="records", date_format="iso"))

        causal = _read_json_if_exists(self.profiles_dir / "causal_results.json")
        inc_summary = causal.get("headline_incrementality") if causal else None
        is_filtered = bool(city or objective or start_week != 1 or end_week != 26)

        return {
            "period": layer["global_conventions"]["dataset_period"],
            "week_convention": layer["global_conventions"]["week_definition"]["canonical"],
            "applied_filters": {
                "city": city,
                "start_week": start_week,
                "end_week": end_week,
                "objective": objective,
                "is_filtered": is_filtered,
            },
            "summary": summary,
            "semantic_metrics": metrics_by_key,
            "causal_incrementality": inc_summary,
            "weekly_trend": weekly_trend,
            "definitions": {
                "gmv": layer["metrics"]["gmv"]["business_definition"].strip(),
                "ctr": layer["metrics"]["ctr"]["business_definition"].strip(),
                "click_attributed_roas": layer["metrics"]["click_attributed_roas"]["business_definition"].strip(),
                "incremental_roas": layer["metrics"]["incremental_roas"]["business_definition"].strip(),
            },
            "caveats": [
                "Observational 24h last-click ROAS includes organic/repeat buyers and overstates true causal incrementality.",
                "Dataset week 21 (2026-W35, Aug 24-30) reflects a Kolkata-only Android 7.4.0 UPI payment failure outage.",
                "All revenue figures use pre-discount delivered items_value_inr (INR).",
                "When filters are applied, KPI summary/trend reflect the filtered slice while headline causal DiD ROAS remains the full-panel estimate unless viewing city-specific results.",
            ],
        }

    def get_reports(self) -> Dict[str, Any]:
        allowed_docs = [
            ("incrementality_report.md", "Incrementality Report", "Causal DiD headline findings, CIs, wave & city breakdown"),
            ("causal_methodology.md", "Causal Methodology", "Panel design, Callaway & Sant'Anna estimator, selection diagnostics"),
            ("robustness_report.md", "Robustness & Sensitivity", "TWFE, IPW, PSM, and Kolkata Android 7.4.0 sensitivity"),
            ("business_question_answers.md", "15 Business Questions", "SQL logic, filters, caveats, and verified answers"),
            ("data_quality_report.md", "Data Quality Audit", "All 8 anomaly audits and raw-vs-clean reconciliation"),
            ("cleaning_decisions.md", "Cleaning Decisions Log", "Audit-trail decision register (CD-01 through CD-09)"),
            ("metric_definitions.md", "Metric Definitions", "Semantic layer catalog resolving metric_spec.md"),
        ]
        docs_dir = self.settings.docs_dir
        reports: List[Dict[str, Any]] = []
        for filename, title, description in allowed_docs:
            p = docs_dir / filename
            if p.is_file():
                reports.append(
                    {
                        "id": filename.replace(".md", ""),
                        "filename": filename,
                        "title": title,
                        "description": description,
                        "size_bytes": p.stat().st_size,
                        "content": p.read_text(encoding="utf-8"),
                    }
                )
        return {"report_count": len(reports), "reports": reports}

    def get_cities(self) -> Dict[str, Any]:
        with self.db_manager.connect(read_only=True) as conn:
            city_rows = _query_records(
                conn,
                """
                WITH orders_c AS (
                    SELECT
                        city,
                        COUNT(*) AS total_attempts,
                        COUNT(*) FILTER (WHERE is_delivered) AS delivered_orders,
                        COUNT(*) FILTER (WHERE is_cancelled) AS cancelled_orders,
                        COUNT(*) FILTER (WHERE is_payment_failed) AS payment_failed_orders,
                        ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered), 2) AS delivered_gmv_inr,
                        ROUND(AVG(items_value_inr) FILTER (WHERE is_delivered), 2) AS aov_inr
                    FROM clean.orders
                    GROUP BY city
                ),
                ads_c AS (
                    SELECT
                        city,
                        COUNT(*) AS ad_clicks,
                        ROUND(SUM(cost_inr), 2) AS ad_spend_inr
                    FROM clean.ad_clicks
                    GROUP BY city
                ),
                impr_c AS (
                    SELECT
                        city,
                        SUM(impressions) AS served_impressions,
                        SUM(viewable_impressions) AS viewable_impressions
                    FROM clean.ad_impressions
                    GROUP BY city
                ),
                camp_c AS (
                    SELECT
                        r.city,
                        MIN(r.wave_launch_date) AS wave_launch_date,
                        BOOL_OR(r.is_wave_1_city) AS is_wave_1_city,
                        COUNT(*) AS total_restaurants,
                        COUNT(c.campaign_id) AS boost_restaurants
                    FROM clean.restaurants r
                    LEFT JOIN clean.campaigns c USING (restaurant_id)
                    GROUP BY r.city
                )
                SELECT
                    o.city,
                    cmp.is_wave_1_city,
                    cmp.wave_launch_date,
                    cmp.total_restaurants,
                    cmp.boost_restaurants,
                    o.delivered_orders,
                    o.delivered_gmv_inr,
                    o.aov_inr,
                    CAST(o.cancelled_orders AS DOUBLE) / NULLIF(o.total_attempts, 0) AS cancellation_rate,
                    CAST(o.payment_failed_orders AS DOUBLE) / NULLIF(o.total_attempts, 0) AS payment_failure_rate,
                    COALESCE(a.ad_spend_inr, 0.0) AS ad_spend_inr,
                    COALESCE(a.ad_clicks, 0) AS ad_clicks,
                    COALESCE(i.served_impressions, 0) AS served_impressions,
                    COALESCE(i.viewable_impressions, 0) AS viewable_impressions,
                    CAST(COALESCE(a.ad_clicks, 0) AS DOUBLE) / NULLIF(i.viewable_impressions, 0) AS ctr_viewable,
                    CAST(COALESCE(a.ad_clicks, 0) AS DOUBLE) / NULLIF(i.served_impressions, 0) AS ctr_served
                FROM orders_c o
                JOIN camp_c cmp ON o.city = cmp.city
                LEFT JOIN ads_c a ON o.city = a.city
                LEFT JOIN impr_c i ON o.city = i.city
                ORDER BY o.delivered_gmv_inr DESC
                """,
            )

        causal = _read_json_if_exists(self.profiles_dir / "causal_results.json")
        het_map = (
            {r["city"]: r for r in causal.get("city_heterogeneity", [])}
            if causal
            else {}
        )
        for row in city_rows:
            row["causal_did"] = het_map.get(row["city"])

        return {
            "city_count": len(city_rows),
            "cities": city_rows,
            "definitions": {
                "ctr_viewable": "ad_clicks / viewable_impressions (canonical)",
                "ctr_served": "ad_clicks / served_impressions (alternative)",
                "causal_did": "Within-city Callaway & Sant'Anna (2021) ATT comparing treated vs never-treated restaurants in the same city.",
            },
            "caveats": [
                "Legacy city aliases (Bangalore, Bombay, Calcutta, New Delhi) are standardized to canonical names.",
                "City-level causal estimates have smaller sample sizes (~41-53 treated restaurants/city) and wider confidence intervals than the pooled estimate.",
            ],
        }

    def get_campaigns(self, limit: int = 50, city: str | None = None, objective: str | None = None) -> Dict[str, Any]:
        filters: List[str] = []
        params: List[Any] = []
        if city:
            filters.append("c.city = ?")
            params.append(city)
        if objective:
            filters.append("c.objective = ?")
            params.append(objective.lower())
        where_sql = ("WHERE " + " AND ".join(filters)) if filters else ""

        with self.db_manager.connect(read_only=True) as conn:
            summary = _query_records(
                conn,
                f"""
                SELECT
                    COUNT(*) AS campaign_count,
                    COUNT(*) FILTER (WHERE c.objective = 'orders') AS orders_objective_count,
                    COUNT(*) FILTER (WHERE c.objective = 'visibility') AS visibility_objective_count,
                    COUNT(*) FILTER (WHERE c.end_date < DATE '2026-10-04') AS ended_early_count,
                    ROUND(AVG(c.campaign_duration_days), 1) AS avg_duration_days,
                    ROUND(AVG(c.cpc_bid_inr), 2) AS avg_cpc_bid_inr,
                    ROUND(AVG(c.daily_budget_inr), 2) AS avg_daily_budget_inr
                FROM clean.campaigns c
                {where_sql}
                """,
                # DuckDB fetchdf doesn't accept params inside helper, pass below if needed
            ) if not params else []

            if params:
                df_sum = conn.execute(
                    f"""
                    SELECT
                        COUNT(*) AS campaign_count,
                        COUNT(*) FILTER (WHERE c.objective = 'orders') AS orders_objective_count,
                        COUNT(*) FILTER (WHERE c.objective = 'visibility') AS visibility_objective_count,
                        COUNT(*) FILTER (WHERE c.end_date < DATE '2026-10-04') AS ended_early_count,
                        ROUND(AVG(c.campaign_duration_days), 1) AS avg_duration_days,
                        ROUND(AVG(c.cpc_bid_inr), 2) AS avg_cpc_bid_inr,
                        ROUND(AVG(c.daily_budget_inr), 2) AS avg_daily_budget_inr
                    FROM clean.campaigns c
                    {where_sql}
                    """,
                    params,
                ).fetchdf()
                summary = json.loads(df_sum.to_json(orient="records", date_format="iso"))

            df_list = conn.execute(
                f"""
                WITH click_stats AS (
                    SELECT
                        campaign_id,
                        COUNT(*) AS clicks,
                        ROUND(SUM(cost_inr), 2) AS spend_inr,
                        COUNT(*) FILTER (WHERE is_pre_campaign_start) AS pre_start_clicks
                    FROM clean.ad_clicks
                    GROUP BY campaign_id
                ),
                impr_stats AS (
                    SELECT
                        campaign_id,
                        SUM(impressions) AS served_impressions,
                        SUM(viewable_impressions) AS viewable_impressions,
                        COUNT(*) FILTER (WHERE is_pre_campaign_start) AS pre_start_impression_days
                    FROM clean.ad_impressions
                    GROUP BY campaign_id
                )
                SELECT
                    c.campaign_id,
                    c.restaurant_id,
                    c.city,
                    c.cuisine,
                    c.objective,
                    c.start_date,
                    c.end_date,
                    c.campaign_duration_days,
                    c.cpc_bid_inr,
                    c.daily_budget_inr,
                    COALESCE(k.clicks, 0) AS clicks,
                    COALESCE(k.spend_inr, 0.0) AS spend_inr,
                    COALESCE(k.pre_start_clicks, 0) AS pre_start_clicks,
                    COALESCE(i.served_impressions, 0) AS served_impressions,
                    COALESCE(i.viewable_impressions, 0) AS viewable_impressions,
                    COALESCE(i.pre_start_impression_days, 0) AS pre_start_impression_days,
                    CAST(COALESCE(k.clicks, 0) AS DOUBLE) / NULLIF(i.viewable_impressions, 0) AS ctr_viewable
                FROM clean.campaigns c
                LEFT JOIN click_stats k ON c.campaign_id = k.campaign_id
                LEFT JOIN impr_stats i ON c.campaign_id = i.campaign_id
                {where_sql}
                ORDER BY spend_inr DESC
                LIMIT ?
                """,
                [*params, limit],
            ).fetchdf()
            campaigns = json.loads(df_list.to_json(orient="records", date_format="iso"))

        return {
            "summary": summary[0] if summary else {},
            "returned_count": len(campaigns),
            "filters": {"city": city, "objective": objective, "limit": limit},
            "campaigns": campaigns,
            "definitions": {
                "active_campaign": "date BETWEEN start_date AND end_date",
                "spend_inr": "Total billed CPC click cost across clean.ad_clicks (incl. pre-start clicks flagged separately).",
            },
            "caveats": [
                "229 of 411 campaigns recorded 1-3 days of pre-campaign-start impressions/clicks (368 clicks, INR 3,560.54 total).",
                "77 campaigns ended before 2026-10-04; causal engine accounts for active vs post-end weeks separately.",
            ],
        }

    def get_incrementality(self) -> Dict[str, Any]:
        causal = self._require_causal()
        return {
            **causal,
            "definitions": {
                "incremental_orders": "SUM_{g,t active} N_{g,t} * ATT_orders(g,t) from within-city Callaway & Sant'Anna (2021) DiD.",
                "incremental_gmv": "SUM_{g,t active} N_{g,t} * ATT_gmv(g,t) in delivered items_value_inr.",
                "incremental_roas": "incremental_gmv / ad_spend_in_eval_cells (95% CI from aligned restaurant cluster bootstrap).",
                "observational_click_attributed_roas": "24h last-click delivered items_value_inr / total ad_spend (kept strictly separate from causal ROAS).",
            },
            "caveats": [
                "Restaurants self-selected into Boost (avg +0.33 rating, +24% pre-period orders vs never-treated).",
                "Always inspect pre-trend Wald test p-values, confidence intervals, and Kolkata sensitivity before business decisions.",
            ],
        }

    def get_anomalies(self) -> Dict[str, Any]:
        audit = _read_json_if_exists(self.profiles_dir / "data_audit.json")
        validation = _read_json_if_exists(self.profiles_dir / "validation_report.json")
        causal = _read_json_if_exists(self.profiles_dir / "causal_results.json")
        if audit is None or validation is None or causal is None:
            raise FileNotFoundError(
                "Required anomaly audit artifacts not found in profiles_dir."
            )
        with self.db_manager.connect(read_only=True) as conn:
            week21_decomp = compute_week21_gmv_decomposition(conn)
            anomaly_alerts = compute_anomaly_alerts(conn, week21_decomp=week21_decomp)
        return {
            "audit_findings": audit.get("findings"),
            "validation_summary": {
                "all_passed": validation["all_passed"],
                "passed_count": validation["passed_count"],
                "warn_count": validation["warn_count"],
                "fail_count": validation["fail_count"],
            },
            "kolkata_causal_sensitivity": causal.get("kolkata_sensitivity"),
            "week21_gmv_decomposition": week21_decomp,
            "anomaly_alerts": anomaly_alerts,
            "caveats": [
                "All source CSV anomalies are preserved in `raw.*` and flagged (not silently deleted) in `clean.*`, except reconciled duplicate `order_id` rows archived in `clean.orders_rejected_duplicates`.",
                "Kolkata Android 7.4.0 UPI failure outage occurred in dataset week 21 (ISO 2026-W35, Aug 24-29 2026).",
            ],
        }

    def get_questions(self, question_id: int | None = None) -> Dict[str, Any]:
        data = self._require_questions()
        if question_id is not None:
            matched = [q for q in data["questions"] if q["id"] == question_id]
            if not matched:
                raise KeyError(f"Question ID {question_id} not found (valid range: 1..15).")
            return {
                "period": data["period"],
                "source_schema": data["source_schema"],
                "question": matched[0],
            }
        return data
