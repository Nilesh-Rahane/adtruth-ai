# AdTruth AI — Restaurant Advertising Incrementality Platform

AdTruth AI is an end-to-end analytics, causal inference, and grounded AI analyst platform designed to answer a core marketplace question: **do Tomato Ads (Boost) generate genuinely incremental restaurant orders and GMV, or does observational attribution take credit for organic demand?**

---

## Problem Statement & Why Last-Click ROAS Misleads

Sales reporting claims Boost delivers roughly **3x ROAS** (independently reproduced in `clean.orders` + `clean.ad_clicks` as **3.12x** under 24-hour last-click attribution). However, last-click ROAS conflates **correlation** with **causation** for three reasons:

1. **Positive Self-Selection:** Restaurants that purchased Boost were already **+0.333 stars higher rated** (`4.197` vs. `3.864`, SMD = `1.083`, *p* < 0.0001) and **+24.0% larger** in pre-launch weekly orders (`30.24` vs. `24.38`, SMD = `0.340`) than non-adopters during pre-launch Weeks 1–8.
2. **Organic & Repeat-Buyer Capture:** 24-hour last-click attribution credits an ad whenever a loyal diner clicks a Boost placement before placing an order they would likely have placed anyway.
3. **Confounding Shocks:** Staggered rollout waves (June 1 and July 27, 2026), monsoon weather, regional festivals, and a Kolkata-only **Android `7.4.0` UPI payment outage** in Dataset Week 21 (`2026-W35`) distort naive before/after comparisons.

---

## AdTruth AI Solution & Key Differentiators

- **Immutable Raw vs. Reconciled Clean Lakehouse:** Preserves raw CSVs verbatim in DuckDB `raw.*` tables while building deduplicated, canonicalized `clean.*` and `analytics.restaurant_week_panel` (`28,080` balanced restaurant-weeks) with **30 PASS, 3 WARN, 0 FAIL** automated validation checks.
- **Centralized Semantic Layer (`metrics.yaml`):** Single source of truth resolving revenue bases (`items_value_inr`), viewable vs. served impressions, and 24-hour last-click vs. causal DiD definitions.
- **Within-City Staggered DiD Engine:** Implements a custom Callaway & Sant'Anna (2021)-style group-time `ATT(g, t)` estimator stratified strictly within-city against never-treated controls (`n = 669`), paired with 400-draw Bayesian restaurant-cluster bootstrap CIs, pre-trend Wald tests, IPW, 1:1 PSM, TWFE OLS, and Kolkata outage sensitivity checks.
- **Anti-Hallucination AI Analyst:** OpenAI-compatible tool-calling agent (`7` Pydantic-validated read-only analytics tools, zero arbitrary SQL) guarded by a **row-specific statistical grounding auditor** and deterministic fallback when no LLM API key is configured or the provider is unavailable.
- **Transparent Decision Dashboard:** 8 interactive views distinguishing **Filtered View** vs. **Full Panel** metrics, **Raw Orders · Pre-Deduplication** vs. **clean.orders** series, and per-message LLM/grounding status badges.

---

## Headline Results (Dataset: `2026-04-06` to `2026-10-04`)

Across `1.65M` raw rows, `9` canonical cities, and `1,080` restaurants (`411` Boost-treated across 6 staggered cohorts; `669` never-treated controls):

| Metric | Value | 95% CI / Context |
|---|---:|---|
| **Delivered GMV** (`clean.orders`) | **₹440,228,493.00** | `766,975` unique delivered orders (`items_value_inr`) |
| **Total Ad Spend** (`clean.ad_clicks`) | **₹7,774,394.02** | `804,876` clicks (`₹7,773,625.43` in evaluated active cells) |
| **Click-Attributed ROAS (24h)** | **3.12x** (`3.1243x`) | *Observational, non-causal* (overstates causal iROAS by `3.13x`) |
| **Causal Incremental ROAS (CS-DiD)** | **0.9973x** (~`1.00x`) | **95% CI: `[0.7559x, 1.2745x]`** (*within-city staggered DiD*) |
| **Incremental Orders** | **+13,501** (`13,500.54`) | **95% CI: `[+10,667, +16,482]`**, *p* < 0.0001 (`+11.49%` lift) |
| **Incremental GMV** | **+₹77.52 lakh** (`₹7,752,443.79`) | **95% CI: `[₹58.76 lakh, ₹99.08 lakh]`** |
| **Cost per Incremental Order** | **₹575.80** | Nearly equal to AOV (**₹573.98**) |
| **Kolkata Week 21 Anomaly** | **−₹396,176 (−20.91%)** (`clean`) | Android `7.4.0` UPI regression (`64.44%` raw / `64.47%` clean fail rate) |

