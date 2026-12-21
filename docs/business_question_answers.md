# AdTruth AI — 15 Business Question Answers

> Independently computed against DuckDB `clean.*` tables (2026-04-06 to 2026-10-04 (26 complete ISO weeks, IST)).
> Source JSON: `backend/data/profiles/business_questions.json` | API: `GET /api/v1/analytics/questions`.

## Question-to-Metric Mapping & Summary

| # | Business Question | Metric Key | Verified Answer |
|---:|---|---|---|
| 1 | What was total GMV over the six months? | `gmv` | INR 440,228,493.00 |
| 2 | How many restaurants ran Boost at least once? | `boost_restaurant_count` | 411 of 1080 restaurants (38.06%) |
| 3 | What is the overall CTR of Boost? | `ctr` | 3.5242% (viewable impressions) | 2.2937% (served impressions) |
| 4 | What share of Boost clicks led to an order? | `click_conversion_rate` | 5.2368% (24h last-click winning clicks; 5.25% any-touch 24h) |
| 5 | What was total ad spend? | `ad_spend` | INR 7,774,394.02 |
| 6 | What is the ROAS of Boost the way sales measures it? | `click_attributed_roas` | 3.12x (24h last-click delivered items_value_inr) |
| 7 | Which city has the highest CTR? | `ctr_by_city` | Ahmedabad (5.1146% viewable CTR; served CTR leader: Ahmedabad at 3.3280%) |
| 8 | Which cuisine converts clicks to orders best? | `conversion_by_cuisine` | Pizza (5.9557% 24h last-click conversion) |
| 9 | After launch, is the average order value different at restaurants that ran Boost? | `average_order_value_comparison` | Post-launch Boost AOV = INR 573.55 vs Non-Boost = INR 573.92 (raw diff = INR -0.37; pre-launch baseline diff = INR +18.64; naive DiD = INR -19.01) |
| 10 | Which week had the lowest GMV in Kolkata, and by how much did it fall? | `kolkata_lowest_gmv_week` | Dataset Week 21 (2026-W35, 2026-08-24 to 2026-08-30): INR 1,498,844.00 — fell INR 396,176.00 (-20.91%) vs Week 20 |
| 11 | What share of orders were cancelled, and what share failed at payment? | `cancellation_and_payment_failure_rates` | Cancelled: 3.9486% (32,060); Payment failed: 1.5888% (12,900) [1.5152% excl. Kolkata v7.4.0] |
| 12 | Which restaurant spent the most on Boost, and how much? | `top_spending_restaurant` | RCHE093 — Che Street Food Kitchen 93 (Chennai, Street Food): INR 40,783.67 |
| 13 | What share of all ad spend comes from the top 10% of advertisers? | `top_10pct_spend_share` | 19.26% (top 42 of 411; 18.83% using floor=41) |
| 14 | How did all-India GMV change in week 21 compared with week 20? | `all_india_week21_vs_week20_gmv` | INR +114,736.00 (+0.67%) all-India delivered GMV [INR 17,249,386.00 → INR 17,364,122.00]; excl. Kolkata: INR +510,912.00 (+3.33%) |
| 15 | How many distinct customers clicked an ad and then ordered from that restaurant? | `distinct_converting_customers` | 34,483 customers (24h window, delivered); 43,177 (any time after click, delivered) |

---

## Detailed Answers, Filters, Caveats & SQL Logic

### Q1. What was total GMV over the six months?

- **Answer:** **INR 440,228,493.00**
- **Metric key:** `gmv`
- **Filters / Scope:** clean.orders deduplicated on order_id; is_delivered = TRUE; items_value_inr (pre-discount food value).
- **Caveat:** Excludes cancelled (32,060) and payment_failed (12,900) attempts, excludes delivery fees (INR 12.59M), and does not deduct discounts (INR 14.67M). See details for alternative bases.

```sql
SELECT
                ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered), 2) AS gmv_delivered_items_inr,
                ROUND(SUM(gross_order_value_inr) FILTER (WHERE is_delivered), 2) AS gmv_delivered_incl_delivery_inr,
                ROUND(SUM(net_items_value_inr) FILTER (WHERE is_delivered), 2) AS gmv_delivered_net_after_discount_inr,
                ROUND(SUM(items_value_inr), 2) AS gmv_all_attempts_items_inr,
                COUNT(*) FILTER (WHERE is_delivered) AS delivered_orders,
                COUNT(*) AS total_unique_orders
            FROM clean.orders
```

