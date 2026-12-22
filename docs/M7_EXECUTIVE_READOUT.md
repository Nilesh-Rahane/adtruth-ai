# AdTruth AI — M7 Executive Readout & CFO Memo

**Project:** Tomato Ads — *Is Restaurant Advertising Actually Incremental?*  
**Prepared:** 2026-12-22 | **Scope:** 1,080 Restaurants · 26 Weeks (2026-04-06 to 2026-10-04) · 411 Boost Campaigns

---

## Page 1 — Executive Summary & CFO Memo

**TO:** Chief Financial Officer & Executive Leadership  
**FROM:** AdTruth AI Analytics & Causal Measurement Team  
**SUBJECT:** Incrementality Assessment of Tomato Boost Advertising & Capital Allocation Recommendation  

### 1. Business Problem
Tomato's last-click attribution dashboard reports that restaurant Boost advertising generates **3.1243x ROAS** — appearing highly profitable. However, observational click attribution credits ads for organic orders that would have occurred anyway and suffers from strong positive self-selection (higher-rated, higher-volume restaurants disproportionately adopt Boost: rating SMD = `1.083`, pre-launch orders SMD = `0.340`). Management requires causal evidence to answer: **Are restaurant advertisements actually incremental, and is Boost spend profitable above break-even?**

### 2. Executive Conclusion
**No — incremental profitability above 1.0x break-even is not statistically established.**  
While Boost advertising generates a statistically significant positive lift in orders (~`13,501` incremental orders) and GMV (~`₹77,52,444`), the causal incremental ROAS is **`0.9973x` (95% CI: `0.7559x–1.2745x`)**. Because the 95% confidence interval spans `1.0x` break-even, last-click attribution overstates causal return by **`3.13x`** (`2.127x` gap).

### 3. Headline Financial & Causal Comparison

| Metric | Value | 95% Confidence Interval / Context |
|---|---|---|
| **Total Ad Spend (All Dataset / Eval Cells)** | **₹77,74,394.02** | `₹77,73,625.43` in primary DiD evaluation cells |
| **Observational Click-Attributed ROAS (24h)** | **3.1243x** | Non-causal; overstates causal iROAS by **3.13x** |
| **Causal Incremental ROAS (DiD)** | **0.9973x** | **95% CI: `0.7559x–1.2745x`** (includes `1.0x` break-even) |
| **Incremental Delivered Orders** | **~13,501** (`13,500.54`) | **95% CI: `10,667–16,482`** (`+2.95` orders/restaurant-wk) |
| **Incremental Delivered GMV** | **~₹77,52,444** (`₹77,52,443.79`) | **95% CI: `₹58,75,883–₹99,07,853`** (`+₹1,695.26`/wk) |
| **Cost per Incremental Order** | **₹575.80** | Exceeds platform **AOV of ₹573.98** |

### 4. Ad Spend & Profitability Interpretation
At **₹575.80 per incremental order** versus an average order value (**AOV**) of **₹573.98**, Boost campaigns are operating at approximately **1:1 GMV break-even (`0.9973x`)** — before accounting for restaurant food/packaging costs or platform take-rate. On a unit-economics basis, incremental GMV does not statistically exceed ad spend.

### 5. CFO Recommendation
1. **Pause broad budget scaling or Boost price increases** until positive net incrementality is verified via randomized holdouts.
2. **Shift reporting from last-click ROAS (`3.1243x`) to causal iROAS (`0.9973x`)** in executive and partner communications.
3. **Prioritize payment reliability and conversion fixes** (e.g., Kolkata Android 7.4.0 UPI outage) over incremental ad spend where conversion bottlenecks destroy GMV.

### 6. Key Risks & Limitations
- **Non-random adoption:** Boost restaurants self-selected (`411` treated vs `669` never-treated); unobserved time-varying shocks (e.g., restaurant promotions) could still bias observational DiD.
- **Wide confidence interval:** `[0.7559x, 1.2745x]` admits both ~24% value destruction and ~27% gross GMV surplus.
- **Early campaign termination:** `77` of `411` campaigns ended early; primary ATT isolates active campaign weeks rather than post-end weeks.

---

## Page 2 — Analytical Evidence & Business Actions

