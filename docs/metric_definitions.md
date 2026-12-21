# AdTruth AI — Semantic Metric Definitions

Single source of truth: [metrics.yaml](file:///d:/AI_Open/backend/app/semantic/metrics.yaml) (version `1.0.0`), evaluated directly against DuckDB `clean.*` tables via [loader.py](file:///d:/AI_Open/backend/app/semantic/loader.py).

> **Note:** All computed values below come directly from `backend/data/profiles/metric_snapshot.json`. Causal metrics (`incremental_orders`, `incremental_roas`) are intentionally **not populated** until the Difference-in-Differences modeling phase.

---

## 1. Decisions Resolving Ambiguities in `metric_spec.md`

| Open Question | Chosen Standard | Why | Alternative Retained |
|---|---|---|---|
| **Which revenue?** | `items_value_inr` (pre-discount food value) | Excludes logistics pass-through (`delivery_fee_inr`) and aligns with standard food-marketplace GMV reporting. | `gross_order_value_inr` (incl. delivery fee), `net_items_value_inr` (after discount) |
| **Which attribution window?** | **24-hour last-click**, same `customer_id` and same `restaurant_id`, delivered orders only | Balances same-day dining intent against spurious multi-day matches; last-click prevents double-counting one order across multiple clicks. | Sensitivity windows (1h, 7d) to be compared in causal phase |
| **Which impressions?** | `viewable_impressions` | Measures ads actually visible to users rather than unviewed/off-screen served slots. | Served `impressions` CTR reported below for reconciliation |
| **Which orders count?** | Deduplicated `clean.orders`: `is_delivered = TRUE` for GMV/AOV/ROAS; all attempts for cancellation & payment failure rates | Cancelled and failed attempts generate zero realized revenue but are required in attempt-rate denominators. | `is_kolkata_v740_incident = FALSE` sensitivity for payment failure rate |
| **Which week?** | ISO-8601 Monday–Sunday (`iso_week`, e.g., `2026-W35`) | Unambiguous calendar standard. Also provide `dataset_week` (`1..27`, starting `2026-04-06` = week 1) so references to "week 21" (`2026-08-24..2026-08-30`) never collide with ISO `W21` (`2026-05-18..2026-05-24`). | Both columns stored in `clean.orders`, `clean.ad_clicks`, `clean.ad_impressions`, `clean.sessions`, `clean.calendar` |
| **Active campaign?** | `date BETWEEN start_date AND end_date AND is_valid_date_range = TRUE` | Headline spend/clicks include all billed events (including 368 pre-start clicks totaling ₹3,560.54); `is_in_campaign_window = TRUE` enables strict active-window filtering. | Both headline and in-window sensitivities reported below |

---

## 2. Canonical Metric Catalog & Actual Baseline Values

| Metric Key | Display Name | Unit | Actual Clean Value | Cancelled / Failed Treatment | Attribution Window |
|---|---|---|---:|---|---|
| `gmv` | Gross Merchandise Value (GMV) | INR | **₹440,228,493.00** | Excluded | N/A |
| `ad_spend` | Boost Ad Spend | INR | **₹7,774,394.02** | N/A (CPC billed) | N/A |
| `ctr` | Click-Through Rate (viewable) | ratio | **3.5242%** (`0.035242`) | N/A | Same-period aggregate |
| `click_conversion_rate` | Click-to-Order Conversion Rate | ratio | **5.2368%** (`0.052368`) | Excluded from numerator | 24h last-click |
| `attributed_orders` | Attributed Orders | orders | **42,176** | Excluded | 24h last-click |
| `click_attributed_roas` | Click-Attributed ROAS | x | **3.12x** (`3.1243`) | Excluded from numerator; spend stays in denominator | 24h last-click |
| `average_order_value` | Average Order Value (AOV) | INR | **₹573.98** | Excluded from both | N/A |
| `cancellation_rate` | Order Cancellation Rate | ratio | **3.9486%** (`0.039486`) | Cancelled = num; both in denom | N/A |
| `payment_failure_rate` | Payment Failure Rate | ratio | **1.5888%** (`0.015888`) | Failed = num; both in denom | N/A |
| `incremental_orders` | Incremental Orders (DiD) | orders | *Deferred (causal step)* | Excluded from delivered outcome | Campaign post vs pre |
| `incremental_roas` | Incremental ROAS (DiD) | x | *Deferred (causal step)* | Excluded from numerator; spend in denom | Campaign post vs pre |

> **Sanity check against `metric_spec.md`:** Sales reported Boost ROAS at **~3x** — our deterministic 24h last-click attribution produces **3.12x**. This confirms our attribution model reproduces sales reporting *while exposing why observational attribution overstates causal incrementality* (organic/repeat buyers clicking ads).

---

## 3. Sensitivity Checks (Real Clean Values)

| Alternative Definition | Value | Comparison Note |
|---|---:|---|
| GMV (gross, incl. delivery fee) | ₹452,819,303.00 | +₹12,590,810.00 (+2.86%) vs `items_value_inr` |
| GMV (net, after discount) | ₹425,555,587.00 | −₹14,672,906.00 (−3.33%) vs `items_value_inr` |
| Ad spend (strictly inside campaign window) | ₹7,770,833.48 | Excludes ₹3,560.54 (0.046%) from 368 pre-start clicks |
| CTR (against raw served `impressions`) | 2.2937% (`0.022937`) | ~35% lower than viewable CTR (3.5242%) |
| CTR (in-window only, viewable) | 3.5241% (`0.035241`) | Virtually identical to headline (0.0001 pp diff) |
| CTR (in-window only, served) | 2.2937% (`0.022937`) | Virtually identical to headline |
| Payment failure rate (excl. Kolkata `7.4.0`) | 1.5152% (`0.015152`) | −0.074 pp vs 1.5888% overall |

Note on `attributed_orders` vs `click_conversion_rate`:
- **42,176** delivered orders matched a prior click within 24 hours (`last-click`).
- **42,150** distinct winning `click_id`s generated those 42,176 orders (26 clicks preceded 2 delivered orders within 24h). `click_conversion_rate = 42,150 / 804,876 = 5.2368%`.

---

## 4. Known Limitations & Warnings
1. **Observational vs Causal:** `click_attributed_roas` (3.12x) and `click_conversion_rate` (5.24%) reflect *correlation*, not causation. They include organic/repeat customers who clicked an ad when already intending to buy.
2. **Missing customer IDs:** 397 unique orders with `customer_id IS NULL` cannot participate in click-to-order attribution.
3. **Platform gap:** `ad_impressions` has no platform column; `ad_clicks` has zero `web` clicks.
4. **Confounders for upcoming DiD:** Kolkata Android `7.4.0` UPI outage (`2026-08-24..2026-08-29`), monsoon rain (`rain_mm`), regional festivals (20 city-day rows), and staggered Wave 1 / Wave 2 self-selected adoption must all be handled in the causal inference stage.
