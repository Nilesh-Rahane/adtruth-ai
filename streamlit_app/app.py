"""Streamlit Community Cloud wrapper hosting the AdTruth AI React + Vite dashboard."""

from __future__ import annotations

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(
    page_title="AdTruth AI · Causal Ad Incrementality",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

REACT_BUILD_DIR = Path(__file__).resolve().parent / "react_build"

_adtruth_react_component = components.declare_component(
    "adtruth_react_dashboard",
    path=str(REACT_BUILD_DIR),
)


def _inject_fullbleed_css() -> None:
    st.markdown(
        """
        <style>
        header[data-testid="stHeader"],
        #MainMenu,
        footer,
        section[data-testid="stSidebar"] {
            display: none !important;
        }
        .block-container {
            padding: 0 !important;
            margin: 0 !important;
            max-width: 100% !important;
        }
        iframe[title="adtruth_react_dashboard.adtruth_react_dashboard"] {
            width: 100% !important;
            height: 100vh !important;
            min-height: 760px !important;
            border: none !important;
            display: block !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    _inject_fullbleed_css()
    if not (REACT_BUILD_DIR / "index.html").is_file():
        st.error("React production bundle not found in streamlit_app/react_build.")
        return
    _adtruth_react_component(key="adtruth_react_app")


if __name__ == "__main__":
    main()
