# AdTruth AI — Incrementality Report

> **Executive Verdict:** Tomato Ads (Boost) generates **statistically significant positive incremental orders and GMV**, but **24-hour last-click ROAS (3.12x) overstates true causal return by 3.13×**. Under within-city staggered Difference-in-Differences, causal **Incremental ROAS is `0.9973x` (95% CI: `0.7559x` – `1.2745x`)**. Because the point estimate sits near `1.00x` gross GMV break-even and the **95% confidence interval includes `1.0`**, **advertising profitability above break-even is NOT statistically established**.

Source artifact: `backend/data/profiles/causal_results.json` | API: `GET /api/v1/analytics/incrementality`.

---

## 1. Headline Causal Estimates vs. Observational Reporting

| Metric | Estimate | 95% CI | *z* / *p*-value |
|---|---:|---:|---:|
| **ATT: Delivered Orders / restaurant-week** | **+2.9522 orders** | `[+2.3325, +3.6043]` | *z* = `8.938`, *p* < `0.0001` |
| **ATT: Delivered GMV / restaurant-week** | **+₹1,695.26** | `[+₹1,284.91, +₹2,166.60]` | *z* = `7.375`, *p* < `0.0001` |
| **Incremental Orders (4,573 active rest-weeks)** | **+13,501** (`13,500.54`) | `[+10,667, +16,482]` | *p* < `0.0001` |
| **Incremental GMV (delivered `items_value_inr`)** | **+₹77.52 lakh** (`₹7,752,443.79`) | `[+₹58.76 lakh, +₹99.08 lakh]` | *p* < `0.0001` |
| **Evaluated Active-Cell Ad Spend** | **₹77.74 lakh** (`₹7,773,625.43`) | — | *(total dataset spend: ₹7,774,394.02)* |
| **Causal Incremental ROAS** | **0.9973x** (~`1.00x`) | **`[0.7559x, 1.2745x]`** | *z* = `7.375`, *p* < `0.0001` |
| **Cost per Incremental Order (CPO)** | **₹575.80** | — | *(compare to dataset AOV: ₹573.98)* |
| *Observational Click-Attributed ROAS (24h)* | **3.12x** (`3.1243x`) | *(non-causal; no CI)* | *Overstates causal iROAS by **3.13×** (+2.127x gap)* |

### Approximate % Order Lift
Using `log(1 + delivered_orders)` as outcome yields ATT = **`+0.1088`** (SE `0.0129`, 95% CI `[+0.0850, +0.1345]`), corresponding to an approximate **+11.49% lift** in weekly delivered orders during active Boost weeks.

### Why Gross Break-Even Does Not Establish Profitability
1. **Positive Demand Lift, Near-Unity Revenue Return:** Boost adds roughly **+13,501** delivered orders and **+₹77.52 lakh** in gross food GMV against **₹77.74 lakh** in evaluated ad spend, yielding **`0.9973x`** Incremental ROAS.
2. **Confidence Interval Spans `1.0x`:** The 95% cluster-bootstrap interval (`0.7559x` to `1.2745x`) includes values well below and modestly above `1.0x`. We therefore **cannot** conclude statistically that Boost returns more than ₹1 of gross GMV per ₹1 spent.
3. **Gross GMV vs. Restaurant Net Margin:** At **₹575.80** ad cost per incremental order vs. **₹573.98** AOV, a restaurant recovers ~100% of ad spend in *gross food revenue* only. Once food COGS, packaging, and platform commissions are deducted, net contribution margin on Boost orders is likely negative at current CPC rates unless offset by unmeasured repeat-buyer LTV.

---

## 2. Attribution vs. Causal Measurement

Why does 24-hour last-click ROAS (**3.12x**) exceed causal Incremental ROAS (**0.9973x**) by **3.13×**?
- **Organic Repeat Capture:** Roughly **68%** of click-attributed orders (`3.1243x` vs. `0.9973x`) represent customers who would have ordered from those restaurants without an ad impression or click.
- **Self-Selection Bias:** Boost adopters (`n = 411`) were already **+0.333 stars higher rated** (`4.197` vs. `3.864`, SMD = `1.083`) and **+24.0% larger** (`30.24` vs. `24.38` pre-orders/week, SMD = `0.340`) before Wave 1 launched.
- **Controlled Comparison:** Within-city staggered DiD compares each adopter's change relative to `t = g - 1` against never-treated restaurants (`n = 669`) in the exact same city and week, stripping out baseline size/rating differences and city-week shocks.

---

## 3. Parallel Trends Diagnostics

Joint Wald chi-square test across all pre-treatment event times `e in [-18, -2]` (universal base `e = -1`):
- **Delivered Orders:** `chi2 = 21.8246` (`df = 17`), **`p = 0.1916` (PASS)**
- **Delivered GMV:** `chi2 = 15.7185` (`df = 17`), **`p = 0.5441` (PASS)**