> **Key Business Verdict:** Boost generates statistically significant incremental demand (`+13,501` orders), but the **0.9973x** Incremental ROAS point estimate sits near gross GMV break-even and its **95% CI (`0.7559x–1.2745x`) includes `1.0x`**. Profitability above break-even is **not** statistically established, and net restaurant margin after food cost, packaging, and commissions is likely negative at current CPC prices unless offset by unmeasured long-run repeat LTV.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Storage & SQL Engine** | DuckDB (`1.1+`), immutable `raw` / `clean` / `analytics` schemas, YAML semantic layer (`PyYAML`) |
| **Backend & Causal Engine** | Python, FastAPI, Uvicorn, Pydantic v2 (`pydantic-settings`), Pandas, NumPy, SciPy, Statsmodels, Scikit-Learn, HTTPX |
| **AI Analyst & Grounding** | OpenAI-compatible function calling (Groq `openai/gpt-oss-120b` template via `backend/.env.example`), regex + structured `CIRecord` statistical grounding auditor |
| **Frontend Dashboard** | React 18, Vite 6, Tailwind CSS 3, Recharts, Lucide React |
| **Testing** | Pytest (`62` backend tests across 7 modules using `TestClient` and `httpx.MockTransport`), Vite production build (`npm run build`) |

---

## Architecture Overview

```mermaid
flowchart LR
    CSV["Raw CSVs (7 files, 1.65M rows)"] -->|"init_db.py"| RAW["DuckDB: raw.* (Immutable)"]
    RAW -->|"cleaning.py + validation.py"| CLEAN["DuckDB: clean.* + orders_rejected_duplicates"]
    RAW -->|"audit.py"| PROFILES["data/profiles/*.json"]
    CLEAN -->|"panel_builder.py"| PANEL["DuckDB: analytics.restaurant_week_panel (28,080 rows)"]
    PANEL -->|"causal_engine.py"| PROFILES
    CLEAN -->|"business_questions.py + metrics.yaml"| PROFILES

    CLEAN --> API["FastAPI Backend (:8000) /api/v1/*"]
    PANEL --> API
    PROFILES --> API

    API -->|"AnalyticsService"| UI["React + Vite Dashboard (:5173)"]
    API -->|"AnalystToolkit (7 read-only tools)"| AGENT["AdTruthAnalystAgent + Grounding Audit"]
    AGENT <-->|"OpenAI-compat tool calls (optional)"| LLM["External LLM Provider (e.g., Groq)"]
    AGENT -->|"Mode + Grounding Badges"| UI
```

---

## Dataset & Data-Quality Pipeline

- **Period & Scope:** 26 complete Monday–Sunday weeks (`2026-04-06` to `2026-10-04`, IST), `9` canonical cities, `1,080` restaurants, `411` Boost campaigns.
- **Reconciled Anomalies (Preserved & Flagged, Never Silently Dropped):**
  - `1,200` duplicate `order_id` groups (`1,195` exact + `5` non-identical) reconciled deterministically (`813,135` raw → `811,935` clean orders + `1,200` preserved in `clean.orders_rejected_duplicates`).
  - `3` of `400` missing `customer_id` orders recovered via duplicate reconciliation; `397` remain `NULL` (`is_missing_customer_id = TRUE`).
  - `369` legacy city alias rows (`New Delhi`, `Calcutta`, `Bangalore`, `Bombay`) standardized (`367` in `clean.orders`).
  - `368` pre-campaign-start clicks (`₹3,560.54`) and `271` pre-start impression rows (`1–3` days prior to `campaigns.start_date`), `1` duplicate click burst pair, and Kolkata Week 21 Android `7.4.0` UPI outage events all preserved with explicit flags.

