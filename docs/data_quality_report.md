# AdTruth AI — Data Quality Audit Report

> Generated from actual DuckDB audit queries against immutable `raw.*` tables and verified `clean.*` outputs (`pipeline_version = 1.0.0`). Source CSV files in `backend/data/raw/` and `1797832535136-tomato_ads_v1/` were never modified.

Machine-readable audit artifacts:
- `backend/data/profiles/data_audit.json`
- `backend/data/profiles/cleaning_summary.json`
- `backend/data/profiles/validation_report.json`
- `backend/data/profiles/metric_snapshot.json`

---

## 1. Raw vs Clean Row Counts

| Table | `raw` Rows | `clean` Rows | Delta | Disposition |
|---|---:|---:|---:|---|
| `orders` | 813,135 | 811,935 | −1,200 | 1,200 reconciled duplicates preserved in `clean.orders_rejected_duplicates` |
| `orders_rejected_duplicates` | — | 1,200 | +1,200 | Audit table (`811,935 + 1,200 = 813,135` exact conservation) |
| `ad_clicks` | 804,876 | 804,876 | 0 | All rows retained; anomalies explicitly flagged |
| `ad_impressions` | 30,821 | 30,821 | 0 | All rows retained; pre-start rows explicitly flagged |
| `campaigns` | 411 | 411 | 0 | All rows retained & enriched with city/wave metadata |
| `restaurants` | 1,080 | 1,080 | 0 | All rows retained; canonical city verified |
| `sessions` | 4,920 | 4,920 | 0 | All rows retained; Kolkata v7.4.0 rows flagged |
| `calendar` | 1,638 | 1,638 | 0 | All rows retained; week keys added |

### Validation Gate Summary
- **30 PASS**, **3 WARN**, **0 FAIL** (`all_passed = true`).
- All 3 `WARN` outcomes are expected, preserved-and-flagged upstream anomalies:
  1. `clicks_pre_campaign_start_flagged` (368 clicks)
  2. `clicks_potential_duplicate_burst_flagged` (2 click rows forming 1 pair)
  3. `impressions_pre_campaign_start_flagged` (271 rows)

---

## 2. Detailed Findings Across All 8 Audit Areas

### 2.1 Duplicate `order_id` Groups (1,200 Groups)
- **Raw scope:** 1,200 duplicate `order_id` groups containing 2,400 rows (1,200 extra rows).
- **Status breakdown across the 2,400 rows:** `delivered`: 2,280 | `cancelled`: 76 | `payment_failed`: 44.
- **Exact identical groups:** **1,195** groups had byte-for-byte identical payloads across every column.
- **Reconciled `clean.orders` status breakdown (811,935 rows):**
  - `delivered`: **766,975** (vs 768,115 raw, −1,140)
  - `cancelled`: **32,060** (vs 32,098 raw, −38)
  - `payment_failed`: **12,900** (vs 12,922 raw, −22)

### 2.2 The 5 Non-Identical Duplicate `order_id` Groups
None of the 5 pairs contain conflicting timestamps, restaurants, payment methods, statuses, or monetary values:

| `order_id` | Differing Column | Pair Values | Kept Row | Superseded Row (Audit Table) |
|---|---|---|---|---|
| `O0008197` | `city` | `Bengaluru` vs `Bangalore` | `Bengaluru` | `Bangalore` (`duplicate_order_id_legacy_city_alias_superseded`) |
| `O0088332` | `city` | `Bengaluru` vs `Bangalore` | `Bengaluru` | `Bangalore` (`duplicate_order_id_legacy_city_alias_superseded`) |
| `O0258968` | `customer_id` | `U216713` vs `NULL` | `U216713` (`recovered_from_duplicate`) | `NULL` (`duplicate_order_id_null_customer_superseded`) |
| `O0657796` | `customer_id` | `U713862` vs `NULL` | `U713862` (`recovered_from_duplicate`) | `NULL` (`duplicate_order_id_null_customer_superseded`) |
| `O0727467` | `customer_id` | `U805924` vs `NULL` | `U805924` (`recovered_from_duplicate`) | `NULL` (`duplicate_order_id_null_customer_superseded`) |

