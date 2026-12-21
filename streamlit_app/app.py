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
        st.markdown("### AdTruth AI")
        st.caption("Causal Advertising Incrementality Platform")
        st.divider()

        page = st.radio(
            "Navigation",
            [
                "Executive Overview",
                "Campaign Performance",
                "Causal Incrementality",
                "Anomaly Investigation",
                "AI Analyst",
            ],
            label_visibility="collapsed",
        )

        st.divider()
        try:
            health = client.health()
            status = health.get("status", "unknown")
            if status == "ok":
                st.success(f"API Status: {status.upper()}")
            else:
                st.warning(f"API Status: {status}")
        except ApiClientError as exc:
            st.error("API Status: UNREACHABLE")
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
