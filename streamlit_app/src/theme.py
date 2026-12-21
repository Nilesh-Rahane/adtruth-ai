"""Award-winning enterprise dark-navy & teal design system for AdTruth AI Streamlit."""

from __future__ import annotations

from typing import Optional

import plotly.graph_objects as go
import streamlit as st

NAVY_950 = "#0B132B"
NAVY_900 = "#0F172A"
NAVY_800 = "#1E293B"
SLATE_600 = "#475569"
SLATE_200 = "#E2E8F0"
TEAL_600 = "#0D9488"
TEAL_500 = "#14B8A6"
CYAN_500 = "#06B6D4"
BLUE_600 = "#2563EB"
AMBER_600 = "#D97706"
ROSE_600 = "#E11D48"


def inject_enterprise_css() -> None:
    """Inject refined SaaS analytics CSS with crisp hierarchy and responsive rules."""
    st.markdown(
        """
        <style>
        .stApp {
            background-color: #F8FAFC;
            color: #0F172A;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
        }
        .block-container {
            padding-top: 1.4rem;
            padding-bottom: 2.75rem;
            max-width: 1360px;
        }
        /* Sidebar proportions & branding */
        section[data-testid="stSidebar"] {
            background-color: #0B132B;
            border-right: 1px solid #1E293B;
            min-width: 256px !important;
            max-width: 276px !important;
        }
        section[data-testid="stSidebar"] * {
            color: #E2E8F0;
        }
        .sidebar-brand {
            padding: 0.35rem 0 0.85rem 0;
            border-bottom: 1px solid #1E293B;
            margin-bottom: 0.85rem;
        }
        .sidebar-brand-row {
            display: flex;
            align-items: center;
            gap: 0.55rem;
        }
        .sidebar-logo-mark {
            width: 28px;
            height: 28px;
            border-radius: 7px;
            background-color: #0D9488;
            color: #FFFFFF;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-weight: 800;
            font-size: 0.85rem;
            letter-spacing: -0.02em;
        }
        .sidebar-brand-title {
            font-size: 1.12rem;
            font-weight: 700;
            color: #FFFFFF;
            letter-spacing: -0.015em;
            margin: 0;
        }
        .sidebar-brand-sub {
            font-size: 0.74rem;
            color: #94A3B8;
            margin: 0.3rem 0 0 0;
            line-height: 1.35;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] {
            gap: 0.32rem;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label {
            padding: 0.52rem 0.72rem;
            border-radius: 8px;
            border-left: 3px solid transparent;
            transition: background-color 0.15s ease, border-color 0.15s ease;
            font-size: 0.89rem;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
            background-color: rgba(255, 255, 255, 0.06);
            color: #FFFFFF;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {
            background-color: rgba(20, 184, 166, 0.16);
            border-left: 3px solid #14B8A6;
            color: #FFFFFF;
            font-weight: 600;
        }
        .sidebar-status {
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            font-size: 0.72rem;
            font-weight: 600;
            padding: 0.25rem 0.62rem;
            border-radius: 999px;
            margin-bottom: 0.35rem;
        }
        .sidebar-status-ok {
            background-color: rgba(13, 148, 136, 0.18);
            color: #5EEAD4;
            border: 1px solid rgba(20, 184, 166, 0.38);
        }
        .sidebar-status-warn {
            background-color: rgba(217, 119, 6, 0.2);
            color: #FCD34D;
            border: 1px solid rgba(245, 158, 11, 0.4);
        }
        .sidebar-status-err {
            background-color: rgba(225, 29, 72, 0.2);
            color: #FDA4AF;
            border: 1px solid rgba(244, 63, 94, 0.4);
        }
        /* Executive Hero (Overview) */
        .hero-card {
            background-color: #0F172A;
            border: 1px solid #1E293B;
            border-top: 3px solid #14B8A6;
            border-radius: 14px;
            padding: 1.65rem 1.85rem;
            margin-bottom: 1.1rem;
            color: #FFFFFF;
        }
        .hero-eyebrow {
            display: inline-block;
            font-size: 0.70rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.09em;
            color: #5EEAD4;
            background-color: rgba(13, 148, 136, 0.18);
            border: 1px solid rgba(20, 184, 166, 0.35);
            padding: 0.18rem 0.62rem;
            border-radius: 999px;
            margin-bottom: 0.7rem;
        }
        .hero-title {
            font-size: 1.85rem;
            font-weight: 750;
            letter-spacing: -0.025em;
            line-height: 1.18;
            color: #FFFFFF;
            margin: 0;
        }
        .hero-sub {
            font-size: 0.98rem;
            color: #CBD5E1;
            margin: 0.5rem 0 0 0;
            line-height: 1.5;
            max-width: 780px;
        }
        /* Standard Page Header */
        .adtruth-header {
            background-color: #0F172A;
            color: #FFFFFF;
            padding: 1.15rem 1.45rem;
            border-radius: 12px;
            margin-bottom: 1.1rem;
            border: 1px solid #1E293B;
            border-left: 4px solid #14B8A6;
        }
        .adtruth-header h1 {
            margin: 0;
            font-size: 1.42rem;
            font-weight: 700;
            color: #FFFFFF;
            letter-spacing: -0.015em;
        }
        .adtruth-header p {
            margin: 0.28rem 0 0 0;
            font-size: 0.88rem;
            color: #CBD5E1;
            line-height: 1.45;
        }
        /* KPI Cards */
        .kpi-card {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-top: 2px solid #0D9488;
            border-radius: 12px;
            padding: 1rem 1.15rem;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
            min-height: 118px;
            margin-bottom: 0.45rem;
            overflow-wrap: anywhere;
        }
        .kpi-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.4rem;
            margin-bottom: 0.35rem;
        }
        .kpi-label {
            font-size: 0.71rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #475569;
            margin: 0;
        }
        .kpi-icon {
            font-size: 0.95rem;
            line-height: 1;
        }
        .kpi-value {
            font-size: 1.55rem;
            font-weight: 750;
            color: #0F172A;
            letter-spacing: -0.02em;
            line-height: 1.18;
        }
        .kpi-sub {
            font-size: 0.77rem;
            color: #64748B;
            margin-top: 0.34rem;
            line-height: 1.38;
        }
        /* Signature Business Insight Card */
        .insight-panel {
            background-color: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-left: 4px solid #0D9488;
            border-radius: 12px;
            padding: 1.15rem 1.35rem;
            margin: 0.75rem 0 1.1rem 0;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
        }
        .insight-eyebrow {
            font-size: 0.70rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: #0F766E;
            margin-bottom: 0.45rem;
        }
        .insight-grid {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 0.85rem;
            margin: 0.6rem 0 0.75rem 0;
        }
        .insight-stat {
            background-color: #F8FAFC;
            border: 1px solid #E2E8F0;
            border-radius: 9px;
            padding: 0.7rem 0.85rem;
        }
        .insight-stat-causal {
            background-color: #F0FDFA;
            border: 1px solid #99F6E4;
        }
        .insight-stat-label {
            font-size: 0.70rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #475569;
        }
        .insight-stat-val {
            font-size: 1.35rem;
            font-weight: 750;
            color: #0F172A;
            margin-top: 0.15rem;
        }
        .insight-copy {
            font-size: 0.86rem;
            color: #334155;
            line-height: 1.5;
            margin: 0;
        }
        /* Scope & Status Pills */
        .scope-pill {
            display: inline-block;
            font-size: 0.65rem;
            font-weight: 600;
            padding: 0.08rem 0.46rem;
            border-radius: 999px;
            margin-bottom: 0.35rem;
        }
        .scope-filtered {
            background-color: #EFF6FF;
            color: #1D4ED8;
            border: 1px solid #BFDBFE;
        }
        .scope-full {
            background-color: #F0FDFA;
            color: #0F766E;
            border: 1px solid #99F6E4;
        }
        .scope-raw {
            background-color: #FFFBEB;
            color: #B45309;
            border: 1px solid #FDE68A;
        }
        .badge-ok, .badge-warn, .badge-neutral {
            display: inline-block;
            font-size: 0.73rem;
            font-weight: 600;
            padding: 0.14rem 0.52rem;
            border-radius: 999px;
            margin: 0.12rem 0.3rem 0.12rem 0;
        }
        .badge-ok {
            background-color: #ECFDF5;
            color: #065F46;
            border: 1px solid #A7F3D0;
        }
        .badge-warn {
            background-color: #FFF1F2;
            color: #9F1239;
            border: 1px solid #FECDD3;
        }
        .badge-neutral {
            background-color: #F1F5F9;
            color: #334155;
            border: 1px solid #CBD5E1;
        }
        @media (max-width: 900px) {
            .insight-grid {
                grid-template-columns: 1fr;
            }
        }
        @media (max-width: 768px) {
            .block-container {
                padding-top: 1rem;
                padding-left: 0.85rem;
                padding-right: 0.85rem;
            }
            .hero-card {
                padding: 1.15rem 1.15rem;
            }
            .hero-title {
                font-size: 1.38rem;
            }
            .adtruth-header {
                padding: 0.95rem 1.05rem;
            }
            .adtruth-header h1 {
                font-size: 1.2rem;
            }
            .kpi-card {
                min-height: auto;
            }
            .kpi-value {
                font-size: 1.28rem;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(title: str, subtitle: str) -> None:
    st.markdown(
        f'<div class="adtruth-header"><h1>{title}</h1><p>{subtitle}</p></div>',
        unsafe_allow_html=True,
    )


def render_hero_section(brand: str, title: str, subtitle: str) -> None:
    st.markdown(
        f"""
        <div class="hero-card">
            <div class="hero-eyebrow">{brand}</div>
            <h1 class="hero-title">{title}</h1>
            <p class="hero-sub">{subtitle}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(
    label: str,
    value: str,
    sub: str = "",
    scope: Optional[str] = None,
    icon: str = "",
) -> None:
    scope_html = ""
    if scope == "Filtered View":
        scope_html = '<div class="scope-pill scope-filtered">Filtered View</div>'
    elif scope == "Full Panel":
        scope_html = '<div class="scope-pill scope-full">Full Panel</div>'
    elif scope == "Raw Pre-Dedup":
        scope_html = '<div class="scope-pill scope-raw">Raw Orders · Pre-Deduplication</div>'

    icon_html = f'<span class="kpi-icon">{icon}</span>' if icon else ""

    st.markdown(
        f"""
        <div class="kpi-card">
            {scope_html}
            <div class="kpi-head">
                <span class="kpi-label">{label}</span>
                {icon_html}
            </div>
            <div class="kpi-value">{value}</div>
            <div class="kpi-sub">{sub}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def apply_plotly_theme(fig: go.Figure, title: str = "", height: int = 370) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color=NAVY_900), x=0.0, xanchor="left"),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(color=NAVY_900, size=12),
        height=height,
        margin=dict(l=52, r=28, t=58, b=48),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
        xaxis=dict(showgrid=False, linecolor="#CBD5E1", automargin=True),
        yaxis=dict(gridcolor="#F1F5F9", zerolinecolor="#E2E8F0", linecolor="#CBD5E1", automargin=True),
        hoverlabel=dict(bgcolor="#0F172A", font_color="#FFFFFF"),
    )
    return fig
