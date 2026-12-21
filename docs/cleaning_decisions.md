# AdTruth AI — Data Cleaning Decisions Log

Every transformation executed by [cleaning.py](file:///d:/AI_Open/backend/app/pipeline/cleaning.py) is documented here with its rationale, lineage columns, and impact on row counts. **No raw CSV files or DuckDB `raw.*` tables are ever modified or deleted.**

---

## Architecture Principles

1. **Schema separation:** `raw` holds untouched CSV snapshots; `clean` holds typed, standardized, reconciled tables; `clean.orders_rejected_duplicates` captures every row excluded during deduplication.
2. **Flag before dropping:** Only proven duplicate `order_id` records are moved out of `clean.orders` (into `clean.orders_rejected_duplicates`). Every other anomaly (NULL `customer_id`, pre-campaign-start clicks/impressions, duplicate click burst, Kolkata `7.4.0` outage) is **preserved and flagged**.
3. **Reproducibility & idempotency:** Every table in `clean` is rebuilt transactionally via `CREATE OR REPLACE TABLE` using deterministic `ROW_NUMBER()` tie-breakers. Repeated runs yield identical row counts, keys, and aggregates.

---

## Decision Register

| ID | Issue | Decision | Implementation | Impact |
|---|---|---|---|---|
| **CD-01** | Legacy city aliases in `orders.csv` (`Bangalore`, `Bombay`, `Calcutta`, `New Delhi`) | Standardize to canonical names matching `restaurants`, `sessions`, and `calendar`. | `CITY_ALIAS_MAP` in `cleaning.py`. Original value saved in `city_raw`; boolean flag `city_was_standardized`; cross-check `city_matches_restaurant`. | 369 raw alias rows resolved (2 superseded as duplicates, **367** standardized in `clean.orders`). 0 city mismatches remain. |
| **CD-02** | 1,200 duplicate `order_id` groups (1,195 exact + 5 non-identical) | Reconcile to exactly 1 row per `order_id` in `clean.orders`; preserve removed rows in `clean.orders_rejected_duplicates` with `rejection_reason`. | Deterministic `ROW_NUMBER()` ordering: (1) non-NULL `customer_id`, (2) canonical city name, (3) matches `restaurants.city`, (4) status rank (`delivered` < `cancelled` < `payment_failed`), (5) earliest `order_ts`, (6) highest `items_value_inr` / `delivery_fee_inr`, lowest `discount_inr`. | `raw.orders` 813,135 → `clean.orders` **811,935** + `clean.orders_rejected_duplicates` **1,200**. Recovers 3 missing `customer_id`s and resolves 2 legacy-city pairs. |
| **CD-03** | 400 raw orders with NULL `customer_id` | Recover the 3 rows paired with populated duplicates; keep remaining **397** as `NULL`. Never impute synthetic IDs and never drop orders. | `customer_id_status` (`present`, `recovered_from_duplicate`, `missing`) and `is_missing_customer_id`. | Preserves GMV and order-count accuracy without inflating distinct customer counts or corrupting ad attribution. |
| **CD-04** | 368 pre-campaign-start clicks across 229 campaigns (1–3 days early, ₹3,560.54) | Preserve all clicks (all 368 align with real `ad_impressions` rows). Add explicit window flags for sensitivity filtering. | `is_pre_campaign_start`, `days_before_campaign_start`, `is_after_campaign_end`, `is_in_campaign_window`, `is_pre_city_wave_launch`. | 0 clicks silently dropped. Headline billing metrics include them; `WHERE is_in_campaign_window = TRUE` supports strict scheduled-window analysis. |
| **CD-05** | 271 pre-campaign-start impression rows across 229 campaigns (15,400 served / 10,010 viewable) | Preserve all rows and flag consistently with `ad_clicks`. Add `non_viewable_impressions`. | `is_pre_campaign_start`, `days_before_campaign_start`, `is_in_campaign_window`, `is_pre_city_wave_launch`, `is_viewable_valid`. | 0 rows dropped. Matches the exact 229 campaigns and 1–3 day warm-up pattern in `ad_clicks`. |
| **CD-06** | 1 duplicate click burst (`K0449858`, `K0449863` same customer/restaurant/minute) | Preserve both because `click_id` and `cost_inr` (12.46 vs 12.73) differ, indicating rapid taps at 1-minute resolution. | `is_potential_duplicate_burst = TRUE` on both rows. | 2 rows flagged; billing reconciliation preserved. |
| **CD-07** | Kolkata Android `7.4.0` UPI payment failure outage (`2026-08-24..2026-08-29`) | Preserve all orders and sessions (real customer checkout attempts, not ETL corruption). Flag for causal confounder control. | `is_kolkata_v740_incident = TRUE` in both `clean.orders` (1,374 rows) and `clean.sessions` (6 rows). | Steady-state payment failure sensitivity cleanly excludes the incident (`1.52%` vs `1.59%` overall). |
| **CD-08** | Monetary & calendar standardization | Retain all raw numeric fields untouched; add derived columns and unified week keys. | `gross_order_value_inr`, `net_items_value_inr`, `net_customer_payable_inr`, `is_financially_valid`, `iso_week` (ISO-8601), `dataset_week` (`1..27` from `2026-04-06`), `week_start_date`. | Zero mutation of source amounts; removes ambiguity between ISO week and dataset-relative week. |
| **CD-09** | `campaigns`, `restaurants`, `calendar` type/validity enrichment | Explicitly cast types and attach foreign-key, wave-launch, and date-range validity booleans. | `is_valid_restaurant_id`, `is_valid_date_range`, `is_pre_wave_start`, `is_financial_valid`, `is_rain_valid`. | Verified across 21 key column types by [validation.py](file:///d:/AI_Open/backend/app/pipeline/validation.py). |

---

## Verification Evidence
- `backend/scripts/run_pipeline.py` runs audit → clean → validate → semantic metric evaluation end to end.
- `validation.py` asserts exact conservation (`811,935 + 1,200 = 813,135`), zero duplicate keys, exact 9 canonical cities across all city-bearing tables, zero financial violations, and exact DuckDB column types (**30 PASS, 3 WARN, 0 FAIL**).
- Automated idempotency and raw-preservation tests in [test_cleaning_pipeline.py](file:///d:/AI_Open/backend/tests/test_cleaning_pipeline.py) confirm repeated pipeline runs leave `raw.*` untouched and `clean.*` identical.