---

## Dashboard Capabilities (8 Views)

1. **Overview:** Filterable KPI summary (`City`, `Objective`, `W1–W26`) and 6 charts with explicit **`Filtered View`** vs. **`Full Panel`** scope pills (including disclosure that *Top Campaigns* ignores week bounds).
2. **Incrementality:** Headline CS-DiD metrics, Dynamic Event Study (`e = -18..+17`) with 95% CI band, city/wave heterogeneity, Kolkata sensitivity, pre-treatment balance (SMD), and full Robustness Matrix.
3. **Campaign Analytics:** Filterable ledger across all `411` campaigns with objective breakdown, duration/bid stats, and pre-start click indicators.
4. **City Performance:** 9-city comparison joining viewable vs. served CTR, payment failure rates, GMV, and within-city causal DiD ATT and iROAS.
5. **Anomaly Detective:** Validation gate summary (`30 PASS · 3 WARN · 0 FAIL`), Android `7.4.0` payment-method breakdown, Kolkata Weeks 19–23 GMV chart (disclosed as **`Raw Orders · Pre-Deduplication`**), and dynamic Audit Findings Register.
6. **AI Analyst:** Conversational tool-calling interface showing per-message mode (`AI Analyst · Live LLM` vs. `Deterministic Fallback`), `Grounding Verified` / `Grounding Warning` badges, sanitized `llm_notice` alerts, tool call pills, KPI cards, and charts.
7. **Business Questions:** Searchable catalog of all `15` verified business questions with filters, caveats, and expandable SQL evidence.
8. **Reports:** In-app reader for all `7` markdown analytical reports served from `docs/`.

---

## AI Analyst & Statistical Grounding

