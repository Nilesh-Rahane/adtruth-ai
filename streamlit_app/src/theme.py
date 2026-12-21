"""Enterprise dark-navy and white visual theme helpers for AdTruth AI Streamlit."""

from __future__ import annotations

from typing import Any, Dict, Optional

import plotly.graph_objects as go
import streamlit as st

NAVY_950 = "#0B132B"
NAVY_900 = "#0F172A"
NAVY_800 = "#1E293B"
SLATE_600 = "#475569"
SLATE_200 = "#E2E8F0"
TEAL_600 = "#0D9488"
BLUE_600 = "#2563EB"
AMBER_600 = "#D97706"
ROSE_600 = "#E11D48"


def inject_enterprise_css() -> None:
    """Inject clean enterprise styling matching dark-navy & crisp-white aesthetics."""
    st.markdown(
        """
        <style>
        .stApp {
            background-color: #F8FAFC;
            color: #0F172A;
        }
        section[data-testid="stSidebar"] {
            background-color: #0F172A;
            color: #F8FAFC;
        }
        section[data-testid="stSidebar"] * {
            color: #E2E8F0;
        }
        section[data-testid="stSidebar"] .stRadio label:hover {
            color: #FFFFFF;
        }
        .adtruth-header {
            background: linear-gradient(135deg, #0B132B 0%, #1E293B 100%);
            color: #FFFFFF;
            padding: 1.25rem 1.5rem;
            border-radius: 12px;
            margin-bottom: 1.25rem;
            border: 1px solid #334155;
        }
        .adtruth-header h1 {
            margin: 0;
            font-size: 1.5rem;
            font-weight: 700;
            color: #FFFFFF;
        }
        .adtruth-header p {
            margin: 0.35rem 0 0 0;
            font-size: 0.9rem;
            color: #CBD5E1;
        }
        .kpi-card {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 0.95rem 1.1rem;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
            height: 100%;
        }
        .kpi-label {
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #475569;
            margin-bottom: 0.25rem;
        }
        .kpi-value {
            font-size: 1.45rem;
            font-weight: 700;
            color: #0F172A;
            line-height: 1.2;
        }
        .kpi-sub {
            font-size: 0.78rem;
            color: #64748B;
            margin-top: 0.3rem;
        }
        .scope-pill {
            display: inline-block;
            font-size: 0.68rem;
            font-weight: 600;
            padding: 0.12rem 0.5rem;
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
        .badge-ok {
            display: inline-block;
            font-size: 0.74rem;
            font-weight: 600;
            padding: 0.15rem 0.55rem;
            border-radius: 999px;
            background-color: #ECFDF5;
            color: #065F46;
            border: 1px solid #A7F3D0;
            margin-right: 0.35rem;
        }
        .badge-warn {
            display: inline-block;
            font-size: 0.74rem;
            font-weight: 600;
            padding: 0.15rem 0.55rem;
            border-radius: 999px;
            background-color: #FFF1F2;
            color: #9F1239;
            border: 1px solid #FECDD3;
            margin-right: 0.35rem;
        }
        .badge-neutral {
            display: inline-block;
            font-size: 0.74rem;
            font-weight: 600;
            padding: 0.15rem 0.55rem;
            border-radius: 999px;
            background-color: #F1F5F9;
            color: #334155;
            border: 1px solid #CBD5E1;
            margin-right: 0.35rem;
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


def apply_plotly_theme(fig: go.Figure, title: str = "", height: int = 360) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color=NAVY_900)),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(color=NAVY_900, size=12),
        height=height,
        margin=dict(l=48, r=24, t=48, b=42),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        xaxis=dict(gridcolor="#F1F5F9", linecolor="#CBD5E1"),
        yaxis=dict(gridcolor="#E2E8F0", linecolor="#CBD5E1"),
    )
    return fig