### Q2. How many restaurants ran Boost at least once?

- **Answer:** **411 of 1080 restaurants (38.06%)**
- **Metric key:** `boost_restaurant_count`
- **Filters / Scope:** Distinct restaurant_id in clean.campaigns (1:1 match with clean.ad_clicks and clean.ad_impressions).
- **Caveat:** All 411 restaurants ran exactly 1 campaign each (317 orders objective, 94 visibility objective).

```sql
SELECT
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.campaigns) AS restaurants_with_campaign,
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.ad_clicks) AS restaurants_with_clicks,
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.ad_impressions) AS restaurants_with_impressions,
                (SELECT COUNT(*) FROM clean.restaurants) AS total_restaurants,
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.campaigns WHERE objective = 'orders') AS objective_orders,
                (SELECT COUNT(DISTINCT restaurant_id) FROM clean.campaigns WHERE objective = 'visibility') AS objective_visibility
```

### Q3. What is the overall CTR of Boost?

- **Answer:** **3.5242% (viewable impressions) | 2.2937% (served impressions)**
- **Metric key:** `ctr`
- **Filters / Scope:** Canonical CTR = total clicks / SUM(viewable_impressions) across clean.ad_clicks and clean.ad_impressions.
- **Caveat:** Served-impressions CTR is ~35% lower because only 65.1% of served impressions were viewable. Pre-campaign-start rows barely move CTR (0.0001 pp).

```sql
SELECT
                (SELECT COUNT(*) FROM clean.ad_clicks) AS total_clicks,
                (SELECT SUM(viewable_impressions) FROM clean.ad_impressions) AS viewable_impressions,
                (SELECT SUM(impressions) FROM clean.ad_impressions) AS served_impressions,
                CAST((SELECT COUNT(*) FROM clean.ad_clicks) AS DOUBLE) /
                    NULLIF((SELECT SUM(viewable_impressions) FROM clean.ad_impressions), 0) AS ctr_viewable,
                CAST((SELECT COUNT(*) FROM clean.ad_clicks) AS DOUBLE) /
                    NULLIF((SELECT SUM(impressions) FROM clean.ad_impressions), 0) AS ctr_served,
                CAST((SELECT COUNT(*) FROM clean.ad_clicks WHERE is_in_campaign_window) AS DOUBLE) /
                    NULLIF((SELECT SUM(viewable_impressions) FROM clean.ad_impressions WHERE is_in_campaign_window), 0) AS ctr_viewable_in_window
```

### Q4. What share of Boost clicks led to an order?

- **Answer:** **5.2368% (24h last-click winning clicks; 5.25% any-touch 24h)**
- **Metric key:** `click_conversion_rate`
- **Filters / Scope:** Delivered orders matched to same (customer_id, restaurant_id) click within 0..24h (last-click tie-break).
- **Caveat:** Observational correlation only — includes loyal/repeat buyers who would have ordered organically. Excludes 397 orders with NULL customer_id.

```sql
WITH last_click_24h AS (
                SELECT
                    o.order_id,
                    k.click_id,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id
                 AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts
                 AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            any_touch_24h AS (
                SELECT COUNT(DISTINCT k.click_id) AS any_touch_clicks_24h
                FROM clean.ad_clicks k
                JOIN clean.orders o
                  ON o.customer_id = k.customer_id
                 AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts
                 AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            any_touch_1h AS (
                SELECT COUNT(DISTINCT k.click_id) AS any_touch_clicks_1h
                FROM clean.ad_clicks k
                JOIN clean.orders o
                  ON o.customer_id = k.customer_id
                 AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts
                 AND o.order_ts <= k.click_ts + INTERVAL 1 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            )
            SELECT
                (SELECT COUNT(*) FROM clean.ad_clicks) AS total_clicks,
                (SELECT COUNT(DISTINCT click_id) FROM last_click_24h WHERE rn = 1) AS winning_last_clicks_24h,
                (SELECT COUNT(*) FROM last_click_24h WHERE rn = 1) AS attributed_orders_24h,
                (SELECT any_touch_clicks_24h FROM any_touch_24h) AS any_touch_clicks_24h,
                (SELECT any_touch_clicks_1h FROM any_touch_1h) AS any_touch_clicks_1h,
                CAST((SELECT COUNT(DISTINCT click_id) FROM last_click_24h WHERE rn = 1) AS DOUBLE) /
                    (SELECT COUNT(*) FROM clean.ad_clicks) AS conv_rate_last_click_24h,
                CAST((SELECT any_touch_clicks_24h FROM any_touch_24h) AS DOUBLE) /
                    (SELECT COUNT(*) FROM clean.ad_clicks) AS conv_rate_any_touch_24h,
                CAST((SELECT any_touch_clicks_1h FROM any_touch_1h) AS DOUBLE) /
                    (SELECT COUNT(*) FROM clean.ad_clicks) AS conv_rate_any_touch_1h
```

