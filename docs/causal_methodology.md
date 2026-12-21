# AdTruth AI — Causal Inference Methodology

## 1. Objective & Identification Challenge

Sales reports Boost ROAS at approximately **3x** (verified independently as **3.12x** under 24-hour last-click attribution). However, **observational click attribution cannot identify causal incrementality** because:

1. **Positive self-selection into Boost:** Restaurants chose whether to buy Boost. In pre-launch weeks 1–8 (`2026-04-06` to `2026-05-31`), adopters differed substantially from non-adopters:
   - Rating: **4.197** vs. **3.864** (diff = `+0.333`, **SMD = 1.083**, Welch *t* = `17.269`, *p* < 0.0001)
   - Pre-orders / week: **30.235** vs. **24.379** (diff = `+5.856` / **+24.0%**, **SMD = 0.340**, Welch *t* = `5.263`, *p* < 0.0001)
   - Pre-GMV / week: **₹17,508.10** vs. **₹13,896.73** (diff = `+₹3,611.37` / **+26.0%**, **SMD = 0.306**, Welch *t* = `4.703`, *p* = `0.000003`)
   - `avg_item_price`: ₹327.61 vs. ₹322.31 (SMD = `0.053`, *p* = `0.397`)
   - Pre-AOV: ₹579.60 vs. ₹572.24 (SMD = `0.041`, *p* = `0.510`)
   - Pre-order growth slope (weeks 1–8): `+0.072` vs. `+0.009` orders/week² (SMD = `0.077`, *p* = `0.231`)
   - Logistic propensity model AUC (standardized rating, `avg_item_price`, `pre_orders_per_week`, `pre_aov`, `pre_order_slope`, plus one-hot `city` and `cuisine`, `C=1.0`): **0.7815**.
2. **Staggered rollout across two waves & six adoption cohorts:**
   - **Wave 1 (`2026-06-01`, Bengaluru, Hyderabad, Pune, Chennai — 173 treated):**
     - Cohort `g=9` (`2026-W23`): 54 campaigns (`797` active treated restaurant-weeks)
     - Cohort `g=10` (`2026-W24`): 53 campaigns (`778` active treated restaurant-weeks)
     - Cohort `g=11` (`2026-W25`): 66 campaigns (`936` active treated restaurant-weeks)
   - **Wave 2 (`2026-07-27`, Ahmedabad, Delhi, Jaipur, Kolkata, Mumbai — 238 treated):**
     - Cohort `g=17` (`2026-W31`): 89 campaigns (`837` active treated restaurant-weeks)
     - Cohort `g=18` (`2026-W32`): 78 campaigns (`681` active treated restaurant-weeks)
     - Cohort `g=19` (`2026-W33`): 71 campaigns (`544` active treated restaurant-weeks)
   - **Never-treated control pool (`g=0`):** `669` restaurants (never ran Boost).
3. **Campaign wind-downs:** `77` of `411` campaigns ended prior to `2026-10-04` (durations `21–126` days, mean `74.3` days), creating **516 post-end inactive weeks** alongside **4,573 active campaign weeks** (`5,089` post-start ITT weeks).
4. **Confounding city-day shocks:** Monsoon rain (`rain_mm`), regional festivals (20 city-day rows), app version rollouts (`7.3.2 → 7.3.5`), and the **Kolkata Android `7.4.0` UPI outage** (`2026-08-24..2026-08-29`, Dataset Week 21 / ISO `2026-W35`).

---

## 2. Analytical Panel Design

