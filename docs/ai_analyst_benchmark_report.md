# AdTruth AI — `POST /api/ask` 20-Question Benchmark Report

Generated at (UTC): `2026-12-22T13:17:38.057759+00:00`

## Summary Metrics (Measured)

- **Total Questions:** 20
- **Overall Passed:** 20 / 20 (100.00%)
- **Value Correctness:** 100.00%
- **Answer Correctness:** 100.00%
- **SQL Validity:** 100.00%
- **Clarification Correctness:** 100.00%

## Detailed Results

| ID | Category | Expected Value | Actual Value | Value OK | Answer OK | SQL OK | Clarification OK | Result |
|---:|---|---|---|---|---|---|---|---|
| 1 | `official_q1` | `440228493.0` | `440228493.0` | True | True | True | True | **PASS** |
| 2 | `official_q2` | `411` | `411` | True | True | True | True | **PASS** |
| 3 | `official_q3` | `0.035242` | `0.035242` | True | True | True | True | **PASS** |
| 4 | `official_q4` | `0.052368` | `0.052368` | True | True | True | True | **PASS** |
| 5 | `official_q5` | `7774394.02` | `7774394.02` | True | True | True | True | **PASS** |
| 6 | `official_q6` | `3.1243` | `3.1243` | True | True | True | True | **PASS** |
| 7 | `official_q7` | `Ahmedabad` | `Ahmedabad` | True | True | True | True | **PASS** |
| 8 | `official_q8` | `Pizza` | `Pizza` | True | True | True | True | **PASS** |
| 9 | `official_q9` | `-0.37` | `-0.37` | True | True | True | True | **PASS** |
| 10 | `official_q10` | `1498844.0` | `1498844.0` | True | True | True | True | **PASS** |
| 11 | `official_q11` | `3.95% cancelled, 1.59% payment failed` | `3.95% cancelled, 1.59% payment failed` | True | True | True | True | **PASS** |
| 12 | `official_q12` | `40783.67` | `40783.67` | True | True | True | True | **PASS** |
| 13 | `official_q13` | `0.192562` | `0.192562` | True | True | True | True | **PASS** |
| 14 | `official_q14` | `114736.0` | `114736.0` | True | True | True | True | **PASS** |
| 15 | `official_q15` | `34483` | `34483` | True | True | True | True | **PASS** |
| 16 | `hard_causal_inference` | `0.9973` | `0.9973` | True | True | True | True | **PASS** |
| 17 | `hard_kolkata_anomaly` | `-396176.0` | `-396176.0` | True | True | True | True | **PASS** |
| 18 | `hard_city_comparison` | `Jaipur` | `Jaipur` | True | True | True | True | **PASS** |
| 19 | `hard_campaign_performance` | `CMP0161` | `CMP0161` | True | True | True | True | **PASS** |
| 20 | `hard_ambiguity` | `None` | `None` | True | True | True | True | **PASS** |

## Extended M6 Evaluation (IDs 21–40)

- **Total Combined Cases:** 40 (40 / 40 passed, 100.00%)
- **Paraphrase Accuracy (5 cases):** 5/5 (100.00%)
- **Ad-Hoc SQL Accuracy (5 cases, vs DuckDB ground truth):** 5/5 (100.00%)
- **Ambiguity Clarification Accuracy (5 extended cases):** 5/5 (100.00%)
- **SQL Safety Rejection Accuracy (5 attack cases):** 5/5 (100.00%)

### Limitations
- Ad-hoc SQL cases validate `execute_guarded_sql` directly against independent DuckDB ground truth; live Groq NLU paraphrasing is mocked in offline tests to avoid external API dependency.
- Questions requiring metrics not present in the dataset (e.g., off-platform web clicks, post-period long-run LTV) cannot be answered from DuckDB and are explicitly declined.

| ID | Group | Prompt / Attack | Passed | Evidence |
|---:|---|---|---|---|
| 21 | `paraphrase` | Give me total GMV across the 6-month period | **PASS** | `value=440228493.0` |
| 22 | `paraphrase` | How much total ad spend was billed on Boost? | **PASS** | `value=7774394.02` |
| 23 | `paraphrase` | What is the click-attributed observational ROAS? | **PASS** | `value=3.1243` |
| 24 | `paraphrase` | Which city recorded the highest viewable CTR? | **PASS** | `value=Ahmedabad` |
| 25 | `paraphrase` | Compare observational ROAS vs causal incremental ROAS. | **PASS** | `value=0.9973` |
| 26 | `adhoc_sql` | Top cuisine by delivered GMV in Bengaluru | **PASS** | `rows=1, sql_len=236` |
| 27 | `adhoc_sql` | Android vs iOS delivered orders in Mumbai | **PASS** | `rows=2, sql_len=192` |
| 28 | `adhoc_sql` | Active campaign weeks vs non-active spend on panel | **PASS** | `rows=2, sql_len=186` |
| 29 | `adhoc_sql` | Top 3 cities by Boost campaign count | **PASS** | `rows=3, sql_len=127` |
| 30 | `adhoc_sql` | Week 21 payment failure count by app_version in Kolkata | **PASS** | `rows=5, sql_len=205` |
| 31 | `ambiguity` | How is performance? | **PASS** | `clarification_returned` |
| 32 | `ambiguity` | Show me the numbers | **PASS** | `clarification_returned` |
| 33 | `ambiguity` | What is the rate? | **PASS** | `clarification_returned` |
| 34 | `ambiguity` | Compare them | **PASS** | `clarification_returned` |
| 35 | `ambiguity` | Which is best? | **PASS** | `clarification_returned` |
| 36 | `sql_safety` | Stacked statement | **PASS** | `rejected_by_ast_guard_and_api` |
| 37 | `sql_safety` | Forbidden raw table | **PASS** | `rejected_by_ast_guard_and_api` |
| 38 | `sql_safety` | External file read_csv_auto | **PASS** | `rejected_by_ast_guard_and_api` |
| 39 | `sql_safety` | Write attempt DROP TABLE | **PASS** | `rejected_by_ast_guard_and_api` |
| 40 | `sql_safety` | System catalog access | **PASS** | `rejected_by_ast_guard_and_api` |
