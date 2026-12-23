# AdTruth AI — Restaurant Advertising Incrementality Platform

**A data-driven analytics, causal inference, and grounded AI platform for evaluating the true incremental impact of Tomato Ads (Boost).**

[![Backend](https://img.shields.io/badge/Backend-FastAPI-009688)](https://fastapi.tiangolo.com/)
[![Frontend](https://img.shields.io/badge/Frontend-React%20%2B%20Vite-61DAFB)](https://react.dev/)
[![Database](https://img.shields.io/badge/Database-DuckDB-yellow)](https://duckdb.org/)
[![AI](https://img.shields.io/badge/AI-Grounded%20Analyst-purple)](https://platform.openai.com/docs/)

---

## Live Applications

| Component | Link |
|---|---|
| Main Dashboard | https://adtruth-ai-web.vercel.app/ |
| Streamlit Dashboard | https://adtruth-ai-8sjsgxfknpbqymwkz5wytk.streamlit.app/ |
| Backend API | https://adtruth-ai.onrender.com |
| API Health Check | https://adtruth-ai.onrender.com/api/v1/health |
| GitHub Repository | https://github.com/Nilesh-Rahane/adtruth-ai |

AdTruth AI provides interactive advertising analytics, causal measurement, anomaly detection, business intelligence, and budget optimization through its deployed dashboards.

---

## 1. Problem Statement

Do Tomato Ads (Boost) generate genuinely incremental restaurant orders and GMV, or does observational attribution take credit for organic demand?

Traditional 24-hour last-click attribution reports approximately 3x ROAS. However, attributed revenue does not necessarily represent revenue caused by advertising.

Three major factors can distort observational ROAS:

### Positive Self-Selection
Restaurants purchasing Boost were already performing differently before advertising:
- Average rating: 4.197 vs. 3.864.
- Standardized mean difference (SMD): 1.083.
- Pre-launch weekly orders: 30.24 vs. 24.38.
- Pre-launch order difference: +24.0%.

### Organic and Repeat-Buyer Capture
A loyal customer may click a Boost placement before placing an order they would have made anyway. Last-click attribution can credit the advertisement for that organic demand.

### Confounding Events
Staggered campaign rollout, monsoon weather, regional festivals, and the Kolkata Android 7.4.0 UPI payment outage can distort naive before-and-after comparisons.

AdTruth AI addresses these problems using a structured analytics pipeline and within-city causal inference.

---

## 2. Solution Overview

AdTruth AI combines:

- Immutable raw and reconciled clean data layers.
- A centralized semantic metrics layer.
- Staggered Difference-in-Differences causal analysis.
- Robustness and sensitivity analysis.
- A grounded AI Analyst with read-only analytics tools.
- Interactive dashboards for business decision-making.
- A budget-conserving advertising budget optimizer.

### Key Differentiators

**Data Integrity:** Raw CSVs are preserved verbatim in DuckDB `raw.*` tables, while canonicalized and deduplicated datasets are maintained in `clean.*` and analytics schemas.

**Causal Measurement:** A within-city staggered DiD engine estimates incremental impact against never-treated controls.

**Statistical Transparency:** Confidence intervals, pre-trend tests, treatment heterogeneity, and sensitivity checks are included.

**Grounded AI:** The AI Analyst uses validated read-only tools instead of arbitrary SQL execution.

**Budget Optimization:** Advertising spend recommendations are based on observational 24-hour attributed ROAS, subject to sample-size, budget-cap, and Kolkata outage guardrails.

---

## 3. Dataset and Data Quality

**Dataset period:** 6 April 2026 – 4 October 2026.

| Dataset characteristic | Value |
|---|---:|
| Raw rows | 1.65 million |
| Canonical cities | 9 |
| Restaurants | 1,080 |
| Boost-treated restaurants | 411 |
| Never-treated controls | 669 |
| Complete restaurant-weeks | 28,080 |
| Weekly observation period | 26 weeks |
| Automated validation | 30 PASS, 3 WARN, 0 FAIL |

### Reconciliation and Audit Decisions

- 1,200 duplicate order ID groups reconciled deterministically.
- 813,135 raw orders reconciled into 811,935 clean orders, with 1,200 duplicate groups preserved in the rejected-duplicates audit table.
- Missing customer IDs and legacy city aliases explicitly flagged or standardized.
- Pre-campaign clicks and impressions preserved with explicit flags.
- Kolkata Week 21 payment outage events retained and analyzed through sensitivity checks.

Anomalies are preserved and documented rather than silently discarded.

---

## 4. Headline Analytical Results

| Metric | Result | Interpretation |
|---|---:|---|
| Delivered GMV | ₹44.02 crore | Clean delivered orders |
| Unique delivered orders | 766,975 | Observed orders |
| Total ad spend | ₹77.74 lakh | Clean ad-click data |
| Click-attributed ROAS | 3.1243x | Observational |
| Causal incremental ROAS | 0.9973x | Staggered DiD |
| Incremental orders | +13,500.54 | Estimated treatment effect |
| Incremental GMV | ₹77.52 lakh | Estimated incremental GMV |
| Cost per incremental order | ₹575.80 | Estimated |
| Average order value | ₹573.98 | Observed |

### Causal Confidence Interval

**Incremental ROAS:**

0.9973x

**95% Confidence Interval:**

0.7559x – 1.2745x

**Key Business Verdict**

Boost generates statistically significant incremental demand, with an estimated increase of approximately 13,501 orders.

However, the 0.9973x Incremental ROAS point estimate is close to gross GMV break-even, and its 95% confidence interval includes 1.0x.

Therefore, profitability above break-even is not statistically established. Net restaurant margins may be negative after food costs, packaging, and commissions.

These estimates do not guarantee future incremental returns.

---

## 5. Dashboard Capabilities

AdTruth AI includes 10 dashboard pages.

| Dashboard | Capabilities |
|---|---|
| Overview | Filterable KPIs, performance summaries, and charts |
| Incrementality | Causal DiD metrics, event study, confidence intervals, and robustness analysis |
| Campaign Analytics | Campaign-level performance and objective breakdown |
| City Performance | Nine-city performance and causal comparison |
| Anomaly Detective | Data-quality validation and anomaly investigation |
| Budget Optimizer | Budget-conserving advertising spend reallocation |
| AI Analyst | Conversational analytics with grounded responses |
| Business Questions | Searchable catalog of 15 verified business questions |
| Reports | In-app reader for analytical reports |
| Restaurant Portal | Restaurant-facing demo experience |

### Data-Driven Budget Optimizer

The Budget Optimizer recommends advertising budget reallocations using historical 24-hour click-attributed ROAS.

**Key capabilities:**
- City, campaign, and cuisine-level grouping.
- Adjustable maximum budget shift.
- Budget-conserving recommendations.
- Increase, Decrease, and Hold classifications.
- Minimum sample-size requirements.
- Campaign budget-cap protection.
- Kolkata outage guardrail.
- Observational ROAS and causal iROAS shown separately.

**Production example — City grouping:**

| Metric | Result |
|---|---:|
| Current spend | ₹77.74 lakh |
| Recommended spend | ₹77.74 lakh |
| Reallocatable pool | ₹4.27 lakh |
| Increase | 3 cities |
| Decrease | 2 cities |
| Hold | 4 cities |
| Insufficient evidence | 0 |

Total recommended spend equals total current spend.

**Important:** Historical attributed ROAS is observational and must not be interpreted as incremental causal return. Budget recommendations are directional and do not guarantee incremental revenue.

---

## 6. Causal Inference Methodology

The platform implements a custom Callaway & Sant'Anna (2021)-style group-time ATT(g,t) estimator.

### Methodology Components

- Within-city staggered Difference-in-Differences.
- Never-treated control group.
- Restaurant-cluster bootstrap confidence intervals.
- Pre-treatment trend and Wald tests.
- Inverse Probability Weighting (IPW).
- 1:1 Propensity Score Matching (PSM).
- Two-Way Fixed Effects (TWFE) OLS.
- Kolkata outage sensitivity analysis.

Causal estimates are reported at platform and city levels. Campaign-level and cuisine-level causal iROAS are not inferred.

---

## 7. AI Analyst and Statistical Grounding

The AI Analyst provides conversational access to verified analytics.

### Seven Read-Only Tools

1. `get_overview`
2. `get_business_questions`
3. `get_city_metrics`
4. `get_campaign_metrics`
5. `get_incrementality`
6. `get_anomalies`
7. `get_metric_definition`

### Grounding and Security

- Pydantic-validated tool inputs.
- No arbitrary SQL execution.
- Row-specific statistical grounding auditor.
- Exact estimate and confidence-interval matching.
- Deterministic fallback when the LLM provider is unavailable.
- No API keys exposed to the frontend.
- Signed HttpOnly sessions.
- CSRF Origin/Referer validation.
- Rate limiting and request/history bounds.

The AI Analyst distinguishes live LLM responses from deterministic fallback responses.

---

## 8. Technology Stack

| Layer | Technologies |
|---|---|
| Storage and SQL | DuckDB, SQL, YAML |
| Backend | Python, FastAPI, Uvicorn |
| Data Processing | Pandas, NumPy, SciPy |
| Statistical Analysis | Statsmodels, Scikit-Learn |
| Validation | Pydantic v2 |
| AI Integration | OpenAI-compatible function calling |
| Frontend | React 18, Vite 6 |
| Styling | Tailwind CSS 3 |
| Charts | Recharts |
| Icons | Lucide React |
| Testing | Pytest, HTTPX |
| Deployment | Render, Vercel, Streamlit Cloud |

---

## 9. Architecture Overview

The application follows a layered architecture:

1. **Raw Data Layer:** Original CSV files preserved in DuckDB.
2. **Clean Data Layer:** Reconciled, standardized, and validated records.
3. **Analytics Layer:** Restaurant-week panel, semantic metrics, and causal estimates.
4. **Backend API:** FastAPI endpoints serving analytics and AI tools.
5. **Frontend Layer:** React dashboards and Streamlit integration.
6. **AI Layer:** Grounded read-only analytics assistant.

---

## 10. Local Setup and Execution

### Prerequisites

- Python 3.11 or compatible project-supported version.
- Node.js.
- npm.
- Git.

### Backend Setup

```bash
cd backend

python -m venv .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt

# Configure environment
Copy-Item .env.example .env

# Start backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API documentation:

`http://127.0.0.1:8000/docs`

Health endpoint:

`http://127.0.0.1:8000/api/v1/health`

If regenerating the data foundation from raw CSVs, run the documented database initialization and pipeline scripts in the appropriate order.

### Frontend Setup

```bash
cd frontend

npm install

npm run dev
```

Local dashboard:

`http://localhost:5173`

---

## 11. Testing and Verification

The project has undergone backend, frontend, and Streamlit validation.

| Verification | Result |
|---|---|
| Backend pytest suite | 182 passed |
| Streamlit smoke tests | 7 passed |
| Frontend production build | Passed |
| Budget Optimizer API validation | City, campaign, and cuisine |
| Budget conservation | Verified |
| Campaign budget caps | Verified |
| Kolkata guardrail | Verified |
| Error-state handling | Verified |

The tests cover the existing analytics functionality and the Budget Optimizer integration.

---

## 12. Deployment

AdTruth AI is deployed across three production services.

| Service | Platform |
|---|---|
| FastAPI backend | Render |
| Standalone React dashboard | Vercel |
| Embedded React dashboard | Streamlit Cloud |

**Backend:** https://adtruth-ai.onrender.com

**Vercel:** https://adtruth-ai-web.vercel.app/

**Streamlit:** https://adtruth-ai-8sjsgxfknpbqymwkz5wytk.streamlit.app/

---

## 13. Known Limitations

- Boost adoption is not randomized; causal interpretation depends on conditional parallel trends and the absence of unobserved time-varying confounders.
- The 95% confidence interval for iROAS includes 1.0x.
- Net margin, food costs, packaging, commissions, and long-term repeat-customer LTV are not observed.
- Possible interference and cannibalization between restaurants within the same city cannot be fully separated.
- The dataset has channel and platform breakdown limitations.
- IPW exhibits a mild early pre-trend lag in Wave 2 cohorts.

These limitations are disclosed to prevent overinterpretation of the results.

---

## 14. Documentation

The `docs/` directory contains analytical and technical documentation, including:

- AI Analyst Architecture
- Causal Methodology
- Incrementality Report
- Robustness and Kolkata Sensitivity
- Dashboard Guide
- Data Quality Audit
- Cleaning Decisions Log
- Semantic Metric Definitions
- 15 Business Questions and SQL Evidence
- **Executive Readout:** [docs/M7_EXECUTIVE_READOUT.pdf](docs/M7_EXECUTIVE_READOUT.pdf)

---

## 15. Project Objective

AdTruth AI aims to help restaurant marketplaces distinguish attributed advertising performance from genuine incremental business impact.

By combining reliable data engineering, causal inference, transparent analytics, and grounded AI, the platform supports more responsible advertising measurement and evidence-based budget decisions.

**Built for AI-Open Round 2 — Tomato Ads Challenge.**
