"""Smoke & security tests for the Streamlit-hosted React + Vite production bundle."""

from __future__ import annotations

import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

STREAMLIT_APP_DIR = Path(__file__).resolve().parents[1]
APP_FILE = str(STREAMLIT_APP_DIR / "app.py")
REACT_BUILD_DIR = STREAMLIT_APP_DIR / "react_build"


def test_react_build_assets_backend_url_and_no_secrets() -> None:
    index_file = REACT_BUILD_DIR / "index.html"
    assert index_file.is_file(), "streamlit_app/react_build/index.html must exist"
    index_html = index_file.read_text(encoding="utf-8")
    assert "./assets/" in index_html, "Streamlit component build must use relative ./assets/ paths"

    js_files = list((REACT_BUILD_DIR / "assets").glob("*.js"))
    css_files = list((REACT_BUILD_DIR / "assets").glob("*.css"))
    assert len(js_files) >= 1
    assert len(css_files) >= 1

    secret_pattern = re.compile(
        r"(gsk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{10,}|"
        r"ADTRUTH_(?:LLM_API_KEY|SESSION_SECRET|ANALYST_ACCESS_CODE|JUDGE_DEMO_ACCESS_CODE)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{8,}|"
        r"VITE_[A-Z0-9_]*(?:API_KEY|SECRET|ACCESS_CODE|PASSWORD)[A-Z0-9_]*)"
    )

    found_prod_backend = False
    found_handshake = False
    for js_file in js_files:
        content = js_file.read_text(encoding="utf-8", errors="ignore")
        if "https://adtruth-ai.onrender.com" in content:
            found_prod_backend = True
        if "streamlit:componentReady" in content and "streamlit:setFrameHeight" in content:
            found_handshake = True
        assert "localhost:8000" not in content
        assert "127.0.0.1:8000" not in content
        assert not secret_pattern.search(content), f"Unexpected secret pattern in {js_file.name}"

    assert found_prod_backend, "Production Render backend URL must be embedded in react_build JS"
    assert found_handshake, "Streamlit componentReady & setFrameHeight handshake must be embedded in react_build JS"


def test_streamlit_app_renders_declared_react_component_without_exception() -> None:
    at = AppTest.from_file(APP_FILE, default_timeout=15)
    at.run()
    assert not at.exception
    assert len(at.error) == 0
