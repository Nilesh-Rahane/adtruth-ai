# AdTruth AI — M5 Final Dashboard Verification Report

**Date:** 2026-12-22  
**Workspace:** `D:\AI_Open`  
**Scope:** Ads Team Dashboard (8 pages, including Anomaly Alerts & Week-21 LMDI UI) + Restaurant-Facing Dashboard (`RestaurantPortalPage`) + Security, Responsiveness & Regression Verification  
**Mode:** Post-UI-update regression audit (no raw CSVs, DuckDB tables, or M1–M6 analytics modified)

---

## 1. Executive Summary & Revised M5 Score Assessment

| Area | Status | Notes |
|---|---|---|
| Ads Team Dashboard (8 Pages & Navigation) | **PASS** | All 8 pages registered in `App.jsx` & `Sidebar.jsx`, backed by live FastAPI + DuckDB endpoints |
| Ads Team Filters (City, Objective, Week / Restaurant & Campaign) | **PARTIAL** | City, Objective, and Week (W1–W26) filters work on `OverviewPage.jsx` and `CampaignsPage.jsx`; no standalone `restaurant_id` or `campaign_id` dropdown filter exists on Ads Team pages |
| Automated Anomaly Alerts (49 / 9 / 24 / 16) | **PASS** | `AnomaliesPage.jsx` dynamically renders `anomaly_alerts` (`49` total, `9` Critical, `24` Warning, `16` Info), interactive severity filter pills (`All`, `Critical`, `Warning`, `Info`), observed/baseline/deviation metrics, explanations, and fallback states |
| Week-21 GMV Decomposition & Kolkata Root Cause | **PASS** | `AnomaliesPage.jsx` dynamically renders `week21_gmv_decomposition`: All-India LMDI (`+₹114,736` = `+₹457,749.94` Traffic `−₹371,483.73` Conversion `+₹28,469.79` AOV, residual `₹0.00`), 9-city table highlighting `Kolkata`, Kolkata platform & Android 7.4.0 × UPI drill-down, and raw-vs-clean reconciliation |
| Attributed ROAS vs Causal iROAS Distinction | **PASS** | Clearly separated (`3.12x` observational 24h click-attributed vs `0.9973x` causal DiD, 95% CI `[0.7559x, 1.2745x]`) across `OverviewPage.jsx` and `IncrementalityPage.jsx` |
| Backend API vs Displayed Metrics Consistency | **PASS** | Verified directly via `TestClient` against `create_app()` |
| Restaurant-Facing Dashboard & Judge Demo Access (`RAHM001`) | **PASS** | Navigation, `RAHM001` demo login, server-side isolation, KPIs, weekly chart, campaign summary, recommendations, disclaimers, refresh, and logout verified |
| Quality, Error/Loading States & Security | **PASS** | `LoadingState`/`ErrorState`, responsive Tailwind grids, `overflow-x-auto` tables, strict read-only DuckDB queries, `HttpOnly` HMAC cookies, CSRF/Origin checks |
| Automated Tests (Backend, Build, Playwright) | **PARTIAL** | Complete backend `pytest`: **175/175 passed**; Frontend `vite build`: **passed** (`4.20s`); Playwright browser tests not executed locally because Playwright Chromium headless shell binary is not installed (`Test-Path` returned `False`) |

**Revised M5 Score Assessment:** **9.3 / 10 (Competition-Ready)**
- **Resolved since initial audit:** `AnomaliesPage.jsx` (`+456 / -1` lines) now surfaces both the 49 automated anomaly alerts with severity filtering and the exact LMDI Week-21 GMV decomposition + Kolkata drill-down + raw-vs-clean reconciliation directly from API responses.
- **Remaining minor limitations:** (1) Ads Team pages filter by City, Objective, and Week rather than individual `restaurant_id` or `campaign_id` selectors (restaurant-level analytics are served via the isolated Restaurant Portal); (2) Playwright Chromium browser tests require `npx playwright install` locally, and live cross-site `SameSite=None` cookie behavior inside the Streamlit Cloud `<iframe>` requires live browser verification against the deployed URLs.

---

## 2. Regression Audit of `AnomaliesPage.jsx`

