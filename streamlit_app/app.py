"""Main entrypoint for the AdTruth AI Streamlit submission dashboard."""

from __future__ import annotations

import streamlit as st

from src.api_client import AdTruthApiClient, ApiClientError, resolve_backend_url
from src.pages import analyst, anomalies, campaigns, incrementality, overview
from src.theme import inject_enterprise_css

st.set_page_config(
    page_title="AdTruth AI · Causal Ad Incrementality",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

NAV_ICONS = {
    "Executive Overview": "📊 Executive Overview",
    "Campaign Performance": "🎯 Campaign Performance",
    "Causal Incrementality": "📈 Causal Incrementality",
    "Anomaly Investigation": "🔍 Anomaly Investigation",
    "AI Analyst": "🤖 AI Analyst",
}


def get_api_client() -> AdTruthApiClient:
    backend_url = resolve_backend_url()
    existing = st.session_state.get("api_client")
    if isinstance(existing, AdTruthApiClient) and existing.base_url == backend_url:
        return existing
    client = AdTruthApiClient(base_url=backend_url)
    st.session_state["api_client"] = client
    return client


def main() -> None:
    inject_enterprise_css()
    client = get_api_client()

    with st.sidebar:
        st.markdown(
            """
            <div class="sidebar-brand">
                <div class="sidebar-brand-row">
                    <span class="sidebar-logo-mark">AT</span>
                    <p class="sidebar-brand-title">AdTruth AI</p>
                </div>
                <p class="sidebar-brand-sub">Causal Advertising Intelligence</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        page = st.radio(
            "Navigation",
            list(NAV_ICONS.keys()),
            format_func=lambda name: NAV_ICONS.get(name, name),
            label_visibility="collapsed",
        )

        st.divider()
        try:
            health = client.health()
            status = str(health.get("status", "unknown")).lower()
            if status == "ok":
                st.markdown('<div class="sidebar-status sidebar-status-ok">● API Online</div>', unsafe_allow_html=True)
            else:
                st.markdown(
                    f'<div class="sidebar-status sidebar-status-warn">● API {status.upper()}</div>',
                    unsafe_allow_html=True,
                )
        except ApiClientError as exc:
            st.markdown('<div class="sidebar-status sidebar-status-err">● API Unreachable</div>', unsafe_allow_html=True)
            st.caption(str(exc))

        st.caption(f"Backend: `{client.base_url}`")

    if page == "Executive Overview":
        overview.render(client)
    elif page == "Campaign Performance":
        campaigns.render(client)
    elif page == "Causal Incrementality":
        incrementality.render(client)
    elif page == "Anomaly Investigation":
        anomalies.render(client)
    elif page == "AI Analyst":
        analyst.render(client)


if __name__ == "__main__":
    main()
