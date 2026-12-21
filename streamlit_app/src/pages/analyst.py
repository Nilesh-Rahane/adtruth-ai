"""Page 5: AI Analyst for AdTruth AI Streamlit.

Reuses FastAPI /api/v1/analyst/* endpoints with HttpOnly session cookie handling.
Never calls Groq directly or exposes secrets.
"""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.api_client import AdTruthApiClient, ApiClientError
from src.theme import TEAL_600, apply_plotly_theme, render_page_header


def _ensure_session_checked(client: AdTruthApiClient) -> Dict[str, Any]:
    if "analyst_session" not in st.session_state:
        try:
            sess = client.analyst_session()
            if sess.get("auth_required") and not sess.get("authenticated") and not sess.get("access_code_required"):
                sess = client.create_analyst_session()
            st.session_state["analyst_session"] = sess
        except ApiClientError as exc:
            st.session_state["analyst_session"] = {
                "authenticated": False,
                "auth_required": True,
                "access_code_required": False,
                "error": str(exc),
            }
    return st.session_state["analyst_session"]


def _render_badges(meta: Dict[str, Any]) -> None:
    parts: List[str] = []
    mode = meta.get("mode")
    if mode == "llm_tool_calling":
        parts.append('<span class="badge-ok">AI Analyst · Live LLM</span>')
    elif mode == "tool_grounded_fallback":
        parts.append('<span class="badge-neutral">Deterministic Fallback</span>')
    elif isinstance(mode, str) and mode:
        parts.append(f'<span class="badge-neutral">Mode: {mode}</span>')

    audit = meta.get("grounding_audit")
    if isinstance(audit, dict) and isinstance(audit.get("verified"), bool):
        ungrounded = audit.get("ungrounded_ci_claims") or []
        v_cnt = audit.get("verified_ci_count")
        if audit["verified"] and len(ungrounded) == 0:
            cnt_txt = f" · {v_cnt} CI checked" if isinstance(v_cnt, int) else ""
            parts.append(f'<span class="badge-ok">Grounding Verified{cnt_txt}</span>')
        else:
            parts.append(f'<span class="badge-warn">Grounding Warning · {len(ungrounded)} unverified CI</span>')

    provider = meta.get("provider")
    model = meta.get("model")
    if model and provider:
        parts.append(f'<span class="badge-neutral">{provider} · {model}</span>')
    elif model:
        parts.append(f'<span class="badge-neutral">{model}</span>')

    tools_used = meta.get("tools_used") or []
    for t in tools_used:
        if isinstance(t, dict) and isinstance(t.get("tool"), str):
            parts.append(f'<span class="badge-neutral">{t["tool"]}()</span>')

    if parts:
        st.markdown(" ".join(parts), unsafe_allow_html=True)


def render(client: AdTruthApiClient) -> None:
    render_page_header(
        "AI Analyst",
        "Tool-calling analytics agent grounded in verified FastAPI backend services, DuckDB metrics, and statistical CI verification.",
    )

    if "analyst_messages" not in st.session_state:
        st.session_state["analyst_messages"] = []

    try:
        meta = client.analyst_suggestions()
    except ApiClientError as exc:
        st.error(f"Unable to reach AI Analyst backend: {exc}")
        return

    sess = _ensure_session_checked(client)

    # Global status bar
    c1, c2 = st.columns([2, 1])
    with c1:
        if meta.get("llm_configured"):
            st.caption(f"Configured Provider: `{meta.get('provider')}` · Model: `{meta.get('model')}` (falls back deterministically if provider quota/rate limit is hit)")
        else:
            st.caption("No external LLM key configured on backend; running in verified deterministic tool-grounded mode.")
    with c2:
        if sess.get("authenticated"):
            mode_lbl = "Public Demo · Protected Session" if sess.get("public_demo_mode") else "Authenticated Session"
            st.markdown(f'<div style="text-align:right"><span class="badge-ok">{mode_lbl}</span></div>', unsafe_allow_html=True)

    # Access-code gate if backend requires an access code
    if sess.get("auth_required") and not sess.get("authenticated") and sess.get("access_code_required"):
        with st.form("analyst_unlock_form"):
            st.warning("AI Analyst Session Required: enter the configured access code to establish a signed HttpOnly session.")
            code = st.text_input("Access Code", type="password", placeholder="Enter analyst or demo access code")
            if st.form_submit_button("Unlock Session"):
                try:
                    issued = client.create_analyst_session(code.strip())
                    st.session_state["analyst_session"] = issued
                    st.rerun()
                except ApiClientError as exc:
                    st.error(f"Unlock failed: {exc}")
        return

    # Suggested questions
    suggestions: List[str] = meta.get("suggestions") or []
    if suggestions and not st.session_state["analyst_messages"]:
        st.markdown("**Suggested Questions:**")
        cols = st.columns(3)
        for idx, sq in enumerate(suggestions[:6]):
            if cols[idx % 3].button(sq, key=f"sq_{idx}", use_container_width=True):
                st.session_state["pending_analyst_question"] = sq

    # Render conversation history
    for msg in st.session_state["analyst_messages"]:
        with st.chat_message(msg["role"]):
            if msg["role"] == "assistant" and isinstance(msg.get("meta"), dict):
                m_meta = msg["meta"]
                _render_badges(m_meta)
                if m_meta.get("llm_notice"):
                    st.warning(str(m_meta["llm_notice"]))
            st.markdown(msg["content"])
            if msg["role"] == "assistant" and isinstance(msg.get("meta"), dict):
                m_meta = msg["meta"]
                kpis = m_meta.get("kpi_cards") or []
                if kpis:
                    k_cols = st.columns(min(4, len(kpis)))
                    for i, kc in enumerate(kpis[:4]):
                        k_cols[i].metric(str(kc.get("label", "")), str(kc.get("value", "")), str(kc.get("sub", "")))
                chart = m_meta.get("chart")
                if isinstance(chart, dict) and chart.get("data"):
                    df_ch = pd.DataFrame(chart["data"])
                    if chart.get("xKey") in df_ch and chart.get("yKey") in df_ch:
                        fig = go.Figure(
                            data=[
                                go.Bar(
                                    x=df_ch[chart["xKey"]],
                                    y=df_ch[chart["yKey"]],
                                    marker_color=TEAL_600,
                                )
                            ]
                        )
                        fig = apply_plotly_theme(fig, title=str(chart.get("title", "")), height=280)
                        st.plotly_chart(fig, use_container_width=True)
                lims = m_meta.get("limitations") or []
                if lims:
                    st.caption("Limitations: " + " · ".join(str(x) for x in lims))

    prompt = st.chat_input("Ask about Boost profitability, Kolkata W21, cities, or campaigns...")
    if not prompt and st.session_state.get("pending_analyst_question"):
        prompt = st.session_state.pop("pending_analyst_question")

    if prompt and prompt.strip():
        clean_q = prompt.strip()
        history = [
            {"role": m["role"], "content": m["content"]}
            for m in st.session_state["analyst_messages"]
            if m.get("role") in {"user", "assistant"} and isinstance(m.get("content"), str) and m["content"].strip()
        ]
        st.session_state["analyst_messages"].append({"role": "user", "content": clean_q})
        try:
            with st.spinner("Running verified backend analytics tools..."):
                res = client.ask_analyst(clean_q, history=history)
            st.session_state["analyst_messages"].append(
                {"role": "assistant", "content": res.get("answer", ""), "meta": res}
            )
            st.rerun()
        except ApiClientError as exc:
            if exc.status_code == 401:
                st.session_state.pop("analyst_session", None)
            st.error(f"AI Analyst request failed: {exc}")
