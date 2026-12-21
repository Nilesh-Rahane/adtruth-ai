"""Page 3: Causal Incrementality for AdTruth AI Streamlit."""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.api_client import AdTruthApiClient, ApiClientError
from src.formatters import format_ci, format_inr, format_number, format_roas
from src.theme import BLUE_600, NAVY_900, ROSE_600, TEAL_600, apply_plotly_theme, render_kpi_card, render_page_header


def render(client: AdTruthApiClient) -> None:
    render_page_header(
        "Causal Incrementality",
        "Staggered Callaway & Sant'Anna Difference-in-Differences (CS-DiD), event-study dynamics, city heterogeneity, and PSM/IPW robustness checks.",
    )

    try:
        data = client.incrementality()
    except ApiClientError as exc:
        st.error(f"Unable to load Causal Incrementality: {exc}")
        return

    meth = data.get("methodology") or {}
    hi = data.get("headline_incrementality") or {}
    prop = data.get("propensity_diagnostics") or {}
    rob = data.get("robustness_checks") or {}
    pre_ord = (data.get("primary_orders") or {}).get("pre_trend_test") or {}
    pre_gmv = (data.get("primary_gmv") or {}).get("pre_trend_test") or {}

    st.info(
        f"**Estimator:** {meth.get('primary_estimator', 'Unavailable')}  \n"
        f"**Inference:** {meth.get('inference', 'Unavailable')}  \n"
        f"**Controls:** {meth.get('control_group_primary', 'Unavailable')}"
    )

    # Headline Causal KPIs (3 + 2 responsive layout avoids narrow 5-column clipping)
    c1, c2, c3 = st.columns(3)
    with c1:
        att_o = hi.get("att_orders_per_restaurant_week")
        render_kpi_card(
            "ATT Orders / Wk",
            f"+{format_number((att_o or {}).get('estimate'), 2)}",
            format_ci(att_o, decimals=2),
            scope="Full Panel",
        )
    with c2:
        att_g = hi.get("att_gmv_per_restaurant_week_inr")
        render_kpi_card(
            "ATT GMV / Wk",
            format_inr((att_g or {}).get("estimate"), 0),
            format_ci(att_g, decimals=0, currency_inr=True),
            scope="Full Panel",
        )
    with c3:
        iroas = hi.get("incremental_roas")
        render_kpi_card(
            "Causal Incremental ROAS",
            format_roas((iroas or {}).get("estimate"), 4),
            format_ci(iroas, decimals=4, unit="x"),
            scope="Full Panel",
        )

    c4, c5 = st.columns(2)
    with c4:
        inc_o = hi.get("incremental_orders")
        render_kpi_card(
            "Total Incremental Orders",
            f"+{format_number((inc_o or {}).get('estimate'), 0)}",
            format_ci(inc_o, decimals=0),
            scope="Full Panel",
        )
    with c5:
        inc_g = hi.get("incremental_gmv_inr")
        render_kpi_card(
            "Total Incremental GMV",
            format_inr((inc_g or {}).get("estimate"), 0),
            format_ci(inc_g, decimals=0, currency_inr=True),
            scope="Full Panel",
        )

    st.warning(
        "**Statistical Significance & Uncertainty:** Incremental order and GMV lifts are statistically positive "
        "(p < 0.0001), confirming Boost generates real incremental demand. However, the causal Incremental ROAS "
        "point estimate is **0.9973x** and its 95% CI includes **1.0x**, so gross-GMV profitability above break-even "
        "is **not statistically established**."
    )

    # Event-Study Chart
    outcome_choice = st.radio(
        "Event-Study Outcome",
        ["Orders per Restaurant-Week", "GMV per Restaurant-Week (₹)"],
        horizontal=True,
    )
    es_rows: List[Dict[str, Any]] = (
        (data.get("primary_orders") or {}).get("event_study", [])
        if outcome_choice.startswith("Orders")
        else (data.get("primary_gmv") or {}).get("event_study", [])
    )
    if es_rows:
        df_es = pd.DataFrame(es_rows).sort_values("event_time")
        fig_es = go.Figure()
        fig_es.add_trace(
            go.Scatter(
                x=df_es["event_time"],
                y=df_es["ci_95_high"],
                mode="lines",
                line=dict(width=0),
                showlegend=False,
            )
        )
        fig_es.add_trace(
            go.Scatter(
                x=df_es["event_time"],
                y=df_es["ci_95_low"],
                mode="lines",
                line=dict(width=0),
                fill="tonexty",
                fillcolor="rgba(13, 148, 136, 0.16)",
                name="95% Cluster Bootstrap CI",
            )
        )
        fig_es.add_trace(
            go.Scatter(
                x=df_es["event_time"],
                y=df_es["estimate"],
                mode="lines+markers",
                line=dict(color=NAVY_900, width=2.4),
                name="Event-Study ATT",
            )
        )
        fig_es.add_hline(y=0, line_dash="dash", line_color="#64748B")
        fig_es.add_vline(x=-1, line_dash="dot", line_color=ROSE_600, annotation_text="Base (t=-1)")
        fig_es = apply_plotly_theme(fig_es, title=f"Dynamic CS-DiD Event Study ({outcome_choice})", height=380)
        fig_es.update_xaxes(title="Event Time (Weeks Relative to First Active Boost Week)")
        fig_es.update_yaxes(title="ATT Estimate")
        st.plotly_chart(fig_es, use_container_width=True)

    # City Heterogeneity & Robustness
    col_city, col_rob = st.columns([1.2, 1.0])
    with col_city:
        st.subheader("City-Wise Heterogeneity")
        city_het: List[Dict[str, Any]] = data.get("city_heterogeneity") or []
        if city_het:
            df_ch = pd.DataFrame(
                [
                    {
                        "City": c.get("city"),
                        "Wave": "Wave 1" if c.get("is_wave_1") else "Wave 2",
                        "Treated Obs": c.get("n_treated_obs"),
                        "Ad Spend (₹)": c.get("ad_spend_inr"),
                        "Inc. Orders": (c.get("incremental_orders") or {}).get("estimate"),
                        "Inc. Orders 95% CI": format_ci(c.get("incremental_orders"), 0),
                        "iROAS (Point Est.)": c.get("incremental_roas"),
                    }
                    for c in city_het
                ]
            ).sort_values("iROAS (Point Est.)", ascending=False)
            fig_ch = go.Figure(
                data=[
                    go.Bar(
                        x=df_ch["City"],
                        y=df_ch["iROAS (Point Est.)"],
                        marker_color=TEAL_600,
                        text=[format_roas(v, 2) for v in df_ch["iROAS (Point Est.)"]],
                        textposition="outside",
                    )
                ]
            )
            fig_ch.add_hline(y=1.0, line_dash="dash", line_color="#64748B")
            fig_ch = apply_plotly_theme(
                fig_ch,
                title="City-Level Incremental ROAS (Point Estimates — No City-Level CI)",
                height=340,
            )
            st.plotly_chart(fig_ch, use_container_width=True)
            st.dataframe(df_ch, use_container_width=True, hide_index=True)

    with col_rob:
        st.subheader("Robustness Checks (PSM, IPW & Pre-Trends)")
        ipw_iroas = rob.get("cs_did_ipw_inc_roas")
        ipw_pre = rob.get("cs_did_ipw_orders_pretrend") or {}
        psm_pre = rob.get("cs_did_psm_matched_orders_pretrend") or {}
        rob_rows = [
            {
                "Specification": "Primary CS-DiD (Unweighted)",
                "iROAS": format_roas((hi.get("incremental_roas") or {}).get("estimate"), 4),
                "CI / Note": format_ci(hi.get("incremental_roas"), 4, "x"),
                "Pre-Trend": f"Orders p={pre_ord.get('p_value', 'N/A')} · GMV p={pre_gmv.get('p_value', 'N/A')}",
            },
            {
                "Specification": f"IPW CS-DiD (ESS={prop.get('ipw_control_effective_sample_size', 'N/A')})",
                "iROAS": format_roas((ipw_iroas or {}).get("estimate"), 4),
                "CI / Note": format_ci(ipw_iroas, 4, "x"),
                "Pre-Trend": f"p={ipw_pre.get('p_value', 'N/A')} ({'PASS' if ipw_pre.get('parallel_trends_pass') else 'FLAG'})",
            },
            {
                "Specification": f"PSM Matched ({prop.get('psm_matched_unique_restaurants', 'N/A')} rest.)",
                "iROAS": format_roas(rob.get("cs_did_psm_matched_inc_roas_point"), 4),
                "CI / Note": "Point estimate only (no CI)",
                "Pre-Trend": f"p={psm_pre.get('p_value', 'N/A')} ({'PASS' if psm_pre.get('parallel_trends_pass') else 'FLAG'})",
            },
            {
                "Specification": "Post-Start ITT",
                "iROAS": format_roas(rob.get("cs_did_post_start_itt_inc_roas_point"), 4),
                "CI / Note": "Point estimate only (no CI)",
                "Pre-Trend": "Same cohort base",
            },
            {
                "Specification": "Full-Active Weeks",
                "iROAS": format_roas(rob.get("cs_did_full_active_weeks_inc_roas_point"), 4),
                "CI / Note": "Point estimate only (no CI)",
                "Pre-Trend": "Same cohort base",
            },
        ]
        st.dataframe(pd.DataFrame(rob_rows), use_container_width=True, hide_index=True)

        st.markdown("**Propensity & Selection Balance**")
        st.markdown(
            f"- **Propensity AUC:** `{prop.get('propensity_auc', 'Unavailable')}`  \n"
            f"- **PSM Matched Restaurants:** `{prop.get('psm_matched_unique_restaurants', 'Unavailable')}` "
            f"(matched controls: `{prop.get('psm_matched_controls', 'Unavailable')}`)  \n"
            f"- **IPW Weighted SMDs:** `{prop.get('ipw_weighted_smds', {})}`"
        )
