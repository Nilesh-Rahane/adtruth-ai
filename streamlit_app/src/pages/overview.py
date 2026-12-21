"""Page 1: Executive Overview for AdTruth AI Streamlit."""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.api_client import AdTruthApiClient, ApiClientError
from src.formatters import format_ci, format_inr, format_number, format_pct, format_roas
from src.theme import BLUE_600, NAVY_900, TEAL_600, apply_plotly_theme, render_kpi_card, render_page_header


def render(client: AdTruthApiClient) -> None:
    render_page_header(
        "Executive Overview",
        "26-week platform performance comparing observational last-click attribution against causal staggered DiD incrementality.",
    )

    try:
        cities_payload = client.cities()
        city_names = ["All Cities"] + sorted(
            [c["city"] for c in cities_payload.get("cities", []) if isinstance(c, dict) and c.get("city")]
        )
    except ApiClientError:
        city_names = ["All Cities"]

    with st.container(border=True):
        f1, f2, f3, f4 = st.columns([2, 2, 1.5, 1.5])
        selected_city = f1.selectbox("City", city_names, key="ov_city")
        selected_obj = f2.selectbox("Campaign Objective", ["All Objectives", "orders", "visibility"], key="ov_obj")
        start_week = int(f3.number_input("Start Week", min_value=1, max_value=26, value=1, step=1, key="ov_sw"))
        end_week = int(f4.number_input("End Week", min_value=1, max_value=26, value=26, step=1, key="ov_ew"))

    if start_week > end_week:
        st.warning("Start Week must be less than or equal to End Week.")
        return

    try:
        data = client.overview(
            city=None if selected_city == "All Cities" else selected_city,
            start_week=start_week,
            end_week=end_week,
            objective=None if selected_obj == "All Objectives" else selected_obj,
        )
    except ApiClientError as exc:
        st.error(f"Unable to load Executive Overview: {exc}")
        return

    summary: Dict[str, Any] = data.get("summary") or {}
    sem: Dict[str, Any] = data.get("semantic_metrics") or {}
    causal: Dict[str, Any] = data.get("causal_incrementality") or {}
    is_filtered = bool((data.get("applied_filters") or {}).get("is_filtered"))

    st.info(
        "**Observational vs. Causal Distinction:** Observational click-attributed ROAS (24h last-click) counts organic "
        "and repeat orders from higher-rated Boost adopters. Causal Incremental ROAS (Callaway & Sant'Anna staggered DiD) "
        "measures net lift vs. within-city never-treated controls across the full 26-week panel."
    )

    # Row 1: Core Financial & Causal KPIs
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            "Delivered GMV",
            format_inr(summary.get("filtered_delivered_gmv_inr")),
            f"{format_number(summary.get('delivered_orders'))} delivered orders",
            scope="Filtered View" if is_filtered else "Full Panel",
        )
    with c2:
        render_kpi_card(
            "Ad Spend",
            format_inr(summary.get("filtered_ad_spend_inr")),
            f"{format_number(summary.get('total_clicks'))} clicks",
            scope="Filtered View" if is_filtered else "Full Panel",
        )
    with c3:
        obs_roas = causal.get("observational_click_attributed_roas_24h")
        if not is_filtered and isinstance(sem.get("click_attributed_roas"), dict):
            obs_roas = sem["click_attributed_roas"].get("value", obs_roas)
        render_kpi_card(
            "Observational ROAS (24h)",
            format_roas(obs_roas),
            "Non-causal last-click (no CI)",
            scope="Full Panel",
        )
    with c4:
        iroas_obj = causal.get("incremental_roas")
        render_kpi_card(
            "Causal Incremental ROAS",
            format_roas((iroas_obj or {}).get("estimate")),
            format_ci(iroas_obj, decimals=4, unit="x"),
            scope="Full Panel",
        )

    st.markdown("<div style='height:0.65rem'></div>", unsafe_allow_html=True)

    # Row 2: Incremental Volume & Adoption KPIs
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        inc_ord = causal.get("incremental_orders")
        render_kpi_card(
            "Incremental Orders (DiD)",
            f"+{format_number((inc_ord or {}).get('estimate'))}",
            format_ci(inc_ord, decimals=0),
            scope="Full Panel",
        )
    with k2:
        inc_gmv = causal.get("incremental_gmv_inr")
        render_kpi_card(
            "Incremental GMV (DiD)",
            format_inr((inc_gmv or {}).get("estimate")),
            format_ci(inc_gmv, decimals=0, currency_inr=True),
            scope="Full Panel",
        )
    with k3:
        boost_n = summary.get("boost_restaurants") or 0
        total_n = summary.get("total_restaurants") or 0
        adopt_pct = (boost_n / total_n * 100.0) if total_n else None
        render_kpi_card(
            "Boost Adoption",
            f"{format_number(boost_n)} / {format_number(total_n)}",
            f"{format_pct(adopt_pct, 1, already_percent=True)} restaurants · {format_number(summary.get('total_campaigns'))} campaigns",
            scope="Filtered View" if is_filtered else "Full Panel",
        )
    with k4:
        aov_val = (sem.get("average_order_value") or {}).get("value")
        ctr_val = (sem.get("ctr") or {}).get("value")
        fail_val = (sem.get("payment_failure_rate") or {}).get("value")
        render_kpi_card(
            "Business Health (Full Panel)",
            f"AOV {format_inr(aov_val, 2)}",
            f"Viewable CTR {format_pct(ctr_val)} · Pay Fail {format_pct(fail_val)}",
            scope="Full Panel",
        )

    st.markdown("<div style='height:0.75rem'></div>", unsafe_allow_html=True)

    # Charts
    weekly: List[Dict[str, Any]] = data.get("weekly_trend") or []
    col_left, col_right = st.columns([1.6, 1.0])

    with col_left:
        if weekly:
            df_w = pd.DataFrame(weekly)
            fig = go.Figure()
            colors = [
                "#D97706" if row.get("has_kolkata_v740_incident") else NAVY_900
                for _, row in df_w.iterrows()
            ]
            fig.add_trace(
                go.Bar(
                    x=df_w["iso_week"],
                    y=df_w["delivered_gmv_inr"],
                    name="Delivered GMV (₹)",
                    marker_color=colors,
                    opacity=0.88,
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=df_w["iso_week"],
                    y=df_w["ad_spend_inr"],
                    name="Ad Spend (₹)",
                    yaxis="y2",
                    line=dict(color=TEAL_600, width=2.5),
                    mode="lines+markers",
                )
            )
            fig = apply_plotly_theme(
                fig,
                title="Weekly Delivered GMV vs. Ad Spend (Amber = Kolkata W21 Incident)",
                height=370,
            )
            fig.update_layout(
                yaxis=dict(title="Delivered GMV (₹)", automargin=True),
                yaxis2=dict(title="Ad Spend (₹)", overlaying="y", side="right", showgrid=False, automargin=True),
                xaxis=dict(tickangle=-30, automargin=True),
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No weekly trend rows returned for the selected filters.")

    with col_right:
        fig_roas = go.Figure(
            data=[
                go.Bar(
                    x=["Click-Attributed (24h)", "Causal iROAS (CS-DiD)"],
                    y=[
                        float(obs_roas or 0.0),
                        float((iroas_obj or {}).get("estimate") or 0.0),
                    ],
                    marker_color=[BLUE_600, TEAL_600],
                    text=[
                        format_roas(obs_roas),
                        format_roas((iroas_obj or {}).get("estimate"), 4),
                    ],
                    textposition="outside",
                )
            ]
        )
        fig_roas.add_hline(y=1.0, line_dash="dash", line_color="#64748B", annotation_text="Break-even (1.0x)")
        fig_roas = apply_plotly_theme(fig_roas, title="Attribution vs. Causal Incrementality (x)", height=370)
        fig_roas.update_yaxes(title="ROAS (x)", range=[0, max(3.7, float(obs_roas or 0) + 0.5)])
        st.plotly_chart(fig_roas, use_container_width=True)

    caveats = data.get("caveats") or []
    if caveats:
        with st.expander("Methodology & Scope Caveats", expanded=False):
            for cav in caveats:
                st.markdown(f"- {cav}")
