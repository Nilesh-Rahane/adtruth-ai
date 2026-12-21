"""Page 4: Anomaly Investigation for AdTruth AI Streamlit."""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.api_client import AdTruthApiClient, ApiClientError
from src.formatters import format_ci, format_inr, format_number, format_pct, format_roas
from src.theme import AMBER_600, NAVY_900, ROSE_600, TEAL_600, apply_plotly_theme, render_kpi_card, render_page_header


def render(client: AdTruthApiClient) -> None:
    render_page_header(
        "Anomaly Investigation",
        "Kolkata Week 21 Android 7.4.0 UPI outage, raw vs. clean GMV reconciliation, and data-quality audit findings.",
    )

    try:
        anom = client.anomalies()
    except ApiClientError as exc:
        st.error(f"Unable to load Anomaly Investigation: {exc}")
        return

    q10_lowest: Dict[str, Any] = {}
    try:
        q10_payload = client.questions(question_id=10)
        q10_lowest = ((q10_payload.get("question") or {}).get("details") or {}).get("lowest_week") or {}
    except ApiClientError:
        q10_lowest = {}

    af = anom.get("audit_findings") or {}
    kol = af.get("kolkata_week21_app_version_anomaly") or {}
    ks = anom.get("kolkata_causal_sensitivity") or {}
    val_sum = anom.get("validation_summary") or {}
    weeks_list: List[Dict[str, Any]] = kol.get("kolkata_weeks_19_to_23") or []
    weeks_map = {w.get("dataset_week"): w for w in weeks_list if isinstance(w, dict)}
    raw_w20 = (weeks_map.get(20) or {}).get("delivered_items_gmv")
    raw_w21 = (weeks_map.get(21) or {}).get("delivered_items_gmv")
    raw_drop = (raw_w21 - raw_w20) if isinstance(raw_w20, (int, float)) and isinstance(raw_w21, (int, float)) else None
    raw_drop_pct = (raw_drop / raw_w20 * 100.0) if raw_drop is not None and raw_w20 else None

    clean_w20 = q10_lowest.get("prev_week_gmv_inr")
    clean_w21 = q10_lowest.get("delivered_gmv_inr")
    clean_drop = q10_lowest.get("wow_diff_inr")
    clean_drop_pct = q10_lowest.get("wow_pct_change")

    upi_row = next(
        (r for r in (kol.get("v740_payment_method_failure_rates") or []) if r.get("payment_method") == "UPI"),
        {},
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "Kolkata W21 GMV Drop (Clean Q10)",
            format_inr(clean_drop, 0),
            f"{clean_drop_pct:.2f}% vs W20 ({format_inr(clean_w20, 0)} → {format_inr(clean_w21, 0)})" if clean_drop_pct is not None else "Unavailable",
            scope="Full Panel",
        )
    with k2:
        render_kpi_card(
            "Kolkata W21 GMV Drop (Raw Orders)",
            format_inr(raw_drop, 0),
            f"{raw_drop_pct:.2f}% vs W20 ({format_inr(raw_w20, 0)} → {format_inr(raw_w21, 0)})" if raw_drop_pct is not None else "Unavailable",
            scope="Raw Pre-Dedup",
        )
    with k3:
        render_kpi_card(
            "v7.4.0 UPI Failure Rate (Raw)",
            format_pct(upi_row.get("fail_pct"), 2, already_percent=True),
            f"{format_number(upi_row.get('payment_failed'))} / {format_number(upi_row.get('total_orders'))} UPI attempts",
            scope="Raw Pre-Dedup",
        )
    with k4:
        render_kpi_card(
            "Validation Gate",
            f"{format_number(val_sum.get('passed_count'))} Passed",
            f"Warnings: {format_number(val_sum.get('warn_count'))} · Failed: {format_number(val_sum.get('fail_count'))}",
        )

    # Raw vs Clean Reconciliation Box
    if raw_drop is not None and clean_drop is not None:
        raw_abs_decline = abs(float(raw_drop))
        clean_abs_decline = abs(float(clean_drop))
        reconcile_diff = clean_abs_decline - raw_abs_decline
        w20_dup_gmv = float(raw_w20) - float(clean_w20) if isinstance(clean_w20, (int, float)) else None
        w21_dup_gmv = float(raw_w21) - float(clean_w21) if isinstance(clean_w21, (int, float)) else None
        st.info(
            f"**Raw vs. Clean GMV Reconciliation:**  \n"
            f"- `raw.orders` (pre-deduplication anomaly series): W20 = **{format_inr(raw_w20)}**, W21 = **{format_inr(raw_w21)}**, "
            f"Raw decline = **{format_inr(raw_abs_decline)}** ({raw_drop_pct:.2f}%).  \n"
            f"- `clean.orders` (canonical deduplicated Q10): W20 = **{format_inr(clean_w20)}**, W21 = **{format_inr(clean_w21)}**, "
            f"Clean decline = **{format_inr(clean_abs_decline)}** ({clean_drop_pct:.2f}%).  \n"
            f"- **Reconciliation difference = {format_inr(reconcile_diff)}**: duplicate reconciliation removed "
            f"**{format_inr(w21_dup_gmv)}** (5 duplicate delivered rows in W21) vs. **{format_inr(w20_dup_gmv)}** (4 duplicate delivered rows in W20)."
        )

    # Charts
    col_l, col_r = st.columns([1.3, 1.0])
    with col_l:
        if weeks_list:
            df_w = pd.DataFrame(weeks_list)
            fig_k = go.Figure()
            fig_k.add_trace(
                go.Bar(
                    x=df_w["iso_week"],
                    y=df_w["delivered_items_gmv"],
                    name="Raw Delivered GMV (₹)",
                    marker_color=[ROSE_600 if w == 21 else NAVY_900 for w in df_w["dataset_week"]],
                )
            )
            fig_k.add_trace(
                go.Scatter(
                    x=df_w["iso_week"],
                    y=df_w["payment_fail_pct"],
                    name="Payment Failure %",
                    yaxis="y2",
                    line=dict(color=AMBER_600, width=2.5),
                    mode="lines+markers",
                )
            )
            fig_k = apply_plotly_theme(
                fig_k,
                title="Kolkata Weeks 19–23: Raw Orders (Pre-Deduplication) GMV & Failure %",
                height=360,
            )
            fig_k.update_layout(
                yaxis=dict(title="Raw Delivered GMV (₹)", automargin=True),
                yaxis2=dict(title="Payment Failure %", overlaying="y", side="right", showgrid=False, automargin=True),
                xaxis=dict(automargin=True),
            )
            st.plotly_chart(fig_k, use_container_width=True)

    with col_r:
        pm_rows = kol.get("v740_payment_method_failure_rates") or []
        if pm_rows:
            df_pm = pd.DataFrame(pm_rows)
            fig_pm = go.Figure(
                data=[
                    go.Bar(
                        x=df_pm["payment_method"],
                        y=df_pm["fail_pct"],
                        marker_color=[ROSE_600 if m == "UPI" else TEAL_600 for m in df_pm["payment_method"]],
                        text=[f"{v:.2f}%" for v in df_pm["fail_pct"]],
                        textposition="outside",
                    )
                ]
            )
            fig_pm = apply_plotly_theme(fig_pm, title="Android v7.4.0 Failure Rate by Payment Method (%)", height=360)
            fig_pm.update_yaxes(title="Failure Rate (%)", range=[0, 82])
            st.plotly_chart(fig_pm, use_container_width=True)

    # Causal Sensitivity
    st.subheader("Kolkata Outage Causal Sensitivity")
    base_pt = (ks.get("cs_did_baseline_all") or {}).get("inc_roas_point")
    excl_w21_pt = (ks.get("cs_did_exclude_kolkata_week21") or {}).get("inc_roas_point")
    excl_all_pt = (ks.get("cs_did_exclude_kolkata_entirely") or {}).get("inc_roas_point")
    kol_diag = ks.get("kolkata_only_diagnostics") or {}

    s1, s2, s3 = st.columns(3)
    with s1:
        render_kpi_card("Baseline iROAS (Point)", format_roas(base_pt, 4), "Point estimate only (no CI)")
    with s2:
        render_kpi_card("Excl. Kolkata W21 (Point)", format_roas(excl_w21_pt, 4), "Point estimate only (no CI)")
    with s3:
        render_kpi_card("Excl. Kolkata Entirely (Point)", format_roas(excl_all_pt, 4), "Point estimate only (no CI)")

    att_all = kol_diag.get("total_attempts_all_weeks")
    del_excl = kol_diag.get("delivered_orders_excl_week21")
    st.caption(
        f"Inside Kolkata, total order attempts grew +{format_number((att_all or {}).get('estimate'), 2)}/wk "
        f"({format_ci(att_all, 2)}), matching delivered orders excl. Week 21 (+{format_number((del_excl or {}).get('estimate'), 2)}/wk, "
        f"{format_ci(del_excl, 2)})."
    )

    # Complete Audit Findings Register
    st.subheader("Data-Quality Audit Findings Register")
    dup_sum = (af.get("duplicate_orders") or {}).get("summary") or {}
    miss_sum = (af.get("missing_customer_ids") or {}).get("summary") or {}
    alias_sum = af.get("legacy_city_aliases") or {}
    burst_sum = af.get("duplicate_click_burst") or {}
    audit_cards = [
        ("Duplicate Orders Reconciled", f"{format_number(dup_sum.get('extra_rows'))} extra rows ({format_number(dup_sum.get('duplicate_order_id_groups'))} groups)", (af.get("duplicate_orders") or {}).get("decision", "")),
        ("Missing Customer IDs", f"{format_number(miss_sum.get('missing_count'))} rows ({format_pct(miss_sum.get('missing_pct'), 2, already_percent=True)})", (af.get("missing_customer_ids") or {}).get("decision", "")),
        ("Legacy City Aliases", f"{format_number(alias_sum.get('total_raw_mismatched_rows'))} raw alias rows", alias_sum.get("decision", "")),
        ("Pre-Campaign Start Clicks", "Reconciled & flagged", (af.get("pre_campaign_start_clicks") or {}).get("decision", "")),
        ("Pre-Campaign Start Impressions", "Reconciled & flagged", (af.get("pre_campaign_start_impressions") or {}).get("decision", "")),
        ("Staggered Wave Rollout", f"Wave 1: {', '.join((af.get('campaign_and_city_rollout') or {}).get('wave_1_cities', []))}", (af.get("campaign_and_city_rollout") or {}).get("decision", "")),
        ("Kolkata W21 v7.4.0 UPI Outage", f"UPI fail {format_pct(upi_row.get('fail_pct'), 2, already_percent=True)}", kol.get("decision", "")),
        ("Duplicate Click Burst", f"{format_number(burst_sum.get('pair_count'))} pair", burst_sum.get("decision", "")),
    ]
    st.dataframe(
        pd.DataFrame([{"Finding": t, "Observed Scope": v, "Engineering Decision": d} for t, v, d in audit_cards]),
        use_container_width=True,
        hide_index=True,
    )