### Q5. What was total ad spend?

- **Answer:** **INR 7,774,394.02**
- **Metric key:** `ad_spend`
- **Filters / Scope:** SUM(cost_inr) across all 804,876 rows in clean.ad_clicks.
- **Caveat:** Includes INR 3,560.54 (0.046%) from 368 pre-campaign-start clicks that align with real impressions.

```sql
SELECT
                ROUND(SUM(cost_inr), 2) AS total_ad_spend_inr,
                ROUND(SUM(cost_inr) FILTER (WHERE is_in_campaign_window), 2) AS in_window_ad_spend_inr,
                ROUND(SUM(cost_inr) FILTER (WHERE is_pre_campaign_start), 2) AS pre_start_ad_spend_inr,
                COUNT(*) AS total_clicks,
                ROUND(AVG(cost_inr), 4) AS avg_cpc_inr
            FROM clean.ad_clicks
```

### Q6. What is the ROAS of Boost the way sales measures it?

- **Answer:** **3.12x (24h last-click delivered items_value_inr)**
- **Metric key:** `click_attributed_roas`
- **Filters / Scope:** Last-click 24h window, same customer & restaurant, delivered orders, items_value_inr / total ad_spend.
- **Caveat:** Matches sales' ~3x claim, but observational click attribution severely overstates true incrementality due to organic/repeat self-selection. See /api/v1/analytics/incrementality for causal DiD estimates.

```sql
WITH spend AS (
                SELECT SUM(cost_inr) AS total_spend FROM clean.ad_clicks
            ),
            lc_24h AS (
                SELECT o.order_id, o.items_value_inr, o.gross_order_value_inr, o.net_items_value_inr,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            lc_7d AS (
                SELECT o.order_id, o.items_value_inr,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 7 DAY
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            lc_1h AS (
                SELECT o.order_id, o.items_value_inr,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 1 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            )
            SELECT
                ROUND((SELECT total_spend FROM spend), 2) AS total_ad_spend_inr,
                ROUND((SELECT SUM(items_value_inr) FROM lc_24h WHERE rn = 1), 2) AS attributed_gmv_24h_inr,
                (SELECT SUM(items_value_inr) FROM lc_24h WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_24h_items_value,
                (SELECT SUM(gross_order_value_inr) FROM lc_24h WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_24h_gross_value,
                (SELECT SUM(net_items_value_inr) FROM lc_24h WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_24h_net_value,
                (SELECT SUM(items_value_inr) FROM lc_1h WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_1h_items_value,
                (SELECT SUM(items_value_inr) FROM lc_7d WHERE rn = 1) / (SELECT total_spend FROM spend) AS roas_7d_items_value
```

### Q7. Which city has the highest CTR?

- **Answer:** **Ahmedabad (5.1146% viewable CTR; served CTR leader: Ahmedabad at 3.3280%)**
- **Metric key:** `ctr_by_city`
- **Filters / Scope:** Aggregated from clean.ad_clicks and clean.ad_impressions joined via canonical restaurant city.
- **Caveat:** Differences across cities are relatively narrow — report both viewable and served CTR rankings.

```sql
WITH clicks AS (
                SELECT city, COUNT(*) AS clicks FROM clean.ad_clicks GROUP BY city
            ),
            impr AS (
                SELECT city, SUM(impressions) AS served_impressions, SUM(viewable_impressions) AS viewable_impressions
                FROM clean.ad_impressions GROUP BY city
            )
            SELECT
                c.city,
                c.clicks,
                i.viewable_impressions,
                i.served_impressions,
                CAST(c.clicks AS DOUBLE) / NULLIF(i.viewable_impressions, 0) AS ctr_viewable,
                CAST(c.clicks AS DOUBLE) / NULLIF(i.served_impressions, 0) AS ctr_served
            FROM clicks c
            JOIN impr i ON c.city = i.city
            ORDER BY ctr_viewable DESC
```

