# AdTruth AI — Dashboard Guide

Frontend stack: **React 18 + Vite 6 + Tailwind CSS 3 + Recharts + Lucide Icons**.
Vite dev server (`http://localhost:5173`) proxies `/api/*` to FastAPI at `http://127.0.0.1:8000` ([vite.config.js](file:///d:/AI_Open/frontend/vite.config.js)).

---

## 1. Sidebar Navigation (8 Dashboard Sections)

| # | Section | Component | Primary Endpoint(s) | Purpose |
|---|---|---|---|---|
| 1 | **Overview** | [OverviewPage.jsx](file:///d:/AI_Open/frontend/src/pages/OverviewPage.jsx) | `/api/v1/analytics/overview`, `/cities`, `/campaigns` | Filterable executive KPIs & trend charts vs. full-panel causal benchmarks |
| 2 | **Incrementality** | [IncrementalityPage.jsx](file:///d:/AI_Open/frontend/src/pages/IncrementalityPage.jsx) | `/api/v1/analytics/incrementality` | Staggered CS-DiD ATT, dynamic event study, city/wave heterogeneity, balance & robustness |
| 3 | **Campaign Analytics** | [CampaignsPage.jsx](file:///d:/AI_Open/frontend/src/pages/CampaignsPage.jsx) | `/api/v1/analytics/campaigns` | Filterable 411-campaign spend, CTR, duration, bid, and pre-start click flags |
| 4 | **City Performance** | [CitiesPage.jsx](file:///d:/AI_Open/frontend/src/pages/CitiesPage.jsx) | `/api/v1/analytics/cities` | 9-city viewable vs. served CTR, payment health, GMV, and causal DiD summary |
| 5 | **Anomaly Detective** | [AnomaliesPage.jsx](file:///d:/AI_Open/frontend/src/pages/AnomaliesPage.jsx) | `/api/v1/analytics/anomalies` | Validation gate (`30 PASS · 3 WARN · 0 FAIL`), Kolkata `7.4.0` outage, and audit register |
| 6 | **AI Analyst** | [AnalystPage.jsx](file:///d:/AI_Open/frontend/src/pages/AnalystPage.jsx) | `/api/v1/analyst/suggestions`, `/ask` | Grounded tool-calling Q&A with mode, grounding, and notice badges |
| 7 | **Business Questions** | [QuestionsPage.jsx](file:///d:/AI_Open/frontend/src/pages/QuestionsPage.jsx) | `/api/v1/analytics/questions` | Searchable ledger of all 15 verified answers with filters, caveats, and SQL |
| 8 | **Reports** | [ReportsPage.jsx](file:///d:/AI_Open/frontend/src/pages/ReportsPage.jsx) | `/api/v1/analytics/reports` | Read-only markdown viewer for the 7 analytical reports in `docs/` |

---

## 2. Overview Page: Filters & `Filtered View` vs. `Full Panel` Scope

The Overview header provides four server-driven filter controls:
- **City:** All Cities or any of the 9 canonical cities (`Ahmedabad`, `Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Jaipur`, `Kolkata`, `Mumbai`, `Pune`).
- **Campaign Objective:** All Objectives, `orders`, or `visibility`.
- **Week Range (`startWeek`–`endWeek`):** Dataset Weeks `W1`–`W26` (`2026-04-06` to `2026-10-04`).

Every KPI card and chart on `OverviewPage` displays a compact **`Filtered View`** (blue) or **`Full Panel`** (neutral slate) scope badge matching its true API behavior:

| Overview Element | API Source | Responds to Filters? | Scope Badge Behavior |
|---|---|---|---|
| **Delivered GMV** | `summary.filtered_delivered_gmv_inr` (filtered) / `semantic_metrics.gmv.value` (unfiltered) | Yes (City, Objective, Weeks) | `Filtered View` when filtered; `Full Panel` otherwise |
| **Total Ad Spend** | `summary.filtered_ad_spend_inr` (filtered) / `semantic_metrics.ad_spend.value` (unfiltered) | Yes (City, Objective, Weeks) | `Filtered View` when filtered; `Full Panel` otherwise |
| **Boost Restaurants** | `summary.boost_restaurants` / `summary.total_restaurants` | Yes (City, Objective, Weeks) | `Filtered View` when filtered; `Full Panel` otherwise |
| **Click-Attributed ROAS** | `causal_incrementality.observational_click_attributed_roas_24h` | **No** | Always **`Full Panel`** |
| **Incremental ROAS** | `causal_incrementality.incremental_roas` | **No** | Always **`Full Panel`** |
| **Incremental Orders** | `causal_incrementality.incremental_orders` (+ `cost_per_incremental_order_inr`, `average_order_value`) | **No** | Always **`Full Panel`** |
| **Weekly Delivered GMV Trend** | `overview.weekly_trend` | Yes (City, Objective, Weeks) | `Filtered View` when filtered; `Full Panel` otherwise |
| **Weekly Delivered Orders Trend** | `overview.weekly_trend` | Yes (City, Objective, Weeks) | `Filtered View` when filtered; `Full Panel` otherwise |
| **Top Campaigns by Ad Spend** | `/api/v1/analytics/campaigns?limit=12` | **Partial (City & Objective only)** | `Filtered View` only when `city` or `objective` is selected; `Full Panel` when only week bounds change, with subtitle `"· ignores week filter"` |
| **Ad Spend vs Incremental GMV** | `overview.causal_incrementality` | **No** | Always **`Full Panel`** |
| **Click-Attributed vs Incremental ROAS** | `overview.causal_incrementality` | **No** | Always **`Full Panel`** |
| **City-Wise Delivered GMV & Causal iROAS** | `/api/v1/analytics/cities` | **No** | Always **`Full Panel`** |

> **Why Top Campaigns ignores week filters:** `/api/v1/analytics/campaigns` aggregates lifetime campaign metrics (`spend_inr`, `clicks`, `ctr_viewable`, `pre_start_clicks`) across each campaign's schedule and accepts only `city`, `objective`, and `limit` query parameters.

---

## 3. Anomaly Detective: `raw.orders` vs. `clean.orders` Disclosure

On [AnomaliesPage.jsx](file:///d:/AI_Open/frontend/src/pages/AnomaliesPage.jsx):
- **`Kolkata Delivered GMV (Weeks 19–23)`** displays a **`Raw Orders · Pre-Deduplication`** badge and an explicit note below the chart:
  > *"This anomaly series uses `raw.orders` before duplicate reconciliation. Canonical GMV and Business Question 10 use clean, deduplicated delivered orders."*
- **Why both figures exist:**
  - **`raw.orders` (`kolkata_weeks_19_to_23` in `/api/v1/analytics/anomalies`):** Week 20 = `₹1,898,272` (`3,348` delivered rows) → Week 21 = `₹1,502,415` (`2,709` delivered rows) = **`−₹3,95,857` (`−20.85%`)**. Includes `4` rejected duplicate delivered orders (`₹3,252`) in Week 20 and `5` (`₹3,571`) in Week 21.
  - **`clean.orders` (canonical GMV & Business Question 10):** Week 20 = `₹1,895,020` (`3,344` delivered orders) → Week 21 = `₹1,498,844` (`2,704` delivered orders) = **`−₹396,176.00` (`−20.91%`)**.
- **Audit Findings Register:** Card titles dynamically bind exact counts/costs from `audit_findings` (`duplicate_order_id_groups`, `raw_null_customer_rows`, `total_raw_mismatched_rows`, `total_pre_start_clicks`, summed click cost, `impression_rows`, campaign rollout counts, and duplicate burst pair IDs).

---

## 4. Incrementality, Campaigns, Cities, Questions & Reports

- **Incrementality (`IncrementalityPage.jsx`):** Dynamically renders `propensity_diagnostics.psm_matched_unique_restaurants` (`635 rest.`), `ipw_control_effective_sample_size` (`240.9`), `cs_did_ipw_orders_pretrend.p_value` (`p=0.0113`), `cs_did_ipw_inc_roas.estimate` (`1.03x`), `n_treated_restaurant_weeks` (`4,573`), and `selection_diagnostics` sample sizes (`411` / `669`), showing `"unavailable"` if any field is missing.
- **Campaign Analytics (`CampaignsPage.jsx`):** City & objective filters, campaign summary cards, spend chart, and sortable campaign table with pre-start click warnings.
- **City Performance (`CitiesPage.jsx`):** Compares viewable vs. served CTR, payment failure rates (highlighting Kolkata), and city-level causal DiD ATT and iROAS.
- **Business Questions (`QuestionsPage.jsx`):** Client-side search across all 15 questions, displaying `metric_key`, filters, caveats, and expandable DuckDB SQL queries.
- **Reports (`ReportsPage.jsx`):** Renders the 7 generated markdown reports served by `GET /api/v1/analytics/reports` (`incrementality_report.md`, `causal_methodology.md`, `robustness_report.md`, `business_question_answers.md`, `data_quality_report.md`, `cleaning_decisions.md`, `metric_definitions.md`).

---

## 5. AI Analyst Usage & Response Badges

On [AnalystPage.jsx](file:///d:/AI_Open/frontend/src/pages/AnalystPage.jsx):

1. **Global Header Badges:**
   - **Configuration pill:** `"LLM Configured (<provider> · <model>)"` when `llm_configured` is true, or `"Tool-Grounded Mode (No LLM Key)"` when unconfigured. Configured status does **not** guarantee every reply used the live LLM.
   - **Latest Reply pill:** Reflects the most recent assistant message's actual outcome (`Live LLM`, `Deterministic Fallback`, `Fallback Notice`, or `Grounding Warning`).
2. **Per-Message Badges (on every assistant turn):**
   - **Mode badge:** `AI Analyst · Live LLM` (`llm_tool_calling`, teal) or `Deterministic Fallback` (`tool_grounded_fallback`, neutral slate).
   - **Grounding badge:**
     - `Grounding Verified · N CI checked` (green): every extracted confidence interval matched its exact `(analysis_key, metric_key, estimate)` record in backend tool outputs. *(Does not claim non-CI prose statements are verified.)*
     - `Grounding Warning · K unverified CI` (rose): one or more cited intervals failed row-specific verification and were quarantined in the appended guardrail note.
   - **Provider/Model chip:** Shown only when `provider`/`model` metadata is available on the response (hidden on fallback replies where `model` is null).
   - **Tool pills:** Monospace chips showing exact tool invocations (e.g., `get_incrementality()`).
   - **LLM Notice banner:** Amber warning rendered above the answer whenever `llm_notice` is present (with client-side redaction of any sensitive tokens).

---

## 6. Local Development

```powershell
# Terminal 1 — Backend
cd d:\AI_Open\backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend
cd d:\AI_Open\frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Production bundle check: `npm run build`.

---

## 9. Restaurant Portal & Judge Demo Access

- **Restaurant Partner Portal (`Restaurant Portal` in sidebar):** Provides an isolated, owner-friendly view of a single restaurant's delivered sales, ad spend, 24-hour click-attributed orders/GMV, weekly trend, Boost campaign summary, and platform-wide causal context.
- **Judge Demo Access (`Explore Demo Dashboard`):** Calls `POST /api/v1/restaurant/demo-session`, which issues a standard signed `HttpOnly` cookie (`adtruth_restaurant_session`) locked strictly to the synthetic sample restaurant `RAHM001`.
- **Read-Only Isolation:** Demo and standard restaurant sessions are strictly read-only, enforce server-side `WHERE restaurant_id = ?` scoping from the verified cookie, reject conflicting `?restaurant_id=...` parameters with `HTTP 403`, and do not affect AI Analyst sessions.