### 2.3 Missing `customer_id` Values (400 Raw Rows)
- **Raw scope:** 400 rows (0.0492% of raw orders), spanning 304 restaurants and all 9 cities (Mumbai: 53, Bengaluru: 51, Pune: 48, Delhi: 46, Chennai: 44, Ahmedabad: 43, Hyderabad: 41, Jaipur: 39, Kolkata: 35).
- **Status breakdown (raw):** `delivered`: 385 | `cancelled`: 12 | `payment_failed`: 3; total raw `items_value_inr`: ₹228,825.00 (avg ₹572.06 — consistent with overall AOV ₹573.98).
- **Resolution:** **3 recovered** via deterministic duplicate reconciliation (`O0258968`, `O0657796`, `O0727467`). **397** unique orders remain `customer_id = NULL` with `is_missing_customer_id = TRUE`. Zero synthetic IDs invented.

### 2.4 Legacy City Aliases (369 Raw Rows → 367 Standardized in `clean.orders`)
All city inconsistencies occurred exclusively in `orders.csv`; `restaurants`, `sessions`, and `calendar` already used the 9 canonical names. Zero casing/whitespace issues were found.

| Raw City Alias | Canonical City | Raw Orders | Date Range |
|---|---|---:|---|
| `New Delhi` | `Delhi` | 102 | `2026-04-06` – `2026-10-04` |
| `Calcutta` | `Kolkata` | 100 | `2026-04-10` – `2026-10-04` |
| `Bangalore` | `Bengaluru` | 86 | `2026-04-08` – `2026-10-03` |
| `Bombay` | `Mumbai` | 81 | `2026-04-07` – `2026-10-04` |

Two `Bangalore` rows belonged to duplicate pairs (`O0008197`, `O0088332`) whose canonical `Bengaluru` counterpart was retained, leaving **367** rows flagged `city_was_standardized = TRUE` in `clean.orders` and **0** `city != restaurant_city` mismatches.

### 2.5 Pre-Campaign-Start Clicks (368 Clicks Across 229 Campaigns)
- **Lead-time distribution before `campaigns.start_date`:**
  - 1 day before start: **277** clicks (193 campaigns, ₹2,685.44)
  - 2 days before start: **75** clicks (62 campaigns, ₹715.21)
  - 3 days before start: **16** clicks (16 campaigns, ₹159.89)
- **Total:** **368 clicks**, **₹3,560.54** (0.046% of total ₹7,774,394.02 spend).
- **Evidence they are genuine ad events, not corrupt keys:**
  - **100% (368/368)** have a matching `(campaign_id, date)` row in `ad_impressions`.
  - **168/368** are followed by an order from the same `(customer_id, restaurant_id)` within 24 hours.
  - Timestamps spread naturally across peak meal hours (peaking 19:00–23:00 IST), ruling out a simple 5.5-hour IST-vs-UTC offset.
- **Invalid campaign IDs / restaurant mismatches / post-end clicks:** **0** each.

### 2.6 Pre-Campaign-Start Impressions (271 Rows Across 229 Campaigns)
- **Lead-time distribution before `campaigns.start_date`:**
  - 1 day before start: **193** rows (11,538 served / 7,544 viewable)
  - 2 days before start: **62** rows (3,203 served / 2,050 viewable)
  - 3 days before start: **16** rows (659 served / 416 viewable)
- **Total:** **271 rows** (15,400 served impressions, 10,010 viewable impressions).
- **Data bounds:** 0 negative impressions, 0 `viewable_impressions > impressions`, 0 invalid `campaign_id`, 0 post-`end_date` rows.

### 2.7 Campaign & City Rollout Timing
- **Wave 1 (launched `2026-06-01`):** Bengaluru (42 campaigns), Chennai (46), Hyderabad (44), Pune (41) — 173 total.
- **Wave 2 (launched `2026-07-27`):** Ahmedabad (49), Delhi (44), Jaipur (53), Kolkata (43), Mumbai (49, earliest start `2026-07-28`) — 238 total.
- **All 411 campaigns** have `start_date >= wave_launch_date` and `end_date >= start_date`.
- **Pre-wave clicks:** **36** total (subset of the 368 pre-start clicks): Chennai (1), Pune (5), Ahmedabad (8), Delhi (7), Jaipur (7), Kolkata (8).

### 2.8 Kolkata Week 21 Android `7.4.0` Payment Failure Outage
> **Week numbering note:** Dataset Week 21 (`dataset_week = 21`) runs **2026-08-24 to 2026-08-30** (ISO week **`2026-W35`**). Always state week numbering explicitly.