### Q8. Which cuisine converts clicks to orders best?

- **Answer:** **Pizza (5.9557% 24h last-click conversion)**
- **Metric key:** `conversion_by_cuisine`
- **Filters / Scope:** 24h last-click attribution, delivered orders, clean.ad_clicks enriched with restaurant cuisine.
- **Caveat:** Conversion rate reflects observational repeat/purchase propensity and cuisine price point, not causal ad lift.

```sql
WITH clicks_by_cuisine AS (
                SELECT cuisine, COUNT(*) AS total_clicks
                FROM clean.ad_clicks GROUP BY cuisine
            ),
            matched AS (
                SELECT o.order_id, k.click_id, k.cuisine,
                    ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY k.click_ts DESC, k.click_id DESC) AS rn
                FROM clean.orders o
                JOIN clean.ad_clicks k
                  ON o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id
                 AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
            ),
            conv_by_cuisine AS (
                SELECT cuisine, COUNT(DISTINCT click_id) AS winning_clicks, COUNT(*) AS attributed_orders
                FROM matched WHERE rn = 1 GROUP BY cuisine
            )
            SELECT
                c.cuisine,
                c.total_clicks,
                COALESCE(v.winning_clicks, 0) AS winning_clicks,
                COALESCE(v.attributed_orders, 0) AS attributed_orders,
                CAST(COALESCE(v.winning_clicks, 0) AS DOUBLE) / NULLIF(c.total_clicks, 0) AS click_conversion_rate
            FROM clicks_by_cuisine c
            LEFT JOIN conv_by_cuisine v ON c.cuisine = v.cuisine
            ORDER BY click_conversion_rate DESC
```

### Q9. After launch, is the average order value different at restaurants that ran Boost?

- **Answer:** **Post-launch Boost AOV = INR 573.55 vs Non-Boost = INR 573.92 (raw diff = INR -0.37; pre-launch baseline diff = INR +18.64; naive DiD = INR -19.01)**
- **Metric key:** `average_order_value_comparison`
- **Filters / Scope:** clean.orders (is_delivered = TRUE), split by city wave launch date (2026-06-01 Wave 1, 2026-07-27 Wave 2).
- **Caveat:** Most of the post-launch AOV difference already existed pre-launch (restaurant selection mix). Do not attribute raw AOV gap to Boost.

```sql
WITH tagged AS (
                SELECT
                    o.order_id,
                    o.items_value_inr,
                    o.order_date,
                    r.wave_launch_date,
                    (c.campaign_id IS NOT NULL) AS ever_treated
                FROM clean.orders o
                JOIN clean.restaurants r ON o.restaurant_id = r.restaurant_id
                LEFT JOIN clean.campaigns c ON o.restaurant_id = c.restaurant_id
                WHERE o.is_delivered
            )
            SELECT
                CASE WHEN order_date < wave_launch_date THEN 'pre_wave_launch' ELSE 'post_wave_launch' END AS period,
                ever_treated,
                COUNT(*) AS delivered_orders,
                ROUND(AVG(items_value_inr), 2) AS avg_order_value_inr,
                ROUND(STDDEV(items_value_inr), 2) AS sd_order_value_inr
            FROM tagged
            GROUP BY 1, 2
            ORDER BY 1, 2
```

### Q10. Which week had the lowest GMV in Kolkata, and by how much did it fall?

- **Answer:** **Dataset Week 21 (2026-W35, 2026-08-24 to 2026-08-30): INR 1,498,844.00 — fell INR 396,176.00 (-20.91%) vs Week 20**
- **Metric key:** `kolkata_lowest_gmv_week`
- **Filters / Scope:** clean.orders WHERE city = 'Kolkata' (includes 100 standardized Calcutta rows) AND is_delivered = TRUE.
- **Caveat:** Driven by the Kolkata-only Android 7.4.0 UPI payment failure outage (2026-08-24..2026-08-29; 64.47% UPI failure rate), NOT by Boost ads.

