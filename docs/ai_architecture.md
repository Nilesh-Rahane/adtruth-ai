# AdTruth AI — AI Analyst Architecture

The AdTruth AI Analyst is a read-only, tool-calling analytics assistant with row-specific statistical grounding verification and deterministic fallback.

Core implementation files:
- [ai_tools.py](file:///d:/AI_Open/backend/app/services/ai_tools.py) — Pydantic-validated read-only `AnalystToolkit` (7 tools).
- [ai_agent.py](file:///d:/AI_Open/backend/app/services/ai_agent.py) — `AdTruthAnalystAgent`, OpenAI-compatible tool-calling loop, deterministic fallback, and `audit_statistical_grounding`.
- [analyst.py](file:///d:/AI_Open/backend/app/api/analyst.py) — FastAPI routes (`GET /api/v1/analyst/suggestions`, `POST /api/v1/analyst/ask`).
- [config.py](file:///d:/AI_Open/backend/app/core/config.py) & [`.env.example`](file:///d:/AI_Open/backend/.env.example) — `ADTRUTH_LLM_*` configuration.
- [AnalystPage.jsx](file:///d:/AI_Open/frontend/src/pages/AnalystPage.jsx) — Chat UI rendering mode badges, grounding verification status, and sanitized notices.

---

## 1. Provider Configuration vs. Live Availability

AdTruth AI separates **configured provider settings** from **per-response live execution**:

| Variable | `config.py` Default | `backend/.env.example` Template | Notes |
|---|---|---|---|
| `ADTRUTH_LLM_PROVIDER` | `openai_compatible` | `openai_compatible` | Uses OpenAI-compatible `/chat/completions` protocol |
| `ADTRUTH_LLM_BASE_URL` | `https://api.openai.com/v1` | `https://api.groq.com/openai/v1` | Template targets Groq's OpenAI-compatible endpoint |
| `ADTRUTH_LLM_MODEL` | `gpt-4o-mini` | `openai/gpt-oss-120b` | Configured model identifier |
| `ADTRUTH_LLM_API_KEY` | `""` | *(empty)* | Blank by default; must be supplied locally in `backend/.env` |
| `ADTRUTH_LLM_TIMEOUT_SECONDS` | `30.0` | `30` | Request timeout for provider HTTP calls |

- **`GET /api/v1/analyst/suggestions`** returns `llm_configured` (whether a non-empty key is set), `provider`, and `model` (`null` when unconfigured).
- **`llm_configured: true` does not guarantee every reply used the live LLM.** Each `POST /api/v1/analyst/ask` response independently reports its actual execution `mode` (`"llm_tool_calling"` or `"tool_grounded_fallback"`), `llm_available` boolean, and `llm_notice` if fallback occurred.

---

## 2. Tool-Calling Request / Response Flow

```mermaid
sequenceDiagram
    participant UI as AnalystPage.jsx
    participant API as POST /api/v1/analyst/ask
    participant Agent as AdTruthAnalystAgent
    participant LLM as OpenAI-Compatible API (e.g. Groq)
    participant Tools as AnalystToolkit (DuckDB + JSON)
    participant Audit as audit_statistical_grounding

    UI->>API: { question, history }
    API->>Agent: ask(question, history)
    alt ADTRUTH_LLM_API_KEY missing
        Agent->>Tools: Deterministic intent routing
        Agent->>Audit: Verify cited CIs vs tool outputs
        Agent-->>UI: mode="tool_grounded_fallback", llm_available=false
    else Key configured
        Agent->>LLM: POST /chat/completions (tools=7, tool_choice="auto", temp=0.1)
        alt HTTP error / timeout / connect error
            Agent->>Tools: Fallback deterministic routing
            Agent->>Audit: Verify cited CIs vs tool outputs
            Agent-->>UI: mode="tool_grounded_fallback", sanitized llm_notice
        else Tool calls returned (up to 4 iterations)
            Agent->>Tools: Validate args (Pydantic) & execute
            Tools-->>Agent: Verified JSON payload + ci_availability
            Agent->>LLM: Replay sanitized assistant tool_calls + tool results
            LLM-->>Agent: Final markdown answer
            Agent->>Audit: Row-specific CI normalization & verification
            Agent-->>UI: mode="llm_tool_calling", grounding_audit, kpi_cards
        end
    end
```

### Provider Compatibility Sanitization
`_sanitize_assistant_tool_message` replays only standard OpenAI message fields (`role`, `content`, `tool_calls`) when continuing the tool loop. Non-standard fields emitted by some OpenAI-compatible models (such as `reasoning` from `openai/gpt-oss-120b`) are stripped so subsequent turns do not trigger HTTP 400 errors. Outbound HTTPS uses `ssl.create_default_context()` for full OS-trusted TLS certificate verification.

---

## 3. Seven Read-Only Analytics Tools

Every tool is defined in `AnalystToolkit` ([ai_tools.py](file:///d:/AI_Open/backend/app/services/ai_tools.py)) and delegates strictly to `AnalyticsService` and `backend/app/semantic/metrics.yaml`:

| Exact Tool Name | Pydantic Schema | Validated Arguments & Constraints | Returned Scope |
|---|---|---|---|
| `get_overview` | `EmptyArgs` | None (`extra="forbid"`) | Period, summary KPIs, semantic metrics, causal headline, caveats |
| `get_business_questions` | `EmptyArgs` | None (`extra="forbid"`) | All 15 verified business questions (`id`, `question`, `answer`, `metric_key`, `caveat`) |
| `get_city_metrics` | `CityMetricsArgs` | `city?` (normalized via `CITY_ALIAS_MAP`, checked against 9 canonical cities) | City GMV, viewable/served CTR, failure rates, within-city DiD |
| `get_campaign_metrics` | `CampaignMetricsArgs` | `city?`, `objective?` (`orders` \| `visibility`), `limit` (`1..100`, default `20`) | Campaign summary, filters, top campaigns, pre-start click counts |
| `get_incrementality` | `EmptyArgs` | None (`extra="forbid"`) | Methodology, headline DiD, balance, pre-trends, wave/city results, Kolkata sensitivity, robustness highlights, `ci_availability` |
| `get_anomalies` | `EmptyArgs` | None (`extra="forbid"`) | Validation gate summary, 8 audit findings, Kolkata causal sensitivity |
| `get_metric_definition` | `MetricDefinitionArgs` | `metric_name` (`1..64` chars; supports aliases `roas`, `iroas`, `aov`, `spend`, etc.) | Official YAML formula, unit, filters, limitations, SQL |

### Security Restrictions
- **No Arbitrary SQL Execution:** No SQL runner tool exists in `AnalystToolkit`.
- **Strict Input Validation:** All schemas set `ConfigDict(extra="forbid")`. Unknown tool names, unsupported cities, invalid objectives, out-of-range limits, or unknown metric keys raise `ToolExecutionError` (which returns a structured error payload inside the tool loop or HTTP 400 at the endpoint).

---

## 4. Deterministic Fallback Behavior

When `ADTRUTH_LLM_API_KEY` is empty or the provider fails (`HTTPStatusError`, `TimeoutException`, `ConnectError`, or unexpected client exception), `_run_deterministic_tool_fallback` routes the question deterministically to the same read-only tools across 7 intent branches:
1. Kolkata / `7.4.0` / Week 21 / outage / anomaly queries (`get_anomalies`, `get_business_questions`)
2. Attributed vs. incremental ROAS / metric definition queries (`get_incrementality`, `get_metric_definition`)
3. Profitability / worth / break-even / incremental orders queries (`get_incrementality`, `get_overview`)
4. Campaign / review / spend queries (`get_campaign_metrics`, `get_incrementality`)
5. City / cities queries (`get_city_metrics`)
6. Default executive snapshot (`get_overview`, `get_incrementality`)

All fallback branches populate `tools_used`, `evidence`, `kpi_cards`, optional `chart`, `limitations`, and pass through `audit_statistical_grounding`.

---

## 5. `ci_availability` Metadata & Row-Specific Statistical Grounding Audit

### `ci_availability` Metadata (`get_incrementality`)
`get_incrementality` explicitly annotates which fields are **point-estimate-only** (`point_estimate_only_fields`) vs. full CI objects (`ci_95_low`, `ci_95_high`) and supplies the canonical missing-CI statement:
> `"Confidence interval not available in the returned analysis."`

Point-estimate-only fields include `kolkata_sensitivity.*.inc_roas_point`, `wave_heterogeneity.*.incremental_roas_point`, `city_heterogeneity[*].incremental_roas`, `robustness_highlights.psm_iroas_point`, `post_start_itt_iroas_point`, `full_active_weeks_iroas_point`, `orders_objective_iroas_point`, `visibility_objective_iroas_point`, `observational_click_attributed_roas_24h`, and `cost_per_incremental_order_inr`.

### Row-Specific Grounding Verifier (`audit_statistical_grounding`)
Implemented in [ai_agent.py](file:///d:/AI_Open/backend/app/services/ai_agent.py):
1. **Formatting Normalization (`_normalize_ci_text`):** Strips markdown bold/italic/code delimiters (`**`, `*`, `` ` ``, boundary `_`) while keeping snake_case keys intact; normalizes `\u202f` narrow no-break spaces and other Unicode spaces; normalizes Unicode dashes/minus signs (`–`, `—`, `−`); supports `x`, `%`, `₹`, `INR`, `Rs.`, comma-grouped numbers, inline intervals, and Markdown table `CI` columns while masking dates (`YYYY-MM-DD`) and version strings (`7.4.0`).
2. **Structured CI Registry (`_collect_ci_records`):** Indexes every returned `(ci_95_low, ci_95_high)` as a `CIRecord(source_path, analysis_key, metric_key, estimate, ci_low, ci_high)` rather than a flat pool of pairs.
3. **Clause/Row Context Matching (`_verify_ci_claim`):** Extracts each cited interval's local clause, Markdown table row, or section heading (`analysis_key`, `metric_key`, nearest point estimate) and compares values with precision-aware rounding tolerances (`_values_match`).
   - Rejects **cross-row borrowing** (e.g., headline CI `[0.7559, 1.2745]` attached to Kolkata-excluded sensitivity `1.0044x` or PSM `1.008x`).
   - Rejects **cross-metric borrowing** or mismatched intervals (e.g., IPW `[0.7504, 1.2829]` attached to headline `0.9973x`).
4. **Guardrail Quarantine:** If any claim fails verification, `_enrich_response` sets `grounding_audit.verified = false`, lists `ungrounded_ci_claims`, logs a warning, and appends a `Statistical Grounding Guardrail` notice containing `"Confidence interval not available in the returned analysis."`.

---

## 6. Safe Error Handling & Secret Redaction

- **Backend:** `_extract_safe_error_code` parses only sanitized alphanumeric `error.code` / `error.type` strings (`^[A-Za-z0-9_.\-]{1,64}$`) and never echoes raw response bodies, headers, or `Authorization` tokens into `llm_notice` or logs.
- **Frontend:** `sanitizeNotice` in [AnalystPage.jsx](file:///d:/AI_Open/frontend/src/pages/AnalystPage.jsx) provides defense-in-depth redaction for `Bearer ...`, `gsk_...`/`sk_...`, `Authorization:` headers, and raw `Traceback` lines.

---

## 7. API Contract & Mocked Test Coverage

### `POST /api/v1/analyst/ask` Response Fields
`question`, `answer`, `mode`, `llm_available`, `llm_notice`, `provider`, `model`, `tools_used`, `evidence`, `kpi_cards`, `chart`, `grounding_audit` (`verified`, `verified_ci_count`, `returned_ci_pair_count`, `ungrounded_ci_claims`), `limitations`, `suggested_followups`.

### Automated Tests (`backend/tests/test_ai_analyst.py`)
`test_ai_analyst.py` contains **37** tests (part of the **62**-test backend suite) using `httpx.MockTransport` and mocked tool payloads with **zero live Groq API calls**:
- All 7 tools and Pydantic rejection of disallowed tools/arguments.
- Groq OpenAI-compatible tool-calling loop, `reasoning` field stripping, HTTP 401/429/500 safe fallback, timeout fallback, and non-leakage of API keys.
- `ci_availability` metadata verification.
- Row-specific statistical grounding regression suite: markdown bold CIs, backticked CIs, `\u202f` narrow no-break spaces, en/em/hyphen dashes, `x`/`₹`/`%` units, rejecting headline CI borrowed by Kolkata-excluded sensitivity or PSM, rejecting mismatched IPW CI on headline, mixed valid+borrowed sentences, explicit missing-CI compliance, and all 7 deterministic fallback modes.