Inspected `git diff --stat -- frontend/src/pages/AnomaliesPage.jsx` (`456 insertions(+), 1 deletion(-)`):
- **Dynamic Alert Counts & Severity Filters — PASS:**
  - Summary KPI cards bind directly to `alertSummary.total_alerts`, `alertSummary.critical_count`, `alertSummary.warning_count`, and `alertSummary.info_count`.
  - Severity filter buttons (`All`, `Critical`, `Warning`, `Info`) filter `anomaly_alerts.alerts` by `alert.severity` without any hardcoded counts.
  - Each alert card renders `severity`, `city`, `platform` (`All platforms` fallback), `dataset_week`, `iso_week`, `period_date`, metric label, `observed_value`, `baseline_value`, `deviation`, `reason`, and `recommended_investigation`.
- **Week-21 LMDI Exact Reconciliation — PASS:**
  - Binds directly to `week21_gmv_decomposition.all_india`:
    - `delivered_gmv_delta_inr`: `+₹114,736` (`+0.67%`)
    - `traffic_contribution_inr`: `+₹457,749.94`
    - `conversion_contribution_inr`: `−₹371,483.73`
    - `aov_contribution_inr`: `+₹28,469.79`
    - `reconciled_sum_inr`: `+₹114,736.00`, `reconciliation_residual_inr`: `₹0.00`
    - `largest_negative_contributor_city`: `Kolkata`
- **Kolkata Drill-Down & Raw vs Clean Disclosures — PASS:**
  - Preserves `"Raw Orders · Pre-Deduplication"` badge and `raw.orders` vs clean deduplicated orders note on the Kolkata Weeks 19–23 chart.
  - Renders `kolkata_drilldown.by_platform` (Android, iOS, Web), `kolkata_drilldown.week21_android_version_by_payment` (highlighting `7.4.0` + `UPI`), `correlation_vs_causation`, and `raw_vs_clean_reconciliation` (`-₹395,857` raw vs `-₹396,176` clean, `₹319` difference).
  - Preserves graceful fallback states when `anomaly_alerts` or `week21_gmv_decomposition` is omitted in mocked tests.

---

## 3. Ads Team & Restaurant Portal Verification

- **All 8 Ads Team Pages — PASS:** `OverviewPage`, `CitiesPage`, `CampaignsPage`, `IncrementalityPage`, `AnomaliesPage`, `AnalystPage`, `QuestionsPage`, and `ReportsPage` remain intact in [App.jsx](file:///d:/AI_Open/frontend/src/App.jsx) and [Sidebar.jsx](file:///d:/AI_Open/frontend/src/components/Sidebar.jsx).
- **Restaurant Portal & Judge Demo Access (`RAHM001`) — PASS:** [restaurant_portal.py](file:///d:/AI_Open/backend/app/api/restaurant_portal.py), [restaurant_portal_service.py](file:///d:/AI_Open/backend/app/services/restaurant_portal_service.py), [RestaurantPortalPage.jsx](file:///d:/AI_Open/frontend/src/pages/RestaurantPortalPage.jsx), and `test_restaurant_portal.py` (9/9 pass) remain untouched and passing.

---

## 4. Automated Test & Build Results (Post-Edit)

1. **Complete Backend `pytest` Suite (`backend\.venv\Scripts\python.exe -m pytest -q`):**
   - **175 passed**, 1 Starlette `TestClient` deprecation warning, in `41.09s`
2. **Frontend Production Build (`npm run build` in `frontend/`):**
   - **Passed** (`vite v6.4.6`, `2007 modules transformed`, `dist/assets/index-BG5pXn80.js`, built in `4.20s`)
3. **Playwright Browser Tests:**
   - **Not run (environment limitation):** `Test-Path` confirmed `C:\Users\Sai\AppData\Local\ms-playwright\chromium_headless_shell-1260\chrome-headless-shell-win64\chrome-headless-shell.exe` is absent (`False`). `npx playwright install` is required before browser E2E tests can run locally.

---

## 5. Remaining Limitations

1. **Granular Ads Team Filters:** `OverviewPage.jsx` and `CampaignsPage.jsx` filter by City, Objective, and Week rather than individual `restaurant_id` or `campaign_id`.
2. **Local Playwright Chromium Binary:** Browser E2E tests require `npx playwright install` in this environment.
3. **Live Streamlit Cloud Cross-Site Cookies:** Live authentication inside `https://adtruth-ai-8sjsgxfknpbqymwkz5wytk.streamlit.app/` against `https://adtruth-ai.onrender.com/` requires Render `ADTRUTH_CORS_ORIGINS`, `ADTRUTH_SESSION_COOKIE_SAMESITE=none`, and `ADTRUTH_SESSION_COOKIE_SECURE=true`, followed by live browser verification.