```sql
WITH wk AS (
                SELECT
                    dataset_week,
                    iso_week,
                    MIN(order_date) AS week_start,
                    MAX(order_date) AS week_end,
                    COUNT(*) AS total_attempts,
                    COUNT(*) FILTER (WHERE is_delivered) AS delivered_orders,
                    COUNT(*) FILTER (WHERE is_payment_failed) AS payment_failed_orders,
                    ROUND(100.0 * COUNT(*) FILTER (WHERE is_payment_failed) / COUNT(*), 2) AS payment_fail_pct,
                    ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered), 2) AS delivered_gmv_inr
                FROM clean.orders
                WHERE city = 'Kolkata'
                GROUP BY dataset_week, iso_week
            ),
            with_prev AS (
                SELECT *,
                    LAG(delivered_gmv_inr) OVER (ORDER BY dataset_week) AS prev_week_gmv_inr,
                    ROUND(delivered_gmv_inr - LAG(delivered_gmv_inr) OVER (ORDER BY dataset_week), 2) AS wow_diff_inr,
                    ROUND(100.0 * (delivered_gmv_inr - LAG(delivered_gmv_inr) OVER (ORDER BY dataset_week)) /
                        NULLIF(LAG(delivered_gmv_inr) OVER (ORDER BY dataset_week), 0), 2) AS wow_pct_change
                FROM wk
            )
            SELECT * FROM with_prev ORDER BY delivered_gmv_inr ASC LIMIT 5
```

### Q11. What share of orders were cancelled, and what share failed at payment?

- **Answer:** **Cancelled: 3.9486% (32,060); Payment failed: 1.5888% (12,900) [1.5152% excl. Kolkata v7.4.0]**
- **Metric key:** `cancellation_and_payment_failure_rates`
- **Filters / Scope:** All 811,935 deduplicated order attempts in clean.orders.
- **Caveat:** Payment failure rate includes 618 failures during Kolkata Android 7.4.0 UPI outage.

```sql
SELECT
                COUNT(*) AS total_unique_attempts,
                COUNT(*) FILTER (WHERE is_delivered) AS delivered,
                COUNT(*) FILTER (WHERE is_cancelled) AS cancelled,
                COUNT(*) FILTER (WHERE is_payment_failed) AS payment_failed,
                CAST(COUNT(*) FILTER (WHERE is_cancelled) AS DOUBLE) / COUNT(*) AS cancellation_rate,
                CAST(COUNT(*) FILTER (WHERE is_payment_failed) AS DOUBLE) / COUNT(*) AS payment_failure_rate,
                CAST(COUNT(*) FILTER (WHERE is_payment_failed AND NOT is_kolkata_v740_incident) AS DOUBLE) /
                    NULLIF(COUNT(*) FILTER (WHERE NOT is_kolkata_v740_incident), 0) AS payment_failure_rate_excl_kolkata_v740
            FROM clean.orders
```

### Q12. Which restaurant spent the most on Boost, and how much?

- **Answer:** **RCHE093 — Che Street Food Kitchen 93 (Chennai, Street Food): INR 40,783.67**
- **Metric key:** `top_spending_restaurant`
- **Filters / Scope:** SUM(cost_inr) grouped by restaurant_id across clean.ad_clicks.
- **Caveat:** Reflects full 6-month recorded click spend including any pre-start clicks.

```sql
SELECT
                k.restaurant_id,
                r.name,
                r.city,
                r.cuisine,
                r.rating,
                COUNT(*) AS clicks,
                ROUND(SUM(k.cost_inr), 2) AS total_spend_inr
            FROM clean.ad_clicks k
            JOIN clean.restaurants r ON k.restaurant_id = r.restaurant_id
            GROUP BY 1, 2, 3, 4, 5
            ORDER BY total_spend_inr DESC
            LIMIT 5
```

### Q13. What share of all ad spend comes from the top 10% of advertisers?

- **Answer:** **19.26% (top 42 of 411; 18.83% using floor=41)**
- **Metric key:** `top_10pct_spend_share`
- **Filters / Scope:** Ranked by total Boost ad spend across 411 distinct advertising restaurants.
- **Caveat:** Because 10% of 411 = 41.1, both CEIL (42) and FLOOR (41) shares are reported for transparency.