Table: `analytics.restaurant_week_panel` ([panel_builder.py](file:///d:/AI_Open/backend/app/services/panel_builder.py))

- **Dimensions:** `1,080` restaurants × `26` complete Monday–Sunday weeks (`2026-04-06` to `2026-10-04`) = **`28,080` rows** (100% balanced, `0` missing values in all non-campaign columns).
- **Exact conservation verified:** Panel sums match `clean.orders` delivered counts (`766,975`), delivered GMV (`₹440,228,493.00`), and `clean.ad_clicks` spend (`₹7,774,394.02`).
- **Control group definition:** Restaurants with `ever_treated = FALSE` (`cohort_week = 0`, `n = 669`), verified to have zero active campaign weeks and zero ad spend.
- **Treatment definitions:**
  - **Primary (`is_active_campaign_week`):** week overlaps `[campaign_start_date, campaign_end_date]` (`4,573` active restaurant-weeks).
  - **Sensitivity 1 (`is_post_start_itt`):** all weeks `t >= g` (`5,089` restaurant-weeks, including `516` post-end weeks).
  - **Sensitivity 2 (`is_full_active_week`):** only full 7-day active weeks (excludes partial ramp-up/wind-down weeks).

---

## 3. Primary Estimator: Custom Callaway & Sant'Anna (2021)-Style Group-Time `ATT(g, t)`

Implemented directly in Python/NumPy in [causal_engine.py](file:///d:/AI_Open/backend/app/services/causal_engine.py) (`estimate_cs_did`), rather than calling an external R `did` package.

We avoid relying on conventional two-way fixed effects (TWFE) as our primary estimator because TWFE mixes newly-treated and already-treated units under staggered adoption ("forbidden comparisons"). Instead, `estimate_cs_did` computes **group-time average treatment effects on the treated** `ATT(g, t)` using **never-treated controls (`G_i = 0`) stratified strictly within the exact same city**:

```text
ATT_city(g, t) = sum_c w_{g,c} * ( E[Y_{i,t} - Y_{i,g-1} | G_i = g, city_i = c]
                                 - E[Y_{i,t} - Y_{i,g-1} | G_i = 0, city_i = c] )
```

where `w_{g,c}` weights each city `c` by its count of active treated restaurants in `(g, t)`.

- **Why within-city stratification?** Any city-week shock affecting Boost and non-Boost restaurants equally within the same city — **rain, festivals, Wave 1/Wave 2 timing, app version rollouts, and Kolkata's Android `7.4.0` UPI outage** — cancels out identically inside every `(g, t, city)` 2×2 difference.
- **Universal base period:** `t_base = g - 1` (event time `e = -1` normalized to `0.0`).
- **Cluster Bootstrap Inference:** Restaurant-level Bayesian exponential bootstrap drawing unit weights `w_i ~ Exponential(1)` across `n_boot = 400` draws (`seed = 42`). Exponential weights keep city-cohort strata populated in every draw, and `primary_orders`, `primary_gmv`, and `iroas_stat` share the same random seed so unit weights align across orders, GMV, and Incremental ROAS.
- **Event-Study & Pre-Trend Joint Wald Test:** `ATT(e)` aggregates `(g, t)` cells with `e = t - g` weighted by `n_treated`. For all pre-treatment event times `e <= -2` with `n_treated >= 30` (`e in [-18, -2]`, `df = 17`), the joint Wald chi-square statistic `theta_hat^T * pinv(Cov_boot + 1e-10 * I) * theta_hat` tests `H0: all pre-event ATT(e) = 0`.
  - Delivered Orders pre-trend: `chi2 = 21.8246`, `df = 17`, **`p = 0.1916` (PASS)**
  - Delivered GMV pre-trend: `chi2 = 15.7185`, `df = 17`, **`p = 0.5441` (PASS)**

---

## 4. Incrementality & ROAS Aggregation

```text
Incremental Orders = sum_{(g,t) active} N_{g,t}^{treated} * ATT_orders(g, t)
Incremental GMV    = sum_{(g,t) active} N_{g,t}^{treated} * ATT_gmv(g, t)
Incremental ROAS   = Incremental GMV / Eval Active-Cell Ad Spend
```

- **Evaluated active-cell spend (`eval_spend`):** **₹7,773,625.43** (held fixed as the realized billing denominator across bootstrap numerator draws; total dataset spend is **₹7,774,394.02**, with **₹768.59** occurring in pre-start weeks outside evaluated active cells).
- Kept **strictly separate** from observational 24-hour last-click ROAS (**3.1243x**).

---

## 5. Complementary Sensitivity & Robustness Estimators

All implemented in [causal_engine.py](file:///d:/AI_Open/backend/app/services/causal_engine.py):

1. **Unconditional pooled CS-DiD:** `mode="unconditional"` without city stratification (`+2.9417` orders/wk).
2. **IPW CS-DiD:** Logistic propensity scores clipped to `[0.02, 0.98]`, weighting controls by `p / (1 - p)` within-city (`ipw_control_effective_sample_size = 240.9`; post-IPW SMDs drop from `1.083 → 0.073` on rating, `0.340 → 0.064` on pre-orders, `0.306 → 0.039` on pre-GMV; IPW ATT = `+3.0871`, IPW iROAS = `1.0254x` `[0.7504, 1.2829]`, pre-trend *p* = `0.0113` flagged honestly).
3. **1:1 Within-City Propensity-Score Matched (PSM) CS-DiD:** `NearestNeighbors(n_neighbors=1)` within each city (with replacement, retaining unique matched IDs: **`635` unique restaurants** = `411` treated + `224` matched controls; ATT = `+2.8522`, pre-trend *p* = `0.0759` PASS, iROAS point = `1.0080x`).
4. **TWFE OLS Benchmarks (`_twfe_ols_clustered`):** Exact iterative two-way demeaning with CR1 restaurant-clustered standard errors across basic FE, weather + festival + Kolkata incident controls, and city×week FE (`+2.8531` to `+3.0866` orders/wk). Note that CR1 TWFE SEs (`~0.18`) are narrower than cluster-bootstrap CS-DiD SEs (`~0.33`).
5. **Post-start ITT, Full 7-Day Active Weeks, Log Outcome, & Total Order Attempts:** `itt_iroas = 1.0018x`, `full_active_iroas = 1.0081x`, `log(1 + delivered_orders)` ATT = `+0.1088` (~`+11.49%` lift), `total_order_attempts` ATT = `+3.1375`.
6. **Campaign Objective Stratification:** `orders` (`n = 317`, iROAS point = `0.9969x`) vs. `visibility` (`n = 94`, iROAS point = `0.9987x`).
7. **Kolkata `7.4.0` Sensitivity Suite:** Compares baseline (`0.9973x`), excluding Kolkata Week 21 (`1.0044x`), excluding Kolkata entirely (`1.0296x`), Kolkata-only delivered orders (`+2.3086/wk`), Kolkata-only total attempts (`+2.4807/wk`), Kolkata-only excluding Week 21 (`+2.4383/wk`), and TWFE with/without the incident indicator (`2.8831` vs. `2.8789`).

---

## 6. Key Identifying Assumptions & Limitations

| Assumption / Limitation | Meaning in This Dataset |
|---|---|
| **Within-City Conditional Parallel Trends** | Treated and never-treated restaurants in the same city would have followed parallel outcome paths absent Boost. Supported overall (orders *p* = `0.1916`, GMV *p* = `0.5441`), though early Wave 2 pre-event cells (`e = -18..-11`) show mild negative offsets and IPW rejects at *p* = `0.0113`. |
| **No Unobserved Concurrent Shocks** | DiD cannot separate Boost from unrecorded promotions, menu overhauls, or off-platform marketing launched at the exact same week as `campaign_start_date`. |
| **No Anticipation** | Treated restaurants did not change behavior prior to `g - 1` in anticipation of buying Boost (note `368` pre-start clicks occurred 1–3 days early, `₹768.59` outside active cells). |
| **SUTVA / Cannibalization** | Assumes control restaurants in the same city are unaffected by treated peers; if Boost steals orders from nearby non-Boost restaurants, net marketplace incrementality would be lower than `0.9973x`. |
| **Bootstrap Scope & Point-Only Subsets** | `eval_spend` is fixed in `iroas_draws`, and subgroup/sensitivity ROAS summaries (city, wave, PSM, ITT, Kolkata sensitivity) are reported as point estimates without CIs rather than fabricated intervals. |