- **7 Read-Only Tools:** `get_overview`, `get_business_questions`, `get_city_metrics`, `get_campaign_metrics`, `get_incrementality`, `get_anomalies`, `get_metric_definition` (all inputs strictly validated with Pydantic `extra="forbid"`).
- **Row-Specific Grounding Audit:** `audit_statistical_grounding()` in [ai_agent.py](file:///d:/AI_Open/backend/app/services/ai_agent.py) normalizes markdown bold/backticks, `\u202f` spaces, Unicode dashes, and unit suffixes (`x`, `₹`, `%`), then matches every cited CI to its exact `(analysis_key, metric_key, estimate)` record—preventing cross-row CI borrowing (e.g., headline CI borrowed for Kolkata-excluded sensitivity or PSM).
- **Transparent Degradation:** If `ADTRUTH_LLM_API_KEY` is blank or the provider returns HTTP 401/403/429/5xx or times out, the agent falls back to verified deterministic tool execution without exposing secrets or raw tracebacks.

---

## Setup & Local Demo Instructions

### 1. Environment Configuration (`backend/.env.example`)

Copy `backend/.env.example` to `backend/.env` (`ADTRUTH_LLM_API_KEY` is empty by default so the app runs cleanly without external API keys):

| Variable | Template Default (`backend/.env.example`) | Purpose |
|---|---|---|
| `ADTRUTH_LLM_PROVIDER` | `openai_compatible` | OpenAI-compatible provider mode |
| `ADTRUTH_LLM_BASE_URL` | `https://api.groq.com/openai/v1` | Base URL for Groq or other OpenAI-compatible endpoint |
| `ADTRUTH_LLM_MODEL` | `openai/gpt-oss-120b` | Model identifier sent to provider |
| `ADTRUTH_LLM_API_KEY` | *(empty)* | Optional API key; leave blank for deterministic tool-grounded mode |
| `ADTRUTH_LLM_TIMEOUT_SECONDS` | `30` | HTTP client timeout in seconds |
| `ADTRUTH_ANALYST_AUTH_REQUIRED` | `true` | Requires signed `HttpOnly` session cookie on `POST /api/v1/analyst/ask` |
| `ADTRUTH_PUBLIC_DEMO_MODE` | `true` | Enables immediate judge access via auto-issued signed `HttpOnly` demo sessions without an access code |
| `ADTRUTH_ANALYST_ACCESS_CODE` | *(empty)* | Optional operator access code when `ADTRUTH_PUBLIC_DEMO_MODE=false` |
| `ADTRUTH_JUDGE_DEMO_ACCESS_CODE` | *(empty)* | Optional judge access code when `ADTRUTH_PUBLIC_DEMO_MODE=false` |

### Public Demo Mode & Security Architecture

- **Public Analytics:** All 7 analytical dashboard views (`Overview`, `Incrementality`, `Campaign Analytics`, `City Performance`, `Anomaly Detective`, `Business Questions`, `Reports`) are accessible without authentication.
- **Immediate Judge Access (`ADTRUTH_PUBLIC_DEMO_MODE=true`):** Opening **AI Analyst** automatically establishes a restricted, signed `HttpOnly` session cookie (`adtruth_analyst_session`) with no login or access code prompt.
- **Preserved Protections:** `POST /api/v1/analyst/ask` still enforces signed `HttpOnly` session verification, CSRF `Origin`/`Referer` validation, per-client rate limiting, request/history bounds, and the 7-tool read-only allowlist. The backend LLM API key is never exposed to the browser.
- **Optional Lockdown:** Set `ADTRUTH_PUBLIC_DEMO_MODE=false` with `ADTRUTH_ANALYST_ACCESS_CODE` (or `ADTRUTH_JUDGE_DEMO_ACCESS_CODE`) to require an access code before issuing sessions.

### 2. Backend Setup & Run

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

Copy-Item .env.example .env

# Run data foundation (if regenerating DuckDB / profiles from raw CSVs)
python scripts/init_db.py
python scripts/run_pipeline.py
python scripts/run_analytics.py

# Start FastAPI server
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- **Interactive API Docs (Swagger UI):** `http://127.0.0.1:8000/docs`
- **Health Check:** `http://127.0.0.1:8000/api/v1/health`

### 3. Frontend Setup & Run

```powershell
cd frontend
npm install
npm run dev
```

- **Local Dashboard URL:** `http://localhost:5173` (Vite proxies `/api/*` to `http://127.0.0.1:8000`).
- **Note:** AdTruth AI is configured and verified for local execution; no public cloud deployment is claimed.

### 4. Testing & Build Verification

```powershell
# Full backend test suite (62 tests across 7 modules; uses mocked HTTP transport for LLM tests)
cd backend
.\.venv\Scripts\pytest.exe -v

# Frontend production bundle check
cd frontend
npm run build
```

---

## Known Limitations

1. **Non-Randomized Treatment Assignment:** Boost was self-selected by restaurants; causal validity relies on conditional within-city parallel trends and no unobserved time-varying confounders coinciding with campaign start dates.
2. **Uncertainty Spans Break-Even (`1.0x`):** The 95% CI for Incremental ROAS (`0.7559x–1.2745x`) includes `1.0x`, so profitability above break-even is not statistically established.
3. **No Net Margin COGS or Long-Run LTV:** Revenue uses pre-discount food `items_value_inr` over 26 weeks; restaurant food cost, packaging, commissions, and 12-month repeat customer LTV are unobserved.
4. **SUTVA / Possible Cannibalization:** Within-city DiD does not separate market expansion from share-stealing against control restaurants in the same city.
5. **Channel & Event Gaps:** Zero `web` rows exist in `ad_clicks.csv`, and `ad_impressions.csv` has no platform breakdown; IPW weighting exhibits a mild early pre-trend lag (*p* = `0.0113`) in Wave 2 cohorts.

---

## Documentation Index

- [AI Analyst Architecture](docs/ai_architecture.md)
- [Causal Methodology](docs/causal_methodology.md)
- [Incrementality Report](docs/incrementality_report.md)
- [Robustness & Kolkata Sensitivity](docs/robustness_report.md)
- [Dashboard Guide](docs/dashboard_guide.md)
- [Data Quality Audit](docs/data_quality_report.md)
- [Cleaning Decisions Log](docs/cleaning_decisions.md)
- [Semantic Metric Definitions](docs/metric_definitions.md)
- [15 Business Questions & SQL](docs/business_question_answers.md)
