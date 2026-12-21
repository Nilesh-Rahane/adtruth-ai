# AdTruth AI — Robustness & Kolkata Anomaly Sensitivity Report

> Every robustness check and confounder control converges on the exact same business conclusion: **Boost lifts weekly delivered orders by ~`+2.7` to `+3.2` per restaurant-week and delivers Incremental ROAS near `1.00x` (`0.997x`–`1.03x`), nowhere near Sales' `3.12x` click-attributed figure.**

---

## 1. Estimator & Treatment-Definition Robustness Matrix

| Specification | Outcome | ATT Estimate | 95% CI | Incremental ROAS | Pre-Trend *p* |
|---|---|---:|---:|---:|---:|
| **Primary: CS-DiD within-city (active weeks)** | `delivered_orders` | **+2.95** | `[+2.33, +3.60]` | **1.00x** (`0.9973`) | `0.1916` (PASS) |
| CS-DiD post-start ITT (incl. 516 post-end wks) | `delivered_orders` | +2.72 | `[+2.07, +3.36]` | 1.00x (`1.0018`) | — |
| CS-DiD full 7-day active weeks only | `delivered_orders` | +3.11 | `[+2.48, +3.79]` | 1.01x (`1.0081`) | — |
| CS-DiD unconditional pooled (no city strat.) | `delivered_orders` | +2.94 | `[+2.29, +3.62]` | — | — |
| CS-DiD IPW propensity-weighted | `delivered_orders` | +3.09 | `[+2.36, +3.80]` | 1.03x `[0.75, 1.28]` | **`0.0113` (FAIL*)** |
| CS-DiD 1:1 PSM matched (635 restaurants) | `delivered_orders` | +2.85 | `[+2.13, +3.57]` | 1.01x (`1.0080`) | `0.0759` (PASS) |
| CS-DiD `log(1 + delivered_orders)` | log orders | +0.1088 | `[+0.085, +0.135]` | *(+11.49% lift)* | — |
| CS-DiD `total_order_attempts` | attempts | +3.14 | SE `0.34` | — | — |
| Campaign objective: `orders` (n=317) | `delivered_orders` | — | — | 1.00x (`0.9969`) | — |
| Campaign objective: `visibility` (n=94) | `delivered_orders` | +3.18 | `[+2.28, +4.02]` | 1.00x (`0.9987`) | — |
| TWFE OLS (rest + week FE, CR1 SE) | `delivered_orders` | +2.85 | `[+2.50, +3.20]` | — | — |
| TWFE OLS (+ rain, festival, Kolkata incident) | `delivered_orders` | +2.88 | `[+2.53, +3.23]` | — | — |
| TWFE OLS (rest + city×week FE) | `delivered_orders` | +2.98 | `[+2.62, +3.34]` | *(GMV: +₹1,683)* | — |
| TWFE OLS (rest + city×week FE, ITT) | `delivered_orders` | +3.09 | `[+2.70, +3.47]` | — | — |

*\*Honest diagnostic note on IPW pre-trends:* Weighting controls to match higher-volume Boost adopters reduces effective control sample size from `669 → 240.9` and sharpens sensitivity to mild negative pre-event differences in Wave 2 cohorts at `e = -18..-11` (up to −1.4 orders/week relative to `e = -1`), causing the IPW joint Wald test to reject at `p = 0.0113`. Post-IPW covariate SMDs improved dramatically (rating `1.083 → 0.073`, pre-orders `0.340 → 0.064`, pre-GMV `0.306 → 0.039`), and the resulting point estimate (**1.03x**) matches every other specification within 3%.

Notice also that **TWFE CR1 standard errors (~0.18)** are noticeably narrower than **Callaway & Sant'Anna cluster-bootstrap SEs (~0.33)** — confirming why naive TWFE overstates statistical precision in staggered panels.

---

## 2. Kolkata Android `7.4.0` Incident Sensitivity Suite

> **Incident facts:** In dataset week 21 (**ISO `2026-W35`**, `2026-08-24` to `2026-08-29`), Android `7.4.0` rolled out solely in Kolkata, causing a **64.47% UPI payment failure rate** (606/940 clean attempts) and dropping Kolkata delivered GMV by **−₹396,176.00 (−20.91%)**. Hotfix `7.4.1` resolved it on `2026-08-30`.

| Sensitivity Scenario | ATT Orders/wk [95% CI] | ATT GMV/wk [95% CI] | Incremental ROAS |
|---|---:|---:|---:|
| **Baseline (all cities, all weeks)** | +2.95 `[2.33, 3.60]` | +₹1,695 `[1,285, 2,167]` | **0.9973x** |
| **Exclude Kolkata week 21 (`2026-W35`)** | +2.97 `[2.35, 3.61]` | +₹1,707 `[1,299, 2,180]` | **1.0044x** |
| **Exclude Kolkata entirely** | +3.01 `[2.40, 3.68]` | +₹1,752 `[1,313, 2,187]` | **1.0296x** |
| TWFE *without* incident indicator | +2.88 `[2.53, 3.23]` | — | — |
| TWFE *with* incident indicator | +2.88 `[2.53, 3.23]` | — | — |

### Kolkata-Only Diagnostics
| Kolkata-Only Spec | ATT / week [95% CI] | *p*-value |
|---|---:|---:|
| Delivered orders (all weeks, incl. outage) | +2.31 `[+0.53, +3.89]` | `0.0070` |
| **Total order attempts** (all weeks, bypasses payment failure) | **+2.48 `[+0.80, +4.14]`** | `0.0045` |
| Delivered orders (excl. week 21) | **+2.44 `[+0.67, +4.13]`** | `0.0054` |

### Key Takeaway
Within-city stratification absorbs city-week shocks automatically — **removing Kolkata week 21 shifts Incremental ROAS by only `+0.007x` (`0.997x → 1.004x`)**, and inside Kolkata itself, Boost demand (`total_order_attempts` `+2.48`) matches `delivered_orders` excluding week 21 (`+2.44`). The massive GMV plunge in Kolkata week 21 was **strictly an unrelated Android `7.4.0` UPI regression**, NOT an advertising failure.

---

## 3. Remaining Identification Limitations & Caveats

1. **Unobserved time-varying confounders:** Restaurants self-selected into Boost. If adopters simultaneously ran off-platform promotions, menu refreshes, or photos coinciding exactly with `start_date`, DiD cannot separate those concurrent actions from Boost.
2. **SUTVA / cannibalization:** Treated restaurants may steal orders from nearby never-treated restaurants in the same city — if so, marketplace-level net incremental GMV would be **even lower than `1.00x`**!
3. **Mild early pre-trend negative dip (Wave 2, `e = -18..-11`):** While unweighted orders (*p*=0.19) and GMV (*p*=0.54) pass joint pre-trend tests, IPW fails (*p*=0.011), reinforcing the need for a randomized holdout.
4. **No `web` ad clicks:** Platform-specific causal lift cannot be isolated because `ad_impressions` has no platform column and `ad_clicks` has zero `web` rows.
5. **Short post-period for late cohorts & lack of repeat-customer LTV:** This 6-month panel measures short-run weekly GMV, not 12-month customer retention value.