- **Root cause:** On `2026-08-24..2026-08-29`, Android app version **`7.4.0`** rolled out **exclusively in Kolkata** (6 session rows, 7,606 sessions, **1,374** deduplicated orders).
- **Payment failure spike on `7.4.0` (clean deduplicated orders):**
  - Overall `7.4.0`: **618 / 1,374** orders failed (**44.98%** vs ~1.5% baseline).
  - By payment method (raw `7.4.0`, 1,376 rows): **UPI: 607 / 942 failed (64.44%)**, COD: 7 / 167 (4.19%), card: 4 / 162 (2.47%), wallet: 1 / 105 (0.95%).
  - Clean `7.4.0` UPI: **606 / 940** failed (**64.47%**).
- **Hotfix:** On `2026-08-30`, Android **`7.4.1`** deployed **exclusively in Kolkata** (1 session row, 2,032 sessions, 375 raw orders, 6 failed = **1.60%**). Traffic returned to `7.3.5` on `2026-08-31`.
- **Explains `sessions.csv` asymmetry:** All other 8 cities have 546 rows (`120` days of `7.3.2` + `62` days of `7.3.5` = `182` Android + `182` iOS + `182` web). Kolkata has **552 rows (+6)** due to 6 days of `7.4.0` alongside `7.3.5` (`7.4.1` replaced `7.3.5` on `2026-08-30`).
- **Impact on Kolkata weekly KPIs (clean deduplicated `orders`):**

| Dataset Week | ISO Week | Dates | Orders | Delivered | Payment Failed | Fail % | Delivered GMV (INR) |
|---:|---|---|---:|---:|---:|---:|---:|
| 19 | `2026-W33` | `2026-08-10`–`08-16` | 3,563 | 3,361 | 49 | 1.38% | 1,872,502.00 |
| 20 | `2026-W34` | `2026-08-17`–`08-23` | 3,523 | 3,344 | 53 | 1.50% | 1,895,020.00 |
| **21** | **`2026-W35`** | **`2026-08-24`–`08-30`** | **3,485** | **2,704** | **648** | **18.59%** | **1,498,844.00** |
| 22 | `2026-W36` | `2026-08-31`–`09-06` | 3,419 | 3,197 | 56 | 1.64% | 1,838,659.00 |
| 23 | `2026-W37` | `2026-09-07`–`09-13` | 3,424 | 3,245 | 48 | 1.40% | 1,846,454.00 |

Week 21 delivered GMV fell **₹396,176.00 (−20.91%)** vs Week 20 despite near-flat total order attempts (−1.08%) — a textbook operational confounder occurring during Wave 2 Boost post-launch.

> **Raw Audit Series Note:** `data_audit.json` (`kolkata_week21_app_version_anomaly.kolkata_weeks_19_to_23`) aggregates `raw.orders` *prior* to duplicate reconciliation (`3,348` delivered rows / `₹1,898,272.00` in Week 20 vs. `2,709` delivered rows / `₹1,502,415.00` in Week 21, a `−₹395,857.00` / `−20.85%` raw drop). The `₹319.00` difference vs. the canonical `clean.orders` drop (`−₹396,176.00` / `−20.91%`) comes from `4` rejected duplicate delivered rows (`₹3,252.00`) in Week 20 and `5` (`₹3,571.00`) in Week 21 stored in `clean.orders_rejected_duplicates`.

### 2.9 Duplicate Click Burst (1 Pair)
- `K0449858` (₹12.46) and `K0449863` (₹12.73): same `(restaurant_id=RJAI098, customer_id=U814962, click_ts=2026-08-27 12:56:00, campaign_id=CMP0405, platform=ios)`.
- Distinct `click_id`s and distinct CPC costs indicate two rapid taps within the same 1-minute timestamp resolution. Both are preserved and flagged `is_potential_duplicate_burst = TRUE`.

---

## 3. Unresolved / Open Analytical Items (Next Phase)
1. **Causal parallel trends & selection bias:** Restaurants self-selected into Boost; Difference-in-Differences (DiD) must validate parallel pre-trends before reporting `incremental_orders` or `incremental_roas`.
2. **Kolkata confounder strategy:** Decide whether DiD primary spec excludes Kolkata `2026-08-24..2026-08-29`, uses a city-day indicator, or runs both as robustness checks.
3. **Campaign start-date metadata drift:** Root cause inside the upstream ads service explaining why 229 campaigns served impressions/clicks 1–3 days before `campaigns.start_date` cannot be confirmed solely from this export; both headline and `is_in_campaign_window = TRUE` sensitivities are supported.
4. **No `web` ad clicks:** `ad_clicks.platform` contains only `android` (458,654) and `ios` (346,222), while `orders` and `sessions` include `web`. Causal comparisons should verify web traffic comparability.