### 1. Causal Methodology
- **Estimator:** Callaway & Sant'Anna (2021) staggered Difference-in-Differences (`ATT(g,t)`) across **1,080 restaurants** and **26 weeks** (`28,080` restaurant-weeks), comparing **6 staggered treatment cohorts** against within-city stratified never-treated controls (`n = 669`).
- **Inference:** **400 restaurant-cluster bootstrap draws (seed 42)**, accounting for within-restaurant serial correlation.
- **Pre-trend & Robustness Diagnostics:** Primary CS-DiD passes parallel trends on both orders and GMV (`parallel_trends_pass_orders = True`, `parallel_trends_pass_gmv = True`). PSM-matched DiD passes pre-trends (`p = 0.0759`, `iROAS = 1.0080x`). However, **IPW fails the pre-trend test (`p = 0.0113`, `iROAS = 1.0254x`)**; this IPW result is a robustness limitation and is not presented as confirming causal robustness. Results remain around `~1.00x` across Orders-only (`0.9969x`), Visibility-only (`0.9987x`), and TWFE specifications, subject to selection caveats.

### 2. Week-21 LMDI GMV Decomposition (Week 20 vs Week 21)
Logarithmic Mean Divisia Index (LMDI) decomposes `GMV = Sessions × Conversion × AOV` with **zero residual** (`₹0.00`):

| Scope | GMV Change | Traffic Contribution | Conversion Contribution | AOV Contribution | Residual |
|---|---|---|---|---|---|
| **All-India** | **+₹1,14,736** (`+0.67%`) | **+₹4,57,749.94** | **−₹3,71,483.73** | **+₹28,469.79** | **₹0.00** |
| **Kolkata (Largest Drop)** | **−₹3,96,176** (`−20.91%`) | `−₹24,400.02` | `−₹3,34,445.24` | `−₹37,330.74` | `₹0.00` |

### 3. Kolkata Root Cause (Correlation vs Proven Causation)
- Kolkata suffered a **`-20.91%` GMV decline** (`−₹3,96,176` clean; `−₹3,95,857` raw, `₹319` deduplication difference) and a **`-3.05 percentage point` conversion drop** (`17.01% → 13.95%`).
- **Telemetry Evidence:** Android `7.4.0` + `UPI` experienced a **`64.47%` payment failure rate** (`606 / 940` attempts), driving Android failure rates from `1.49%` (W20) to `28.36%` (W21), while Android sessions did not fall (`11,994 → 12,216`). Recovery occurred on hotfix `7.4.1` (`1.92%` UPI failure).
- **Distinction:** Observed checkout telemetry strongly links conversion loss to the Android 7.4.0 UPI regression (an operational outage), which is **distinct from ad-spend causal effects** (`iROAS` excluding Kolkata W21 remains `~1.00x`).

### 4. Automated Anomaly Alert Summary
Trailing 4-week median monitoring across all 9 cities and platforms detected **49 total alerts**:
- **9 Critical** (e.g., Kolkata Android W21 payment failure `28.36%` vs `1.47%` baseline, Kolkata GMV `−20.91%`)
- **24 Warning** (material conversion, GMV, or payment-failure deviations)
- **16 Informational** (positive GMV/conversion surges `>= +15%` / `+2.0 pp`)

### 5. Prioritized Business Action Plan
1. **Validate incremental returns before scaling:** Run randomized geo/restaurant holdout experiments before increasing Boost budgets or pricing.
2. **Audit & prevent release regressions like Kolkata Android 7.4.0 + UPI:** Gate app rollouts on real-time payment-method failure alerts (`>= 3%` Warning, `>= 5%` Critical).
3. **Improve conversion & checkout reliability:** Recovering payment-induced conversion loss yields immediate GMV without incremental ad spend.
4. **Institutionalize causal iROAS + CI monitoring:** Replace last-click ROAS KPIs with staggered DiD `iROAS` and 95% confidence intervals.
5. **Run controlled experiments by city & objective:** Test creative, bidding (`CPC`), and audience targeting on randomized holdouts to identify segments where `iROAS > 1.0x` net of margin.

---
*Source: AdTruth AI DuckDB Analytics (`clean.orders`, `clean.sessions`, `raw.orders`), Callaway & Sant'Anna DiD Engine, Week-21 LMDI Decomposition, and Automated Anomaly Alerts.*
