"""Page 2: Campaign Performance for AdTruth AI Streamlit."""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.api_client import AdTruthApiClient, ApiClientError
from src.formatters import format_inr, format_number, format_pct
from src.theme import BLUE_600, NAVY_900, TEAL_600, apply_plotly_theme, render_kpi_card, render_page_header


def render(client: AdTruthApiClient) -> None:
    render_page_header(
        "Campaign Performance",
        "Boost campaign spend, objective mix, duration/early-termination metrics, city breakdown, and schedule-integrity flags.",
    )

    try:
        cities_payload = client.cities()
        cities_data: List[Dict[str, Any]] = cities_payload.get("cities") or []
        city_names = ["All Cities"] + sorted([c["city"] for c in cities_data if c.get("city")])
    except ApiClientError as exc:
        cities_data = []
        city_names = ["All Cities"]
        st.warning(f"City summary unavailable: {exc}")

    with st.container(border=True):
        c1, c2, c3 = st.columns([2, 2, 1.5])
        sel_city = c1.selectbox("City Filter", city_names, key="cmp_city")
        sel_obj = c2.selectbox("Objective Filter", ["All Objectives", "orders", "visibility"], key="cmp_obj")
        limit = int(c3.number_input("Top N Campaigns", min_value=10, max_value=500, value=100, step=10, key="cmp_lim"))

    try:
        data = client.campaigns(
            limit=limit,
            city=None if sel_city == "All Cities" else sel_city,
            objective=None if sel_obj == "All Objectives" else sel_obj,
        )
    except ApiClientError as exc:
        st.error(f"Unable to load Campaign Performance: {exc}")
        return

    summary = data.get("summary") or {}
    campaigns: List[Dict[str, Any]] = data.get("campaigns") or []

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "Campaigns in Scope",
            format_number(summary.get("campaign_count")),
            f"Orders: {format_number(summary.get('orders_objective_count'))} · Visibility: {format_number(summary.get('visibility_objective_count'))}",
        )
    with k2:
        render_kpi_card(
            "Ended Early (< 2026-10-04)",
            format_number(summary.get("ended_early_count")),
            "Excluded from primary active-cell post-end weeks",
        )
    with k3:
        render_kpi_card(
            "Avg Duration",
            f"{format_number(summary.get('avg_duration_days'), 1)} days",
            f"Avg Daily Budget {format_inr(summary.get('avg_daily_budget_inr'), 0)}",
        )
    with k4:
        render_kpi_card(
            "Avg CPC Bid",
            format_inr(summary.get("avg_cpc_bid_inr"), 2),
            f"Showing top {len(campaigns)} by spend",
        )

    st.markdown("<div style='height:0.75rem'></div>", unsafe_allow_html=True)

    col_l, col_r = st.columns([1.0, 1.6])
    with col_l:
        obj_counts = {
            "Orders Objective": summary.get("orders_objective_count") or 0,
            "Visibility Objective": summary.get("visibility_objective_count") or 0,
        }
        fig_obj = go.Figure(
            data=[
                go.Pie(
                    labels=list(obj_counts.keys()),
                    values=list(obj_counts.values()),
                    hole=0.52,
                    marker=dict(colors=[NAVY_900, TEAL_600]),
                )
            ]
        )
        fig_obj = apply_plotly_theme(fig_obj, title="Campaign Objective Mix", height=360)
        st.plotly_chart(fig_obj, use_container_width=True)

    with col_r:
        if campaigns:
            top12 = pd.DataFrame(campaigns[:12]).sort_values("spend_inr", ascending=True)
            fig_top = px.bar(
                top12,
                x="spend_inr",
                y="campaign_id",
                color="objective",
                orientation="h",
                color_discrete_map={"orders": NAVY_900, "visibility": TEAL_600},
                hover_data=["city", "clicks", "pre_start_clicks"],
            )
            fig_top = apply_plotly_theme(fig_top, title="Top 12 Campaigns by Ad Spend (₹)", height=360)
            fig_top.update_xaxes(title="Ad Spend (₹)")
            fig_top.update_yaxes(title="Campaign ID")
            st.plotly_chart(fig_top, use_container_width=True)

    # City-level campaign performance
    if cities_data:
        st.subheader("City-Level Campaign Performance (Full Panel)")
        df_cities = pd.DataFrame(
            [
                {
                    "City": c.get("city"),
                    "Wave": "Wave 1" if c.get("is_wave_1_city") else "Wave 2",
                    "Boost Restaurants": c.get("boost_restaurants"),
                    "Ad Spend (₹)": c.get("ad_spend_inr"),
                    "Ad Clicks": c.get("ad_clicks"),
                    "Viewable CTR": format_pct(c.get("ctr_viewable")),
                    "Served CTR": format_pct(c.get("ctr_served")),
                }
                for c in cities_data
            ]
        ).sort_values("Ad Spend (₹)", ascending=False)
        st.dataframe(df_cities, use_container_width=True, hide_index=True)

    # Pre-start clicks / impressions audit flags
    st.subheader("Pre-Start Clicks & Impressions Integrity Flags")
    if campaigns:
        df_c = pd.DataFrame(campaigns)
        flagged = df_c[(df_c["pre_start_clicks"] > 0) | (df_c["pre_start_impression_days"] > 0)]
        if not flagged.empty:
            st.warning(
                f"{len(flagged)} of {len(df_c)} returned campaigns have pre-start clicks or pre-start impression days "
                "before their official `start_date`."
            )
            cols = [
                "campaign_id",
                "restaurant_id",
                "city",
                "objective",
                "start_date",
                "end_date",
                "spend_inr",
                "clicks",
                "pre_start_clicks",
                "pre_start_impression_days",
                "ctr_viewable",
            ]
            st.dataframe(flagged[cols], use_container_width=True, hide_index=True)
        else:
            st.success("No pre-start clicks or pre-start impression days found in the current filtered slice.")