```sql
WITH rest_spend AS (
                SELECT restaurant_id, SUM(cost_inr) AS spend_inr
                FROM clean.ad_clicks
                GROUP BY restaurant_id
            ),
            ranked AS (
                SELECT
                    restaurant_id,
                    spend_inr,
                    ROW_NUMBER() OVER (ORDER BY spend_inr DESC, restaurant_id ASC) AS rn,
                    COUNT(*) OVER () AS n_advertisers,
                    SUM(spend_inr) OVER () AS total_spend
                FROM rest_spend
            )
            SELECT
                MAX(n_advertisers) AS total_advertisers,
                CAST(CEIL(MAX(n_advertisers) * 0.10) AS INTEGER) AS top_10pct_count_ceil,
                CAST(FLOOR(MAX(n_advertisers) * 0.10) AS INTEGER) AS top_10pct_count_floor,
                ROUND(SUM(spend_inr) FILTER (WHERE rn <= CEIL(n_advertisers * 0.10)), 2) AS top_10pct_spend_ceil_inr,
                ROUND(MAX(total_spend), 2) AS total_spend_inr,
                SUM(spend_inr) FILTER (WHERE rn <= CEIL(n_advertisers * 0.10)) / MAX(total_spend) AS share_ceil_42,
                SUM(spend_inr) FILTER (WHERE rn <= FLOOR(n_advertisers * 0.10)) / MAX(total_spend) AS share_floor_41
            FROM ranked
```

### Q14. How did all-India GMV change in week 21 compared with week 20?

- **Answer:** **INR +114,736.00 (+0.67%) all-India delivered GMV [INR 17,249,386.00 → INR 17,364,122.00]; excl. Kolkata: INR +510,912.00 (+3.33%)**
- **Metric key:** `all_india_week21_vs_week20_gmv`
- **Filters / Scope:** clean.orders (is_delivered = TRUE) for dataset_week 20 and 21.
- **Caveat:** All-India drop is heavily masked/driven by the Kolkata Android 7.4.0 UPI outage in week 21 (INR -396,176 in Kolkata alone) while the rest of India actually grew slightly.

```sql
WITH wk AS (
                SELECT
                    dataset_week,
                    iso_week,
                    MIN(order_date) AS week_start,
                    MAX(order_date) AS week_end,
                    COUNT(*) AS total_attempts,
                    COUNT(*) FILTER (WHERE is_delivered) AS delivered_orders,
                    COUNT(*) FILTER (WHERE is_payment_failed) AS payment_failed_orders,
                    ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered), 2) AS delivered_gmv_inr,
                    ROUND(SUM(items_value_inr) FILTER (WHERE is_delivered AND city != 'Kolkata'), 2) AS delivered_gmv_excl_kolkata_inr
                FROM clean.orders
                WHERE dataset_week IN (20, 21)
                GROUP BY dataset_week, iso_week
                ORDER BY dataset_week
            )
            SELECT * FROM wk
```

### Q15. How many distinct customers clicked an ad and then ordered from that restaurant?

- **Answer:** **34,483 customers (24h window, delivered); 43,177 (any time after click, delivered)**
- **Metric key:** `distinct_converting_customers`
- **Filters / Scope:** Distinct non-NULL customer_id matching same restaurant_id with order_ts >= click_ts.
- **Caveat:** Headline uses 24h delivered window consistent with semantic layer; wider windows increase overlap with organic repeat orders.

```sql
SELECT
                (
                    SELECT COUNT(DISTINCT o.customer_id)
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                     AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                    WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
                ) AS distinct_customers_24h_delivered,
                (
                    SELECT COUNT(DISTINCT o.customer_id)
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                     AND o.order_ts <= k.click_ts + INTERVAL 7 DAY
                    WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
                ) AS distinct_customers_7d_delivered,
                (
                    SELECT COUNT(DISTINCT o.customer_id)
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                    WHERE o.is_delivered AND o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
                ) AS distinct_customers_any_time_after_delivered,
                (
                    SELECT COUNT(DISTINCT o.customer_id)
                    FROM clean.orders o
                    JOIN clean.ad_clicks k
                      ON o.customer_id = k.customer_id
                     AND o.restaurant_id = k.restaurant_id
                     AND o.order_ts >= k.click_ts
                    WHERE o.customer_id IS NOT NULL AND k.customer_id IS NOT NULL
                ) AS distinct_customers_any_time_all_statuses
```
