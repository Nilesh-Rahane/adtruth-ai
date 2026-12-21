# AdTruth AI — Playwright End-to-End Test Report

Browser-level end-to-end (E2E) testing suite for the existing AdTruth AI React + Vite frontend and FastAPI + DuckDB backend.

---

## 1. Summary Results

| Suite | Total | Passed | Failed | Skipped | Duration |
|---|---:|---:|---:|---:|---:|
| **Playwright E2E (`chromium`)** | **12** | **12** | **0** | **0** | **1.1m** |
| **Backend Pytest** | **62** | **62** | **0** | **0** | **12.00s** |
| **Frontend Production Build (`npm run build`)** | — | **Pass** | **0** | — | **3.53s** |

- **No production bugs were discovered.** All 3 failures encountered on the initial Playwright run were test-setup/assertion mismatches (detailed in Section 5) and were resolved strictly inside the test files.
- **No live Groq API calls were made.** The Playwright backend `webServer` clears `ADTRUTH_LLM_API_KEY=""`, and [analyst.spec.js](file:///d:/AI_Open/frontend/tests/analyst.spec.js) intercepts `/api/v1/analyst/suggestions` and `/api/v1/analyst/ask` via `page.route`.

---

## 2. Environment & Configuration

| Setting | Value |
|---|---|
| **Node.js / npm** | `v22.17.0` / `10.9.2` |
| **Playwright Runner** | `@playwright/test` `^1.66.1` (`devDependencies` in [package.json](file:///d:/AI_Open/frontend/package.json)) |
| **Browser** | Chromium (Chrome for Testing `161.0.8219.4`, Playwright build `v1260`) |
| **Config File** | [playwright.config.js](file:///d:/AI_Open/frontend/playwright.config.js) (`workers: 1`, `timeout: 45_000`, `expect.timeout: 10_000`, `screenshot: "only-on-failure"`, `trace: "on-first-retry"`) |
| **Base URL** | `http://localhost:5173` (proxying `/api/*` → `http://127.0.0.1:8000`) |
| **TLS Security** | No TLS bypass settings used; installation used `NODE_OPTIONS=--use-system-ca` to trust the OS root CA store |
| **NPM Scripts** | `test:e2e`, `test:e2e:headed`, `test:e2e:ui`, `test:e2e:report` |

### Server Lifecycle
Configured via Playwright `webServer` in [playwright.config.js](file:///d:/AI_Open/frontend/playwright.config.js):
1. **Backend:** `.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000` (with `cwd: ../backend`, `ADTRUTH_LLM_API_KEY: ""`, health-checked against `http://127.0.0.1:8000/api/v1/health`).
2. **Frontend:** `npm run dev -- --port 5173 --strictPort` (health-checked against `http://localhost:5173`).
3. Both entries use `reuseExistingServer: !process.env.CI` to avoid spawning duplicate servers locally. After the run, port `8000` was confirmed stopped and only the pre-existing Vite server (`PID 27496` on `::1:5173`) remained running.

---

## 3. Browser & Viewport Coverage

| Viewport | Dimensions | Drawer Tested | Overflow Check (`scrollWidth - innerWidth <= 1px`) | Status |
|---|---:|---|---|---|
| **Desktop** | `1440 × 900` | Static `<aside>` visible | Overview, Incrementality, AI Analyst | Pass |
| **Tablet** | `768 × 1024` | Open/close mobile drawer | Overview, Incrementality, AI Analyst | Pass |
| **Mobile** | `390 × 844` | Open/close mobile drawer | Overview, Incrementality, AI Analyst | Pass |

The Analyst prompt input was also verified visible with usable width (`> 150px`) on all three viewports.

---

## 4. Test Files & Spec-by-Spec Coverage

All specs live in `frontend/tests/` and attach `attachPageMonitors(page)` ([helpers.js](file:///d:/AI_Open/frontend/tests/helpers.js)) to assert zero uncaught `pageerror` exceptions, zero `console.error` messages, and zero `/api/` HTTP `>= 400` responses.

| Spec File | Tests | What Is Verified | Result |
|---|---:|---|---|
| [navigation.spec.js](file:///d:/AI_Open/frontend/tests/navigation.spec.js) | 2 | `/api/v1/health` HTTP 200 with all 7 DuckDB `raw` tables (`orders`, `ad_clicks`, `campaigns`, `restaurants`, `ad_impressions`, `sessions`, `calendar`) and all raw CSVs present; navigation across all 8 sections (`Overview`, `Incrementality`, `Campaign Analytics`, `City Performance`, `Anomaly Detective`, `AI Analyst`, `Business Questions`, `Reports`); visible `h1` & content marker; zero broken images; accessible names on visible buttons/inputs/selects; keyboard `Tab` + `Enter` navigation between sidebar buttons | 2/2 Pass |
| [overview-filters.spec.js](file:///d:/AI_Open/frontend/tests/overview-filters.spec.js) | 2 | Unfiltered `Full Panel` (`12` badges) vs `Filtered View` (`0`); City (`Kolkata`) filter updates 3 KPIs + 3 charts while keeping 3 causal KPIs + 3 full-panel charts unchanged; `Reset` restores defaults; Week-only (`W19–W23`) filter keeps `Top Campaigns` as `Full Panel` and displays `"ignores week filter"`; Objective (`orders`) filter updates scoped restaurant count against live API; empty campaign filter result renders `"No matching records"` | 2/2 Pass |
| [charts-anomalies.spec.js](file:///d:/AI_Open/frontend/tests/charts-anomalies.spec.js) | 2 | Non-zero Recharts chart wrappers rendered on Overview (`6`), Campaign Analytics (`2`), City Performance (`2`), and Anomaly Detective (`2`); UPI failure rate/counts and Week 21 GMV percentage drop match `/api/v1/analytics/anomalies`; `"Raw Orders · Pre-Deduplication"` badge and `raw.orders` vs `clean.orders` explanatory note visible; dynamic Complete Audit Findings Register titles match API; missing optional audit fields render graceful `"Unavailable"` / clean titles | 2/2 Pass |
| [incrementality.spec.js](file:///d:/AI_Open/frontend/tests/incrementality.spec.js) | 1 | All `4` Incrementality charts render; headline iROAS & 95% CI, pre-trend Wald test badge, PSM matched restaurant count, IPW ESS, IPW pre-trend `p`-value, IPW iROAS, treated/control sample counts match `/api/v1/analytics/incrementality`; Kolkata sensitivity section visible; point-only PSM row does not display fabricated `"CI ["` text | 1/1 Pass |
| [analyst.spec.js](file:///d:/AI_Open/frontend/tests/analyst.spec.js) | 2 | Mocked `POST /api/v1/analyst/ask` & `GET /api/v1/analyst/suggestions` verifying: (A) Live LLM badge, provider/model chip, tool-call chip, `Grounding Verified · 1 CI checked`; (B) `Deterministic Fallback` badge without fabricated model chip; (C) `Grounding Warning · 1 unverified CI` + guardrail message; (D) sanitized `llm_notice` with `mock_token_1234567890` redacted; empty/whitespace input disabled; loading spinner text; legacy/malformed metadata compatibility; unconfigured mode `<code>` env guidance with zero literal backticks | 2/2 Pass |
| [responsive.spec.js](file:///d:/AI_Open/frontend/tests/responsive.spec.js) | 3 | Desktop (`1440×900`), tablet (`768×1024`), and mobile (`390×844`) navigation/drawer usability, zero horizontal overflow across Overview, Incrementality, and AI Analyst, and usable Analyst input sizing | 3/3 Pass |

### Individual Playwright Run Output (`12 passed in 1.1m`)
1. `analyst.spec.js` — Live LLM / Fallback / Grounding Warning / Safe Error Notice / Legacy messages: **Pass** (`7.0s`)
2. `analyst.spec.js` — Unconfigured LLM env guidance without literal backticks: **Pass** (`2.3s`)
3. `charts-anomalies.spec.js` — Overview, Cities, Campaigns, and Anomalies charts & raw-series disclosure: **Pass** (`3.8s`)
4. `charts-anomalies.spec.js` — Anomalies missing optional audit fields graceful fallbacks: **Pass** (`1.2s`)
5. `incrementality.spec.js` — Incrementality diagnostics, PSM/IPW, Kolkata sensitivity & charts: **Pass** (`2.2s`)
6. `navigation.spec.js` — Backend `/api/v1/health` DuckDB tables & raw CSVs: **Pass** (`132ms`)
7. `navigation.spec.js` — All 8 dashboard sections, JS/API errors, basic a11y & keyboard nav: **Pass** (`5.0s`)
8. `overview-filters.spec.js` — `Full Panel` vs `Filtered View` & City/Objective/Week/Reset filters: **Pass** (`9.5s`)
9. `overview-filters.spec.js` — Empty campaign filter results handled gracefully: **Pass** (`4.4s`)
10. `responsive.spec.js` — Desktop (`1440×900`): **Pass** (`4.9s`)
11. `responsive.spec.js` — Tablet (`768×1024`): **Pass** (`4.9s`)
12. `responsive.spec.js` — Mobile (`390×844`): **Pass** (`6.9s`)

---

## 5. Issues Encountered During Setup & Fixes Applied

All issues were in **test configuration or environment**, not in application code:

1. **Uvicorn working directory (`ModuleNotFoundError: No module named 'app'`):** Added `cwd: BACKEND_DIR` to the backend `webServer` entry in [playwright.config.js](file:///d:/AI_Open/frontend/playwright.config.js).
2. **Chart SVG selector matched Recharts legend icons (`14px` wide):** `svg.recharts-surface` matches both main charts and small `14×14` legend swatches. Narrowed the helper selector in [helpers.js](file:///d:/AI_Open/frontend/tests/helpers.js) to `div.recharts-wrapper > svg.recharts-surface` without weakening dimension assertions (`> 40px`).
3. **Health API schema assertion (`body.database.row_counts` vs `body.database.tables`):** Updated [navigation.spec.js](file:///d:/AI_Open/frontend/tests/navigation.spec.js) to match the actual `/api/v1/health` contract (`database.connected`, `database.tables.<name>`, `raw_data.present_count === expected_count`, `raw_data.missing_files === []`).
4. **Windows `C:` drive space (`ENOSPC`):** `C:` reached `0 GB` free after downloading Chromium to `%LOCALAPPDATA%\ms-playwright`. Moved the Playwright browser cache to `D:\.playwright-browsers` (freeing ~`0.97 GB` on `C:`) and executed the suite with `PLAYWRIGHT_BROWSERS_PATH=D:\.playwright-browsers`, `TEMP=D:\.tmp`, and `TMP=D:\.tmp`.

---

## 6. Accessibility Scope Note

Basic automated checks passed across all 8 views (visible `h1` heading presence, zero broken images, accessible names on visible `button`/`input`/`select` controls, and keyboard `Tab`/`Enter` focus navigation on sidebar buttons). **These checks are smoke-level only and do not constitute full WCAG compliance.**

---

## 7. Build & Backend Regression Verification

- **`npm run build` (`d:\AI_Open\frontend`):** Passed (`vite v6.4.6`, `2006 modules transformed`, `dist/index.html` `0.76 kB`, `dist/assets/index-C1eCor9W.css` `21.15 kB`, `dist/assets/index-BB64b7zV.js` `663.64 kB`, built in `3.53s`).
- **`.\.venv\Scripts\pytest.exe -q` (`d:\AI_Open\backend`):** **`62 passed, 1 warning in 12.00s`** (existing Starlette `httpx` deprecation warning).

---

## 8. Scope & Running Instructions

Files added/modified in Phase 5 (zero backend, DuckDB, CSV, causal engine, analytics, or frontend `src/` files were modified):
- [package.json](file:///d:/AI_Open/frontend/package.json) & [package-lock.json](file:///d:/AI_Open/frontend/package-lock.json)
- [playwright.config.js](file:///d:/AI_Open/frontend/playwright.config.js)
- [helpers.js](file:///d:/AI_Open/frontend/tests/helpers.js)
- [navigation.spec.js](file:///d:/AI_Open/frontend/tests/navigation.spec.js)
- [overview-filters.spec.js](file:///d:/AI_Open/frontend/tests/overview-filters.spec.js)
- [charts-anomalies.spec.js](file:///d:/AI_Open/frontend/tests/charts-anomalies.spec.js)
- [incrementality.spec.js](file:///d:/AI_Open/frontend/tests/incrementality.spec.js)
- [analyst.spec.js](file:///d:/AI_Open/frontend/tests/analyst.spec.js)
- [responsive.spec.js](file:///d:/AI_Open/frontend/tests/responsive.spec.js)
- [playwright_test_report.md](file:///d:/AI_Open/docs/playwright_test_report.md)

To re-run locally (pointing to the `D:` browser cache if `C:` remains low on space):

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH='D:\.playwright-browsers'
$env:TEMP='D:\.tmp'
$env:TMP='D:\.tmp'
cd d:\AI_Open\frontend
npm run test:e2e
```