### Key Dynamic Event-Study Findings (Delivered Orders)
- **Weeks `e = -8` to `-2` (all 411 treated restaurants):** flat around zero (`-0.03`, `-0.22`, `+0.13`, `-0.48`, `+0.18`, `-0.10`, `+0.34`; every *p* > `0.21`).
- **Early pre-period `e = -18` to `-11` (Wave 2 cities only):** slightly negative (`-0.65` to `-1.46`, with `e = -15` at *p* = `0.015` and `e = -11` at *p* = `0.037`). Reported transparently alongside the IPW pre-trend flag in `robustness_report.md`.
- **Launch week `e = 0` (partial week):** **`+1.42` orders** `[+0.58, +2.24]`, *p* = `0.0009`.
- **Sustained active weeks `e = +1` to `+16`:** ramps up and stabilizes around **`+2.32` to `+4.62` orders/week** (all *p* < `0.001`).
- **Week `e = +17` (small tail, n=37):** `+2.51` `[-0.80, +5.66]`, *p* = `0.132` (wide CI due to small sample).

---

## 4. Rollout Wave & City Heterogeneity

### By Rollout Wave
| Wave | Launch Date | Cities | ATT Orders/wk | ATT GMV/wk (INR) | Incremental ROAS (point only) |
|---|---|---|---:|---:|---:|
| **Wave 1** | `2026-06-01` | Bengaluru, Hyderabad, Pune, Chennai | +2.93 `[2.09, 3.79]` | +₹1,481 `[870, 2,064]` | **0.8692x** |
| **Wave 2** | `2026-07-27` | Ahmedabad, Delhi, Jaipur, Kolkata, Mumbai | +2.97 `[2.22, 3.88]` | +₹1,956 `[1,400, 2,579]` | **1.1541x** |

### By City (Within-City CS-DiD)
| City | Wave | Treated Rest-Weeks | Spend (INR) | ATT Orders/wk [95% CI] | *p*-value | Incremental ROAS (point only) |
|---|---|---:|---:|---:|---:|---:|
| **Ahmedabad** | W2 | 420 | ₹710,518 | +3.75 `[1.77, 5.49]` | <0.0001 | **1.5608x** |
| **Delhi** | W2 | 378 | ₹665,631 | +3.13 `[0.69, 5.68]` | 0.0098 | **1.4387x** |
| **Pune** | W1 | 585 | ₹973,893 | +3.54 `[1.77, 5.19]` | <0.0001 | **1.2046x** |
| **Mumbai** | W2 | 432 | ₹732,815 | +3.34 `[1.71, 4.87]` | <0.0001 | **1.0892x** |
| **Bengaluru** | W1 | 634 | ₹1,099,239 | +3.25 `[1.87, 4.61]` | <0.0001 | **1.0864x** |
| **Jaipur** | W2 | 466 | ₹771,364 | +2.33 `[0.08, 4.26]` | 0.0209 | **1.0207x** |
| **Hyderabad** | W1 | 623 | ₹1,038,109 | +3.14 `[1.02, 4.84]` | 0.0014 | **0.6271x** |
| **Kolkata** | W2 | 366 | ₹614,950 | +2.31 `[0.68, 3.79]` | 0.0046 | **0.6206x** |
| **Chennai** | W1 | 669 | ₹1,167,107 | +1.91 `[0.11, 3.84]` | 0.0620 | **0.6001x** |

> **Uncertainty Note:** Wave-level and city-level Incremental ROAS values are **point estimates without confidence intervals** (`Confidence interval not available in the returned analysis`). Each city contains only ~41–53 treated restaurants, creating wide city-level sampling variance; avoid over-interpreting single-city rank differences without randomized holdouts.

---

## 5. Self-Selection, Robustness & Recommendations

1. **Robustness Convergence (But With Selection Caveats):** Post-start ITT (`1.0018x`), full active weeks (`1.0081x`), 1:1 PSM (`1.0080x`, pre-trend *p* = `0.0759`), IPW (`1.0254x`, 95% CI `[0.7504x, 1.2829x]`), `orders` objective (`0.9969x`), `visibility` objective (`0.9987x`), and Kolkata Week-21-excluded (`1.0044x`) all cluster tightly around **`1.00x`**. However, IPW reweighting (`ESS = 240.9`) flags a pre-trend lag (`p = 0.0113`), and DiD remains vulnerable to any unobserved restaurant-level actions timed concurrently with `start_date` or local cannibalization.
2. **Do Not Price or Guarantee on `3.12x` Attribution:** Click attribution rewards existing demand rather than incremental sales.
3. **Validate With a Randomized Holdout Before Renewing or Raising CPCs:** Test true net margin and multi-month repeat LTV via geo- or restaurant-level holdouts (especially in Wave 1 underperformers such as Chennai and Hyderabad), and target bids toward new-to-restaurant customers.
