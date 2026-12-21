# AdTruth AI — Streamlit Submission Dashboard

Standalone Streamlit frontend for the **AdTruth AI** competition submission, connecting to the existing FastAPI backend without duplicating analytics, causal inference, or LLM logic.

## Features

1. **Executive Overview:** Filterable 26-week GMV & ad spend trends, observational vs. causal ROAS comparison, incremental orders/GMV with 95% CIs, and `Filtered View` / `Full Panel` scope badges.
2. **Campaign Performance:** Objective breakdown (`orders` vs. `visibility`), top campaigns by spend, duration/early-termination counts, city-level campaign metrics, and pre-start click/impression flags.
3. **Causal Incrementality:** Callaway & Sant'Anna staggered DiD estimates, event-study dynamics with 95% cluster-bootstrap CIs, city-wise heterogeneity, and PSM/IPW/pre-trend diagnostics.
4. **Anomaly Investigation:** Kolkata W20/W21 Android `7.4.0` UPI outage, `raw.orders` vs. `clean.orders` GMV reconciliation (explaining the `₹319` difference from 5 vs. 4 duplicate delivered rows), and all 8 data-quality audit findings.
5. **AI Analyst:** Reuses `/api/v1/analyst/session`, `/api/v1/analyst/suggestions`, and `/api/v1/analyst/ask` with `HttpOnly` session cookies, supporting both Public Demo Mode and access-code unlock, Live LLM vs. deterministic fallback badges, and CI grounding verification.

## Configuration

Set the FastAPI backend URL via environment variable or `.streamlit/secrets.toml`:

```toml
# .streamlit/secrets.toml (do not commit secrets)
ADTRUTH_BACKEND_URL = "http://127.0.0.1:8000"
# Optional: set when calling a cross-origin production backend with CORS/CSRF origin checks
# ADTRUTH_APP_ORIGIN = "https://your-streamlit-app.streamlit.app"
```

Never place `ADTRUTH_LLM_API_KEY`, `ADTRUTH_SESSION_SECRET`, or `ADTRUTH_ANALYST_ACCESS_CODE` in Streamlit configuration.

## Local Run

1. Start the FastAPI backend from `D:\AI_Open\backend`:

   ```powershell
   .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
   ```

2. Start the Streamlit dashboard from `D:\AI_Open\streamlit_app`:

   ```powershell
   pip install -r requirements.txt
   streamlit run app.py
   ```

## Tests

```powershell
cd D:\AI_Open\streamlit_app
pytest -v
```
