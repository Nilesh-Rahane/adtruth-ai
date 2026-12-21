"""Enterprise dark-navy, teal, and neutral visual design system for AdTruth AI Streamlit."""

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
BLUE_600 = "#2563EB"
AMBER_600 = "#D97706"
ROSE_600 = "#E11D48"


def inject_enterprise_css() -> None:
    """Inject clean SaaS analytics CSS with responsive rules and zero decorative clutter."""
    st.markdown(
        """
        <style>
        .stApp {
            background-color: #F8FAFC;
            color: #0F172A;
        }
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2.5rem;
            max-width: 1380px;
        }
        /* Sidebar */
        section[data-testid="stSidebar"] {
            background-color: #0F172A;
            border-right: 1px solid #1E293B;
        }
        section[data-testid="stSidebar"] * {
            color: #E2E8F0;
        }
        .sidebar-brand {
            padding: 0.25rem 0 0.75rem 0;
            border-bottom: 1px solid #1E293B;
            margin-bottom: 0.75rem;
        }
        .sidebar-brand-title {
            font-size: 1.2rem;
            font-weight: 700;
            color: #FFFFFF;
            letter-spacing: -0.01em;
            margin: 0;
        }
        .sidebar-brand-sub {
            font-size: 0.76rem;
            color: #94A3B8;
            margin: 0.2rem 0 0 0;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] {
            gap: 0.35rem;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label {
            padding: 0.5rem 0.7rem;
            border-radius: 8px;
            border-left: 3px solid transparent;
            transition: background-color 0.15s ease;
            font-size: 0.9rem;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
            background-color: rgba(255, 255, 255, 0.06);
            color: #FFFFFF;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {
            background-color: rgba(13, 148, 136, 0.20);
            border-left: 3px solid #14B8A6;
            color: #FFFFFF;
            font-weight: 600;
        }
        .sidebar-status {
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            font-size: 0.74rem;
            font-weight: 600;
            padding: 0.28rem 0.65rem;
            border-radius: 999px;
            margin-bottom: 0.35rem;
        }
        .sidebar-status-ok {
            background-color: rgba(13, 148, 136, 0.18);
            color: #5EEAD4;
            border: 1px solid rgba(20, 184, 166, 0.4);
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
        /* Page header */
        .adtruth-header {
            background-color: #0F172A;
            color: #FFFFFF;
            padding: 1.15rem 1.4rem;
            border-radius: 10px;
            margin-bottom: 1.15rem;
            border: 1px solid #1E293B;
            border-left: 4px solid #0D9488;
        }
        .adtruth-header h1 {
            margin: 0;
            font-size: 1.42rem;
            font-weight: 700;
            color: #FFFFFF;
            letter-spacing: -0.01em;
        }
        .adtruth-header p {
            margin: 0.3rem 0 0 0;
            font-size: 0.88rem;
            color: #CBD5E1;
            line-height: 1.45;
        }
        /* KPI cards */
        .kpi-card {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 0.9rem 1.05rem;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
            min-height: 108px;
            margin-bottom: 0.4rem;
            overflow-wrap: anywhere;
        }
        .kpi-label {
            font-size: 0.70rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #475569;
            margin-bottom: 0.25rem;
        }
        .kpi-value {
            font-size: 1.38rem;
            font-weight: 700;
            color: #0F172A;
            line-height: 1.2;
        }
        .kpi-sub {
            font-size: 0.76rem;
            color: #64748B;
            margin-top: 0.28rem;
            line-height: 1.35;
        }
        /* Scope & status pills */
        .scope-pill {
            display: inline-block;
            font-size: 0.66rem;
            font-weight: 600;
            padding: 0.1rem 0.48rem;
            border-radius: 999px;
            margin-bottom: 0.32rem;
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
        /* Responsive adjustments for tablet/mobile */
        @media (max-width: 768px) {
            .block-container {
                padding-top: 1rem;
                padding-left: 0.85rem;
                padding-right: 0.85rem;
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
                font-size: 1.2rem;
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


def render_kpi_card(
    label: str,
    value: str,
    sub: str = "",
    scope: Optional[str] = None,
) -> None:
    scope_html = ""
    if scope == "Filtered View":
        scope_html = '<div class="scope-pill scope-filtered">Filtered View</div>'
    elif scope == "Full Panel":
        scope_html = '<div class="scope-pill scope-full">Full Panel</div>'
    elif scope == "Raw Pre-Dedup":
        scope_html = '<div class="scope-pill scope-raw">Raw Orders · Pre-Deduplication</div>'

    st.markdown(
        f"""
        <div class="kpi-card">
            {scope_html}
            <div class="kpi-label">{label}</div>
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
        xaxis=dict(gridcolor="#F1F5F9", linecolor="#CBD5E1", automargin=True),
        yaxis=dict(gridcolor="#E2E8F0", linecolor="#CBD5E1", automargin=True),
        hoverlabel=dict(bgcolor="#0F172A", font_color="#FFFFFF"),
    )
    return fig
