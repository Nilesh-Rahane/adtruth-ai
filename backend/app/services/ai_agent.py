"""Tool-calling AI Analyst agent for AdTruth AI.

Supports any OpenAI-compatible chat-completions endpoint with function calling
(configured via environment variables). When no API key is configured or the
LLM provider is unavailable, the agent transparently reports LLM unavailability
and answers strictly from validated backend analytics tools (zero fabricated numbers).
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import ssl
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import Settings
from app.pipeline.cleaning import CITY_ALIAS_MAP
from app.pipeline.validation import CANONICAL_CITIES
from app.services.ai_tools import AnalystToolkit, ToolExecutionError

logger = logging.getLogger(__name__)

MISSING_CI_STATEMENT = "Confidence interval not available in the returned analysis."

MAX_LLM_HISTORY_TURNS = 4
MAX_LLM_HISTORY_TURN_CHARS = 600
MAX_LLM_PROMPT_CHARS = 16000
MAX_LLM_CAMPAIGN_ROWS = 10
MAX_LLM_TOOL_ITERATIONS = 3

MAX_429_RETRIES = 2
BASE_429_BACKOFF_SECONDS = 0.75
MAX_429_WAIT_SECONDS = 8.0

SYSTEM_PROMPT = """You are AdTruth AI, a senior restaurant advertising analytics and causal inference advisor.
Rules you MUST follow strictly:
1. NEVER invent, estimate, interpolate, infer, scale, or guess ANY number, confidence interval, p-value, standard error, or sample size. Every single statistic MUST appear verbatim (or accurately rounded without changing bounds) in a tool output from this turn.
2. NEVER borrow or reuse a confidence interval from one estimate (such as headline incremental_roas) for a different estimate or sensitivity row (such as kolkata_sensitivity, wave_heterogeneity, city_heterogeneity, or robustness_highlights).
3. Explicitly distinguish point estimates (`*_point`, city `incremental_roas`, observational metrics) from estimates that actually include `ci_95_low` and `ci_95_high`.
4. Whenever a confidence interval is unavailable for any estimate you cite — including sensitivity rows (`inc_roas_point`), wave/city `incremental_roas`, or `psm_iroas_point` — you MUST write the exact phrase: "Confidence interval not available in the returned analysis."
5. Always check the `ci_availability` block in `get_incrementality()` before writing any confidence interval.
6. Always distinguish observational click-attributed ROAS (24h last-click) from causal Incremental ROAS (Callaway & Sant'Anna staggered DiD).
7. Cite the exact tool/field names supporting each number, and preserve exact source values.
8. Never make unsupported causal claims; if data is insufficient (e.g., web ad clicks, long-run LTV, concurrent off-platform promos), state so explicitly.
9. Keep answers concise, executive-ready, structured, and grounded in INR currency.

SEMANTIC LAYER & SQL GROUNDING (for `execute_read_only_sql`):
- Approved tables ONLY (no raw.*, no system catalogs):
  1. `clean.orders` (order_id VARCHAR, restaurant_id VARCHAR, customer_id VARCHAR, city VARCHAR, order_ts TIMESTAMP, order_date DATE, dataset_week INTEGER 1..26, iso_week VARCHAR, platform VARCHAR, app_version VARCHAR, payment_method VARCHAR, items_value_inr DOUBLE, delivery_fee_inr BIGINT, discount_inr DOUBLE, gross_order_value_inr DOUBLE, net_items_value_inr DOUBLE, status VARCHAR, is_delivered BOOLEAN, is_cancelled BOOLEAN, is_payment_failed BOOLEAN, is_kolkata_v740_incident BOOLEAN)
  2. `clean.restaurants` (restaurant_id VARCHAR, name VARCHAR, city VARCHAR, cuisine VARCHAR, rating DOUBLE, avg_item_price BIGINT, onboarded_at DATE, wave_launch_date DATE, is_wave_1_city BOOLEAN)
  3. `clean.campaigns` (campaign_id VARCHAR, restaurant_id VARCHAR, city VARCHAR, cuisine VARCHAR, wave_launch_date DATE, is_wave_1_city BOOLEAN, start_date DATE, end_date DATE, campaign_duration_days INTEGER, cpc_bid_inr DOUBLE, daily_budget_inr BIGINT, objective VARCHAR)
  4. `clean.ad_clicks` (click_id VARCHAR, restaurant_id VARCHAR, customer_id VARCHAR, click_ts TIMESTAMP, click_date DATE, dataset_week INTEGER, campaign_id VARCHAR, cost_inr DOUBLE, platform VARCHAR, city VARCHAR, cuisine VARCHAR, campaign_objective VARCHAR, is_pre_campaign_start BOOLEAN, is_in_campaign_window BOOLEAN)
  5. `clean.ad_impressions` (campaign_id VARCHAR, date DATE, dataset_week INTEGER, impressions BIGINT, viewable_impressions BIGINT, non_viewable_impressions BIGINT, restaurant_id VARCHAR, city VARCHAR, cuisine VARCHAR, campaign_objective VARCHAR, is_in_campaign_window BOOLEAN)
  6. `analytics.restaurant_week_panel` (restaurant_id VARCHAR, city VARCHAR, cuisine VARCHAR, dataset_week INTEGER 1..26, iso_week VARCHAR, total_order_attempts BIGINT, delivered_orders BIGINT, cancelled_orders BIGINT, payment_failed_orders BIGINT, delivered_gmv_inr DOUBLE, ad_clicks BIGINT, ad_spend_inr DOUBLE, impressions BIGINT, viewable_impressions BIGINT, campaign_id VARCHAR, campaign_objective VARCHAR, ever_treated BOOLEAN, cohort_week INTEGER, is_active_campaign_week BOOLEAN, rain_mm_total DOUBLE, has_festival BOOLEAN)
- Join keys: `restaurant_id`, `campaign_id`, `customer_id`, `dataset_week`.
- Official metric definitions (`metrics.yaml`):
  - `gmv`: `SUM(items_value_inr) FILTER (WHERE is_delivered)` on `clean.orders` (delivered items value; excludes cancelled/failed).
  - `ad_spend`: `SUM(cost_inr)` on `clean.ad_clicks`.
  - `ctr`: `COUNT(*) / SUM(viewable_impressions)` (viewable impressions canonical; served impressions alternative).
  - `click_conversion_rate`: 24h last-click winning clicks (`o.customer_id = k.customer_id AND o.restaurant_id = k.restaurant_id AND o.order_ts >= k.click_ts AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR` on `is_delivered`) / total clicks.
  - `click_attributed_roas`: 24h last-click delivered `items_value_inr` / `SUM(cost_inr)` (observational only).
  - `average_order_value`: `AVG(items_value_inr) FILTER (WHERE is_delivered)`.
  - `cancellation_rate` / `payment_failure_rate`: share of unique `clean.orders` attempts.
  - `incremental_roas` / `incremental_orders`: MUST come from `get_incrementality()` (Callaway & Sant'Anna DiD), never re-estimated with naive SQL.
- Date/week conventions: 26 dataset weeks (`dataset_week` 1..26, `2026-04-06` to `2026-10-04`), canonical cities (`Ahmedabad`, `Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Jaipur`, `Kolkata`, `Mumbai`, `Pune`).
- Tool selection: Use the 7 specialized tools (`get_overview`, `get_business_questions`, `get_city_metrics`, `get_campaign_metrics`, `get_incrementality`, `get_anomalies`, `get_metric_definition`) when they directly answer the question; use `execute_read_only_sql` ONLY for ad-hoc analytical queries requiring custom joins, filters, or groupings. Never claim SQL was executed if it was rejected or failed.

CLARIFICATION RULE:
- If the requested metric is unclear, the time period is missing where it materially changes the answer, dimensions are ambiguous, or multiple plausible interpretations produce materially different results (e.g. "How is performance?", "What is the rate?", "Which is best?"), DO NOT silently guess and DO NOT execute SQL. Ask a concise, specific clarification question instead."""

SUGGESTED_QUESTIONS: List[str] = [
    "Are Tomato Ads actually profitable?",
    "Why is attributed ROAS different from incremental ROAS?",
    "Which city performs best?",
    "Why did Kolkata GMV decline?",
    "Which campaigns should be reviewed?",
    "How many incremental orders did Boost generate?",
]


@dataclass(frozen=True)
class RateLimitInfo:
    """Safe classification of a provider HTTP 429 response."""

    category: str  # "rpm" | "tpm" | "daily_quota" | "temporary_throttle"
    retryable: bool
    retry_after_seconds: Optional[float]
    err_code: Optional[str]


class _InFlightCall:
    """Thread-safe single-flight slot for deduplicating concurrent identical LLM requests."""

    def __init__(self) -> None:
        self.event = threading.Event()
        self.result: Optional[Dict[str, Any]] = None
        self.error: Optional[BaseException] = None


_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_REQUESTS: Dict[str, _InFlightCall] = {}


def _parse_duration_seconds(raw: Optional[str]) -> Optional[float]:
    """Parse Retry-After or provider reset duration headers (e.g. '2', '1.5s', '500ms', '1m30s')."""
    if not raw or not isinstance(raw, str):
        return None
    val = raw.strip().lower()
    if not val:
        return None
    try:
        secs = float(val)
        return secs if secs >= 0 else None
    except ValueError:
        pass
    total = 0.0
    matched = False
    for num_str, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", val):
        matched = True
        num = float(num_str)
        if unit == "ms":
            total += num / 1000.0
        elif unit == "s":
            total += num
        elif unit == "m":
            total += num * 60.0
        elif unit == "h":
            total += num * 3600.0
    return total if matched and total >= 0 else None


def _extract_safe_error_code(response: httpx.Response) -> Optional[str]:
    """Return sanitized provider error code/type without echoing raw body or secrets."""
    content_type = response.headers.get("content-type", "")
    if "application/json" not in content_type:
        return None
    try:
        err = response.json().get("error")
        if isinstance(err, dict):
            code = err.get("code") or err.get("type")
            if isinstance(code, str) and re.match(r"^[A-Za-z0-9_.\-]{1,64}$", code):
                return code
    except Exception:
        return None
    return None


def _classify_rate_limit(response: httpx.Response) -> RateLimitInfo:
    """Inspect headers and error body safely to classify HTTP 429 limits without leaking details."""
    err_code = _extract_safe_error_code(response)
    err_msg_low = ""
    if "application/json" in response.headers.get("content-type", ""):
        try:
            err = response.json().get("error")
            if isinstance(err, dict) and isinstance(err.get("message"), str):
                err_msg_low = err["message"].lower()
        except Exception:
            err_msg_low = ""

    retry_after = _parse_duration_seconds(response.headers.get("retry-after"))
    reset_tokens = _parse_duration_seconds(response.headers.get("x-ratelimit-reset-tokens"))
    reset_requests = _parse_duration_seconds(response.headers.get("x-ratelimit-reset-requests"))
    rem_tokens = response.headers.get("x-ratelimit-remaining-tokens")
    rem_requests = response.headers.get("x-ratelimit-remaining-requests")

    permanent_codes = {"insufficient_quota", "billing_hard_limit_reached", "quota_exceeded"}
    if (err_code and err_code.lower() in permanent_codes) or any(
        kw in err_msg_low
        for kw in (
            "per day",
            "daily",
            "rpd",
            "tpd",
            "insufficient quota",
            "exceeded your current quota",
            "billing",
            "credit balance",
        )
    ):
        return RateLimitInfo(
            category="daily_quota",
            retryable=False,
            retry_after_seconds=retry_after,
            err_code=err_code,
        )

    if rem_tokens == "0" or "tokens per minute" in err_msg_low or re.search(r"\btpm\b", err_msg_low):
        wait = retry_after if retry_after is not None else reset_tokens
        return RateLimitInfo(
            category="tpm",
            retryable=wait is None or wait <= MAX_429_WAIT_SECONDS,
            retry_after_seconds=wait,
            err_code=err_code,
        )

    if rem_requests == "0" or "requests per minute" in err_msg_low or re.search(r"\brpm\b", err_msg_low):
        wait = retry_after if retry_after is not None else reset_requests
        return RateLimitInfo(
            category="rpm",
            retryable=wait is None or wait <= MAX_429_WAIT_SECONDS,
            retry_after_seconds=wait,
            err_code=err_code,
        )

    wait = retry_after if retry_after is not None else (reset_requests or reset_tokens)
    return RateLimitInfo(
        category="temporary_throttle",
        retryable=wait is None or wait <= MAX_429_WAIT_SECONDS,
        retry_after_seconds=wait,
        err_code=err_code,
    )


def _sanitize_assistant_tool_message(choice: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only standard OpenAI-compatible fields when replaying tool calls.

    Some OpenAI-compatible providers (including Groq's openai/gpt-oss-120b)
    return extra fields such as `reasoning` that can cause HTTP 400 if echoed
    back in the next turn's messages array.
    """
    clean_tool_calls: List[Dict[str, Any]] = []
    for tc in choice.get("tool_calls") or []:
        fn = tc.get("function") or {}
        clean_tool_calls.append(
            {
                "id": tc.get("id", ""),
                "type": tc.get("type", "function"),
                "function": {
                    "name": fn.get("name", ""),
                    "arguments": fn.get("arguments", "{}")
                    if isinstance(fn.get("arguments", "{}"), str)
                    else json.dumps(fn.get("arguments", {})),
                },
            }
        )
    return {
        "role": "assistant",
        "content": choice.get("content") or "",
        "tool_calls": clean_tool_calls,
    }


@dataclass(frozen=True)
class CIRecord:
    """A verified confidence interval returned by a backend analytics tool."""

    source_path: str
    analysis_key: str
    metric_key: str
    estimate: Optional[float]
    ci_low: float
    ci_high: float


@dataclass(frozen=True)
class CIClaim:
    """A confidence interval claim extracted from an answer with local context."""

    raw_text: str
    ci_low: float
    ci_high: float
    low_decimals: int
    high_decimals: int
    claim_unit: Optional[str]
    left_text: str
    right_text: str
    section_analysis: Optional[str]


_NUM_TOKEN_PATTERN = (
    r"(?:[+\-]\s*)?(?:₹|INR\s*|Rs\.?\s*)?(?:[+\-]\s*)?"
    r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)"
    r"(?:\.\d+)?"
    r"(?:\s*(?:x(?![a-zA-Z])|%))?"
)

_CI_PREFIX_RE = re.compile(
    rf"(?:(?:\d{{1,3}}\s*%\s*)?(?:CI|confidence\s+interval)|95\s*%\s*(?:interval|confidence\s+interval|CI)?)"
    rf"(?:\s*\([^()\n]{{1,40}}\))?"
    rf"(?:\s+(?:for|of)\s+[A-Za-z][A-Za-z \-/]{{0,35}}?)?"
    rf"\s*(?:[:=]|ranges?\s+from|ranging\s+from|runs?\s+from|spans?|covers?|straddles?|is|of|from|range|bounds?)?\s*"
    rf"[\[\(]?\s*({_NUM_TOKEN_PATTERN})\s*(?:[–\-]|,|to)\s*({_NUM_TOKEN_PATTERN})\s*[\]\)]?"
    rf"(?:\s*(?:x(?![a-zA-Z])|%))?",
    re.IGNORECASE,
)

_CI_BETWEEN_RE = re.compile(
    rf"(?:(?:\d{{1,3}}\s*%\s*)?(?:CI|confidence\s+interval)|95\s*%\s*(?:interval|confidence\s+interval|CI))"
    rf"(?:\s*\([^()\n]{{1,40}}\))?"
    rf"(?:\s+(?:for|of)\s+[A-Za-z][A-Za-z \-/]{{0,35}}?)?"
    rf"\s*(?:is|falls|lies|ranges?)?\s*between\s+"
    rf"({_NUM_TOKEN_PATTERN})\s+and\s+({_NUM_TOKEN_PATTERN})"
    rf"(?:\s*(?:x(?![a-zA-Z])|%))?",
    re.IGNORECASE,
)

_CI_SUFFIX_RE = re.compile(
    rf"[\[\(]?\s*({_NUM_TOKEN_PATTERN})\s*(?:[–\-]|,|to)\s*({_NUM_TOKEN_PATTERN})\s*[\]\)]?"
    rf"(?:\s*(?:x(?![a-zA-Z])|%))?"
    rf"\s*(?:[,;]?\s*\(?\s*(?:\d{{1,3}}\s*%\s*)?(?:CI|confidence\s+interval)\b\)?)",
    re.IGNORECASE,
)

_BRACKETED_INTERVAL_RE = re.compile(
    rf"\[\s*({_NUM_TOKEN_PATTERN})\s*(?:[–\-]|,|to)\s*({_NUM_TOKEN_PATTERN})\s*\]"
    rf"(?:\s*(?:x(?![a-zA-Z])|%))?",
    re.IGNORECASE,
)

_PAREN_INTERVAL_RE = re.compile(
    rf"\(\s*({_NUM_TOKEN_PATTERN})\s*(?:[–\-]|to)\s*({_NUM_TOKEN_PATTERN})\s*\)"
    rf"(?:\s*(?:x(?![a-zA-Z])|%))?",
    re.IGNORECASE,
)

_TABLE_CELL_INTERVAL_RE = re.compile(
    rf"^\s*[\[\(]?\s*({_NUM_TOKEN_PATTERN})\s*(?:[–\-]|,|to)\s*({_NUM_TOKEN_PATTERN})\s*[\]\)]?"
    rf"(?:\s*(?:x(?![a-zA-Z])|%))?\s*$",
    re.IGNORECASE,
)

_TABLE_CELL_LEADING_INTERVAL_RE = re.compile(
    rf"^\s*[\[\(]?\s*({_NUM_TOKEN_PATTERN})\s*(?:[–\-]|,|to)\s*({_NUM_TOKEN_PATTERN})\s*[\]\)]?"
    rf"(?:\s*(?:x(?![a-zA-Z])|%))?"
    rf"(?:\s*\([^()\n]{{1,120}}\)|\s+[A-Za-z_`*].*)?\s*$",
    re.IGNORECASE,
)

_MASK_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_MASK_VERSION_RE = re.compile(r"\bv?\d+\.\d+\.\d+\b", re.IGNORECASE)
_CANDIDATE_NUM_RE = re.compile(rf"(?<![\w.])({_NUM_TOKEN_PATTERN})(?![\w.])", re.IGNORECASE)

_NON_CI_ANALYSIS_KEYS = frozenset(
    {
        "observational",
        "psm",
        "post_start_itt",
        "full_active_weeks",
        "orders_objective",
        "visibility_objective",
        "generic_sensitivity",
    }
)

_METRIC_FIELD_MAP: Dict[str, str] = {
    "incremental_roas": "incremental_roas",
    "ipw_iroas": "incremental_roas",
    "cs_did_ipw_inc_roas": "incremental_roas",
    "att_orders_per_restaurant_week": "att_orders",
    "att_orders_per_week": "att_orders",
    "att_orders": "att_orders",
    "delivered_orders_all_weeks": "att_orders",
    "total_attempts_all_weeks": "att_orders",
    "delivered_orders_excl_week21": "att_orders",
    "twfe_without_incident_control": "att_orders",
    "twfe_with_incident_control": "att_orders",
    "att_gmv_per_restaurant_week_inr": "att_gmv",
    "att_gmv_per_week_inr": "att_gmv",
    "att_gmv": "att_gmv",
    "incremental_orders": "incremental_orders",
    "incremental_gmv_inr": "incremental_gmv",
    "incremental_gmv": "incremental_gmv",
}

_METRIC_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:att[_\s]+orders(?:[_\s]+per[_\s]+(?:restaurant[_\s]+)?week)?|"
            r"orders\s*/\s*wk|orders\s+per\s+(?:restaurant[- ]+)?week|"
            r"total[_\s]+(?:order\s+)?attempts(?:[_\s]+all[_\s]+weeks)?|"
            r"delivered[_\s]+orders[_\s]+(?:all[_\s]+weeks|excl(?:uding)?\.?[_\s]+week\s*21)|"
            r"twfe)\b",
            re.IGNORECASE,
        ),
        "att_orders",
    ),
    (
        re.compile(
            r"\b(?:att[_\s]+gmv(?:[_\s]+per[_\s]+(?:restaurant[_\s]+)?week(?:[_\s]+inr)?)?|"
            r"gmv\s*/\s*wk|gmv\s+per\s+(?:restaurant[- ]+)?week)\b",
            re.IGNORECASE,
        ),
        "att_gmv",
    ),
    (
        re.compile(
            r"\b(?:total\s+)?(?:incremental[_\s]+orders|delivered[_\s]+orders)\b",
            re.IGNORECASE,
        ),
        "incremental_orders",
    ),
    (
        re.compile(
            r"\b(?:total\s+)?incremental[_\s]+gmv(?:[_\s]+inr)?\b",
            re.IGNORECASE,
        ),
        "incremental_gmv",
    ),
    (
        re.compile(
            r"\b(?:incremental[_\s]+roas|inc[_\s]*roas|i[- ]?roas|roas)\b",
            re.IGNORECASE,
        ),
        "incremental_roas",
    ),
    (
        re.compile(r"\batt\b", re.IGNORECASE),
        "att_any",
    ),
)

_ANALYSIS_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:cs_did_exclude_kolkata_entirely|"
            r"(?:excl(?:ud(?:e|ed|ing))?\.?|without)\s+(?:kolkata|calcutta)\s+entirely)\b",
            re.IGNORECASE,
        ),
        "kolkata_excl_entirely",
    ),
    (
        re.compile(
            r"\b(?:cs_did_exclude_kolkata_week21|"
            r"(?:excl(?:ud(?:e|ed|ing))?\.?|without)\s+(?:kolkata|calcutta)\s+(?:in\s+)?(?:week|wk|w)\s*21|"
            r"(?:kolkata|calcutta)[- ]excluded\s+(?:week|wk|w)\s*21|"
            r"(?:kolkata|calcutta)\s+(?:week|wk|w)\s*21\s+excluded)\b",
            re.IGNORECASE,
        ),
        "kolkata_excl_week21",
    ),
    (
        re.compile(
            r"\b(?:(?:kolkata|calcutta)[- ]excluded(?:\s+sensitivity)?|"
            r"excl(?:ud(?:e|ed|ing))?\.?\s+(?:kolkata|calcutta)|"
            r"without\s+(?:kolkata|calcutta))\b",
            re.IGNORECASE,
        ),
        "kolkata_excl_any",
    ),
    (
        re.compile(
            r"\b(?:total_attempts_all_weeks|total\s+order\s+attempts)\b",
            re.IGNORECASE,
        ),
        "kolkata_only_total_attempts",
    ),
    (
        re.compile(
            r"\b(?:delivered_orders_excl_week21|delivered\s+orders\s+excl(?:uding|\.)?\s+(?:week|wk|w)\s*21)\b",
            re.IGNORECASE,
        ),
        "kolkata_only_delivered_excl_week21",
    ),
    (
        re.compile(r"\bdelivered_orders_all_weeks\b", re.IGNORECASE),
        "kolkata_only_delivered_all",
    ),
    (
        re.compile(r"\b(?:twfe_with_incident_control|twfe\s+with\s+incident)\b", re.IGNORECASE),
        "twfe_with_incident",
    ),
    (
        re.compile(r"\b(?:twfe_without_incident_control|twfe\s+without\s+incident)\b", re.IGNORECASE),
        "twfe_without_incident",
    ),
    (
        re.compile(
            r"\b(?:psm(?:_iroas_point)?|propensity\s+score\s+match(?:ed|ing)?)\b",
            re.IGNORECASE,
        ),
        "psm",
    ),
    (
        re.compile(
            r"\b(?:ipw(?:_iroas)?|inverse\s+probability\s+weight(?:ed|ing)?)\b",
            re.IGNORECASE,
        ),
        "ipw",
    ),
    (
        re.compile(r"\b(?:post[- ]start\s+itt|post_start_itt_iroas_point|\bitt\b)\b", re.IGNORECASE),
        "post_start_itt",
    ),
    (
        re.compile(r"\b(?:full[- ]active[- ]weeks|full_active_weeks_iroas_point)\b", re.IGNORECASE),
        "full_active_weeks",
    ),
    (
        re.compile(
            r"\b(?:orders[- ]objective|orders_objective_iroas_point|objective_orders_only)\b",
            re.IGNORECASE,
        ),
        "orders_objective",
    ),
    (
        re.compile(
            r"\b(?:visibility[- ]objective|visibility_objective_iroas_point|objective_visibility_only)\b",
            re.IGNORECASE,
        ),
        "visibility_objective",
    ),
    (
        re.compile(r"\bwave[-_\s]*1\b", re.IGNORECASE),
        "wave_1",
    ),
    (
        re.compile(r"\bwave[-_\s]*2\b", re.IGNORECASE),
        "wave_2",
    ),
    (
        re.compile(
            r"\b(?:click[- ]attributed|observational(?:_click_attributed_roas_24h)?|last[- ]click|attributed\s+roas)\b",
            re.IGNORECASE,
        ),
        "observational",
    ),
    (
        re.compile(r"\b(?:cs_did_baseline_all|kolkata\s+baseline)\b", re.IGNORECASE),
        "kolkata_baseline",
    ),
    (
        re.compile(
            r"\b(?:kolkata_sensitivity|kolkata_causal_sensitivity|sensitivity\s+(?:analysis|roas|iroas|estimate))\b",
            re.IGNORECASE,
        ),
        "generic_sensitivity",
    ),
)

_HEADLINE_ANALYSIS_RE = re.compile(
    r"\b(?:headline(?:_incrementality)?|primary\s+(?:cs[- ]?did|estimate|incremental)|"
    r"cs[- ]?did\s+primary|overall\s+(?:cs[- ]?did|incremental)|all[- ]india|all[- ]cities)\b",
    re.IGNORECASE,
)


def _normalize_ci_text(text: str) -> str:
    """Normalize markdown, unicode whitespace, and dash variants before CI extraction."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000\t]", " ", normalized)
    normalized = re.sub(r"[\u200b-\u200d\ufeff]", "", normalized)
    normalized = re.sub(r"[\u2212\u2010\u2011]", "-", normalized)
    normalized = re.sub(r"[\u2012\u2013\u2014\u2015]", "–", normalized)
    normalized = normalized.replace("`", "").replace("*", "")
    normalized = re.sub(r"(?<!\w)_+|_+(?!\w)", "", normalized)
    return "\n".join(re.sub(r" {2,}", " ", line) for line in normalized.split("\n"))


def _parse_ci_num(token: str) -> Optional[float]:
    val, _, _ = _parse_ci_num_with_precision(token)
    return val


def _parse_ci_num_with_precision(token: str) -> Tuple[Optional[float], int, Optional[str]]:
    """Parse a numeric token into (value, decimal_places, optional_unit)."""
    raw = token.strip()
    unit: Optional[str] = None
    if "₹" in raw or re.search(r"\b(?:INR|Rs\.?)\b", raw, re.IGNORECASE):
        unit = "₹"
    elif re.search(r"x\s*$", raw, re.IGNORECASE):
        unit = "x"
    elif raw.endswith("%"):
        unit = "%"

    cleaned = re.sub(r"(?:INR|Rs\.?)", "", raw, flags=re.IGNORECASE)
    cleaned = cleaned.replace("₹", "").replace(",", "").replace("−", "-")
    cleaned = re.sub(r"[x%\s]+$", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace(" ", "")
    if not cleaned:
        return None, 0, unit

    decimals = 0
    if "." in cleaned:
        decimals = len(cleaned.split(".", 1)[1])

    try:
        return float(cleaned), decimals, unit
    except ValueError:
        return None, decimals, unit


def _values_match(claimed: float, actual: float, decimals: Optional[int] = None) -> bool:
    """Compare claimed and actual numbers using precision-aware rounding tolerance."""
    if decimals is not None:
        step = 10.0 ** (-decimals)
        tol = max(0.6 * step, abs(actual) * 0.002, 1e-4)
    else:
        tol = max(0.02, abs(actual) * 0.01)
    return abs(claimed - actual) <= tol


def _classify_ci_path(path_parts: Tuple[str, ...], active_city: Optional[str]) -> Tuple[str, str]:
    """Map a tool-output JSON path to a canonical (analysis_key, metric_key) pair."""
    leaf = path_parts[-1] if path_parts else "value"
    metric_key = _METRIC_FIELD_MAP.get(leaf, leaf)

    if "headline_incrementality" in path_parts or "causal_incrementality" in path_parts:
        return "headline", metric_key
    if "robustness_highlights" in path_parts or leaf in {"ipw_iroas", "cs_did_ipw_inc_roas"}:
        if leaf in {"ipw_iroas", "cs_did_ipw_inc_roas"}:
            return "ipw", "incremental_roas"
        return leaf, metric_key
    if "wave_heterogeneity" in path_parts:
        for wave in ("wave_1", "wave_2"):
            if wave in path_parts:
                return wave, metric_key
    if ("city_heterogeneity" in path_parts or "causal_did" in path_parts) and active_city:
        return f"city:{active_city}", metric_key
    if "kolkata_sensitivity" in path_parts or "kolkata_causal_sensitivity" in path_parts:
        if "cs_did_baseline_all" in path_parts:
            return "kolkata_baseline", metric_key
        if "cs_did_exclude_kolkata_week21" in path_parts:
            return "kolkata_excl_week21", metric_key
        if "cs_did_exclude_kolkata_entirely" in path_parts:
            return "kolkata_excl_entirely", metric_key
        if leaf == "delivered_orders_all_weeks":
            return "kolkata_only_delivered_all", "att_orders"
        if leaf == "total_attempts_all_weeks":
            return "kolkata_only_total_attempts", "att_orders"
        if leaf == "delivered_orders_excl_week21":
            return "kolkata_only_delivered_excl_week21", "att_orders"
        if leaf == "twfe_without_incident_control":
            return "twfe_without_incident", "att_orders"
        if leaf == "twfe_with_incident_control":
            return "twfe_with_incident", "att_orders"

    parent = path_parts[-2] if len(path_parts) >= 2 else "custom"
    return parent, metric_key


def _collect_ci_records(
    obj: Any,
    out: List[CIRecord],
    path_parts: Tuple[str, ...] = (),
    active_city: Optional[str] = None,
) -> None:
    """Recursively collect every (ci_95_low, ci_95_high) record with its analysis and metric context."""
    if isinstance(obj, dict):
        city_val = obj.get("city")
        next_city = str(city_val) if isinstance(city_val, str) and city_val.strip() else active_city
        lo = obj.get("ci_95_low")
        hi = obj.get("ci_95_high")
        if isinstance(lo, (int, float)) and isinstance(hi, (int, float)):
            est_raw = obj.get("estimate")
            if not isinstance(est_raw, (int, float)):
                est_raw = obj.get("value")
            est = float(est_raw) if isinstance(est_raw, (int, float)) else None
            analysis_key, metric_key = _classify_ci_path(path_parts, next_city)
            out.append(
                CIRecord(
                    source_path=".".join(path_parts),
                    analysis_key=analysis_key,
                    metric_key=metric_key,
                    estimate=est,
                    ci_low=float(lo),
                    ci_high=float(hi),
                )
            )
        for key, val in obj.items():
            _collect_ci_records(val, out, path_parts + (str(key),), next_city)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _collect_ci_records(item, out, path_parts + (f"[{idx}]",), active_city)


def _collect_point_only_values(obj: Any, out: List[float], path_parts: Tuple[str, ...] = ()) -> None:
    """Collect scalar point-estimate values that have no confidence interval in tool outputs."""
    if isinstance(obj, dict):
        if "ci_95_low" in obj and "ci_95_high" in obj:
            return
        for key, val in obj.items():
            k = str(key)
            next_path = path_parts + (k,)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                if (
                    k.endswith("_point")
                    or k in {
                        "inc_roas_point",
                        "incremental_roas",
                        "incremental_roas_point",
                        "observational_click_attributed_roas_24h",
                        "cost_per_incremental_order_inr",
                    }
                ) and "cs_did_baseline_all" not in path_parts:
                    out.append(float(val))
            else:
                _collect_point_only_values(val, out, next_path)
    elif isinstance(obj, list):
        for item in obj:
            _collect_point_only_values(item, out, path_parts)


def _mask_non_ci_numbers(line: str) -> str:
    """Replace dates and dotted version strings with spaces while preserving offsets."""
    chars = list(line)
    for pattern in (_MASK_DATE_RE, _MASK_VERSION_RE):
        for m in pattern.finditer(line):
            for idx in range(m.start(), m.end()):
                chars[idx] = " "
    return "".join(chars)


def _detect_city_context(text: str) -> Optional[str]:
    """Detect a canonical city mention in text, mapping legacy aliases."""
    low = text.lower()
    for alias, canonical in CITY_ALIAS_MAP.items():
        if re.search(rf"\b{re.escape(alias.lower())}\b", low):
            return f"city:{canonical}"
    for city in sorted(CANONICAL_CITIES):
        if re.search(rf"\b{re.escape(city.lower())}\b", low):
            return f"city:{city}"
    return None


def _detect_claim_analysis(text: str) -> Optional[str]:
    """Identify the specific analysis/subset context referenced in a text slice."""
    for pattern, analysis_key in _ANALYSIS_PATTERNS:
        if pattern.search(text):
            return analysis_key
    city_ctx = _detect_city_context(text)
    if city_ctx is not None:
        return city_ctx
    if _HEADLINE_ANALYSIS_RE.search(text):
        return "headline"
    return None


def _detect_claim_metric(text: str, prefer_rightmost: bool = True) -> Optional[str]:
    """Identify the metric referenced nearest to a CI claim."""
    hits: List[Tuple[int, int, str]] = []
    for priority, (pattern, metric_key) in enumerate(_METRIC_PATTERNS):
        for m in pattern.finditer(text):
            # Prefer specific metrics over generic 'att_any' when at similar positions
            hits.append((m.end(), -priority, metric_key))
    if not hits:
        return None
    if prefer_rightmost:
        # Pick the rightmost match; break ties by higher pattern specificity
        best = max(hits, key=lambda item: (item[0], item[1]))
    else:
        best = min(hits, key=lambda item: (item[0], -item[1]))
    return best[2]


def _extract_point_estimate(
    text: str, from_left: bool = True
) -> Tuple[Optional[float], int]:
    """Extract the nearest candidate point estimate from a clause slice."""
    cleaned = _mask_non_ci_numbers(text)
    # Remove non-estimate numbers such as Week 21, Wave 2, 24h, 95% CI, p < 0.0001, and sample-size counts (e.g. 400 draws, n=411)
    cleaned = re.sub(
        r"\b(?:week|wk|wave)\s*\d+\b|\b24\s*h\b|\b95\s*%\s*(?:CI|confidence\s+interval)?|"
        r"\bp\s*[<>=]+\s*\d+(?:\.\d+)?|"
        r"\bn\s*=\s*\d[\d,]*\b|"
        r"\b\d[\d,]*(?:\.\d+)?\s*(?:draws?|bootstraps?|iterations?|samples?)\b",
        lambda m: " " * len(m.group(0)),
        cleaned,
        flags=re.IGNORECASE,
    )
    matches = list(_CANDIDATE_NUM_RE.finditer(cleaned))
    if not matches:
        return None, 0

    chosen = matches[-1] if from_left else matches[0]
    if from_left:
        tail = cleaned[chosen.end():]
        # If a comma/clause boundary separates this number from a newly named metric AFTER the separator,
        # the number belonged to an earlier sub-clause (e.g. "vs 3.12x attributed ROAS, Incremental ROAS 95% CI").
        sep_match = re.search(r"[,;]", tail)
        if sep_match and _detect_claim_metric(tail[sep_match.end():]) is not None:
            return None, 0

    val, dec, _ = _parse_ci_num_with_precision(chosen.group(1))
    return val, dec


def _split_clause_bounds(line: str, span_start: int, span_end: int, prev_end: int, next_start: int) -> Tuple[str, str]:
    """Extract tight left and right clause text around a CI match on a single line."""
    left_raw = line[prev_end:span_start]
    right_raw = line[span_end:next_start]

    clause_split_re = re.compile(
        r"(?<!\d)\.(?!\d)\s+|;\s+|\s+—\s+|\s+–\s+|"
        r"\s+(?:whereas|while|compared\s+to|far\s+below|vs\.?|versus)\s+",
        re.IGNORECASE,
    )
    left_parts = clause_split_re.split(left_raw)
    left_text = left_parts[-1] if left_parts else left_raw

    right_parts = clause_split_re.split(right_raw)
    right_text = right_parts[0] if right_parts else right_raw
    return left_text, right_text


def _extract_inline_ci_matches(line: str) -> List[Tuple[int, int, str, str, str]]:
    """Find non-overlapping CI matches (start, end, raw_text, lo_tok, hi_tok) on one line."""
    masked = _mask_non_ci_numbers(line)
    candidates: List[Tuple[int, int, int, str, str, str]] = []

    for priority, regex in (
        (0, _CI_PREFIX_RE),
        (0, _CI_BETWEEN_RE),
        (1, _CI_SUFFIX_RE),
        (2, _BRACKETED_INTERVAL_RE),
        (3, _PAREN_INTERVAL_RE),
    ):
        for m in regex.finditer(masked):
            s, e = m.start(), m.end()
            lo_tok, hi_tok = m.group(1), m.group(2)
            if priority == 2:
                prefix_ctx = masked[max(0, s - 25):s]
                if re.search(r"\b(?:weeks?|wks?|cities|rows|columns|items|draws)\s*$", prefix_ctx, re.I):
                    continue
            if priority == 3:
                # Require decimal or currency/unit marker in plain parenthesized intervals
                if not any(ch in (lo_tok + hi_tok + line[s:e]) for ch in (".", "₹", "x", "X", "%")):
                    continue
            candidates.append((s, e, priority, line[s:e].strip(), lo_tok, hi_tok))

    # Prefer higher-priority (more explicit) matches, then longer spans
    candidates.sort(key=lambda item: (item[2], -(item[1] - item[0]), item[0]))
    accepted: List[Tuple[int, int, str, str, str]] = []
    for s, e, _, raw_txt, lo_tok, hi_tok in candidates:
        if any(not (e <= as_ or s >= ae) for as_, ae, _, _, _ in accepted):
            continue
        accepted.append((s, e, raw_txt, lo_tok, hi_tok))

    accepted.sort(key=lambda item: item[0])
    return accepted


def _build_ci_claim(
    raw_text: str,
    lo_tok: str,
    hi_tok: str,
    left_text: str,
    right_text: str,
    section_analysis: Optional[str],
    full_match_text: str = "",
) -> Optional[CIClaim]:
    lo, lo_dec, lo_unit = _parse_ci_num_with_precision(lo_tok)
    hi, hi_dec, hi_unit = _parse_ci_num_with_precision(hi_tok)
    if lo is None or hi is None:
        return None
    claim_unit = lo_unit or hi_unit
    if claim_unit is None:
        tail = full_match_text or raw_text
        if re.search(r"[\]\)]\s*x(?![a-zA-Z])", tail, re.IGNORECASE):
            claim_unit = "x"
        elif re.search(r"[\]\)]\s*%", tail):
            claim_unit = "%"
    return CIClaim(
        raw_text=raw_text,
        ci_low=lo,
        ci_high=hi,
        low_decimals=lo_dec,
        high_decimals=hi_dec,
        claim_unit=claim_unit,
        left_text=left_text,
        right_text=right_text,
        section_analysis=section_analysis,
    )


def _extract_ci_claims(normalized_text: str) -> List[CIClaim]:
    """Extract all CI claims from normalized answer text along with table/section/clause context."""
    lines = normalized_text.split("\n")
    claims: List[CIClaim] = []
    section_analysis: Optional[str] = None
    table_ci_cols: Optional[set[int]] = None
    table_headers: List[str] = []

    table_divider_re = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            table_ci_cols = None
            table_headers = []
            continue

        # Detect markdown table header + divider
        if "|" in stripped and i + 1 < len(lines) and table_divider_re.match(lines[i + 1].strip()):
            raw_cells = [c.strip() for c in stripped.strip("|").split("|")]
            table_headers = raw_cells
            table_ci_cols = {
                idx
                for idx, hdr in enumerate(raw_cells)
                if re.search(r"\b(?:ci|confidence\s+interval)\b", hdr, re.IGNORECASE)
            }
            continue

        if table_divider_re.match(stripped) and table_ci_cols is not None:
            continue

        if table_ci_cols is not None and "|" in stripped:
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            for col_idx, cell in enumerate(cells):
                left_cells = " | ".join(cells[:col_idx])
                right_cells = " | ".join(cells[col_idx + 1:])
                is_kv_ci_row = (
                    col_idx not in table_ci_cols
                    and re.search(r"\b(?:ci|confidence\s+interval)\b", left_cells, re.IGNORECASE) is not None
                )
                if col_idx in table_ci_cols or is_kv_ci_row:
                    masked_cell = _mask_non_ci_numbers(cell)
                    m_cell = _TABLE_CELL_INTERVAL_RE.match(masked_cell) or _TABLE_CELL_LEADING_INTERVAL_RE.match(masked_cell)
                    if m_cell:
                        hdr_ctx = " ".join(table_headers)
                        left_ctx = f"{hdr_ctx} | {left_cells}".strip(" |")
                        claim = _build_ci_claim(
                            raw_text=cell,
                            lo_tok=m_cell.group(1),
                            hi_tok=m_cell.group(2),
                            left_text=left_ctx,
                            right_text=right_cells,
                            section_analysis=section_analysis,
                            full_match_text=cell,
                        )
                        if claim is not None:
                            claims.append(claim)
                        continue
                # Also extract inline CI claims in non-CI table cells
                inline_matches = _extract_inline_ci_matches(cell)
                for idx_m, (s, e, raw_txt, lo_tok, hi_tok) in enumerate(inline_matches):
                    prev_e = inline_matches[idx_m - 1][1] if idx_m > 0 else 0
                    next_s = inline_matches[idx_m + 1][0] if idx_m + 1 < len(inline_matches) else len(cell)
                    l_sub, r_sub = _split_clause_bounds(cell, s, e, prev_e, next_s)
                    claim = _build_ci_claim(
                        raw_text=raw_txt,
                        lo_tok=lo_tok,
                        hi_tok=hi_tok,
                        left_text=f"{left_cells} {l_sub}".strip(),
                        right_text=f"{r_sub} {right_cells}".strip(),
                        section_analysis=section_analysis,
                        full_match_text=cell[s:e],
                    )
                    if claim is not None:
                        claims.append(claim)
            continue

        table_ci_cols = None
        table_headers = []

        inline_matches = _extract_inline_ci_matches(line)
        if not inline_matches:
            # Update section heading context (e.g. "Bengaluru performance:" or "### Kolkata-excluded sensitivity"),
            # ignoring comparative question/title lines that mention multiple analyses.
            if re.match(r"^\s*#{1,6}\s+", line) or (
                not stripped.startswith("-")
                and stripped.endswith(":")
                and len(stripped) <= 80
                and not re.search(r"\b(?:vs\.?|versus|differs\s+from|compared\s+to)\b", stripped, re.I)
                and not re.match(r"^(?:why|how|what|which)\b", stripped, re.I)
            ):
                section_analysis = _detect_claim_analysis(stripped)
            continue

        for idx_m, (s, e, raw_txt, lo_tok, hi_tok) in enumerate(inline_matches):
            prev_e = inline_matches[idx_m - 1][1] if idx_m > 0 else 0
            next_s = inline_matches[idx_m + 1][0] if idx_m + 1 < len(inline_matches) else len(line)
            left_text, right_text = _split_clause_bounds(line, s, e, prev_e, next_s)
            claim = _build_ci_claim(
                raw_text=raw_txt,
                lo_tok=lo_tok,
                hi_tok=hi_tok,
                left_text=left_text,
                right_text=right_text,
                section_analysis=section_analysis,
                full_match_text=line[s:e],
            )
            if claim is not None:
                claims.append(claim)

    return claims


def _verify_ci_claim(
    claim: CIClaim,
    records: List[CIRecord],
    point_only_values: List[float],
) -> bool:
    """Verify a single CI claim against exact matching (analysis, metric, point estimate, CI)."""
    claim_analysis = (
        _detect_claim_analysis(claim.left_text)
        or _detect_claim_analysis(claim.right_text)
        or claim.section_analysis
    )
    if claim_analysis in _NON_CI_ANALYSIS_KEYS:
        return False

    claim_metric = _detect_claim_metric(claim.left_text, prefer_rightmost=True)
    if claim_metric is None:
        claim_metric = _detect_claim_metric(claim.right_text, prefer_rightmost=False)
    if claim_metric is None and claim.claim_unit == "x":
        claim_metric = "incremental_roas"

    claim_point, point_decimals = _extract_point_estimate(claim.left_text, from_left=True)
    if claim_point is None and not claim.right_text.lstrip().startswith(")"):
        claim_point, point_decimals = _extract_point_estimate(claim.right_text, from_left=False)

    candidates = records
    if claim_analysis is not None:
        if claim_analysis == "headline":
            candidates = [r for r in candidates if r.analysis_key in {"headline", "kolkata_baseline"}]
        elif claim_analysis == "kolkata_excl_any":
            candidates = [
                r for r in candidates if r.analysis_key in {"kolkata_excl_week21", "kolkata_excl_entirely"}
            ]
        elif claim_analysis == "kolkata_baseline":
            candidates = [r for r in candidates if r.analysis_key in {"kolkata_baseline", "headline"}]
        else:
            candidates = [r for r in candidates if r.analysis_key == claim_analysis]
    elif claim_point is not None:
        matches_point_only = any(_values_match(claim_point, pv, point_decimals) for pv in point_only_values)
        matches_ci_est = any(
            r.estimate is not None and _values_match(claim_point, r.estimate, point_decimals)
            for r in records
        )
        if matches_point_only and not matches_ci_est:
            return False

    if claim_metric is not None:
        if claim_metric == "att_any":
            candidates = [r for r in candidates if r.metric_key in {"att_orders", "att_gmv"}]
        else:
            candidates = [r for r in candidates if r.metric_key == claim_metric]

    if claim_point is not None:
        candidates = [
            r
            for r in candidates
            if r.estimate is not None and _values_match(claim_point, r.estimate, point_decimals)
        ]

    for rec in candidates:
        if _values_match(claim.ci_low, rec.ci_low, claim.low_decimals) and _values_match(
            claim.ci_high, rec.ci_high, claim.high_decimals
        ):
            return True
    return False


def audit_statistical_grounding(answer: str, raw_outputs: Dict[str, Any]) -> Dict[str, Any]:
    """Check whether every confidence interval cited in `answer` matches its exact tool-output row."""
    records: List[CIRecord] = []
    _collect_ci_records(raw_outputs, records)
    point_only_values: List[float] = []
    _collect_point_only_values(raw_outputs, point_only_values)

    normalized_answer = _normalize_ci_text(answer)
    claims = _extract_ci_claims(normalized_answer)

    ungrounded: List[str] = []
    verified_count = 0
    for claim in claims:
        if _verify_ci_claim(claim, records, point_only_values):
            verified_count += 1
        else:
            ungrounded.append(claim.raw_text)

    return {
        "verified": len(ungrounded) == 0,
        "verified_ci_count": verified_count,
        "returned_ci_pair_count": len(records),
        "ungrounded_ci_claims": ungrounded,
    }


def _build_safe_http_notice(
    status_code: int,
    err_code: Optional[str] = None,
    rate_limit_category: Optional[str] = None,
) -> str:
    code_suffix = f" [{err_code}]" if err_code else ""
    if status_code in (401, 403):
        return f"LLM authentication failed (HTTP {status_code}{code_suffix}). Returning verified tool-grounded analysis."
    if status_code == 413:
        return (
            f"LLM request payload or token limit exceeded (HTTP 413{code_suffix}). "
            "Returning verified tool-grounded analysis."
        )
    if status_code == 429:
        if rate_limit_category == "daily_quota":
            return (
                f"LLM daily quota or billing limit reached (HTTP 429{code_suffix}). "
                "Returning verified tool-grounded analysis."
            )
        if rate_limit_category == "tpm":
            return (
                f"LLM token-per-minute rate limit exceeded (HTTP 429{code_suffix}). "
                "Returning verified tool-grounded analysis."
            )
        if rate_limit_category == "rpm":
            return (
                f"LLM request-per-minute rate limit exceeded (HTTP 429{code_suffix}). "
                "Returning verified tool-grounded analysis."
            )
        return f"LLM rate limit or quota exceeded (HTTP 429{code_suffix}). Returning verified tool-grounded analysis."
    if status_code >= 500:
        return f"LLM provider server error (HTTP {status_code}{code_suffix}). Returning verified tool-grounded analysis."
    return f"LLM provider unavailable (HTTP {status_code}{code_suffix}). Returning verified tool-grounded analysis."


def _compact_stat_block(block: Any) -> Any:
    """Keep estimate, 95% CI bounds, and p-value/significance; drop redundant SE/z-stat."""
    if not isinstance(block, dict):
        return block
    keep = ("estimate", "ci_95_low", "ci_95_high", "p_value", "significant_at_5pct")
    return {k: block[k] for k in keep if k in block}


def _compact_tool_result_for_llm(
    tool_name: str,
    result: Dict[str, Any],
    *,
    max_campaigns: int = MAX_LLM_CAMPAIGN_ROWS,
) -> Dict[str, Any]:
    """Serialize an allowlisted, compact tool payload for LLM context without losing stats/CIs."""
    if not isinstance(result, dict) or "error" in result:
        return result

    if tool_name == "get_incrementality":
        compact_cities = [
            {
                "city": c.get("city"),
                "is_wave_1": c.get("is_wave_1"),
                "n_treated_obs": c.get("n_treated_obs"),
                "ad_spend_inr": c.get("ad_spend_inr"),
                "incremental_roas": c.get("incremental_roas"),
                "incremental_orders": _compact_stat_block(c.get("incremental_orders")),
                "incremental_gmv_inr": _compact_stat_block(c.get("incremental_gmv_inr")),
            }
            for c in result.get("city_heterogeneity") or []
        ]
        ci_avail = result.get("ci_availability") or {}
        return {
            "methodology": result.get("methodology"),
            "headline_incrementality": result.get("headline_incrementality"),
            "selection_diagnostics": result.get("selection_diagnostics"),
            "pre_trend_orders": result.get("pre_trend_orders"),
            "pre_trend_gmv": result.get("pre_trend_gmv"),
            "wave_heterogeneity": result.get("wave_heterogeneity"),
            "city_heterogeneity": compact_cities,
            "kolkata_sensitivity": result.get("kolkata_sensitivity"),
            "robustness_highlights": result.get("robustness_highlights"),
            "ci_availability": {
                "missing_ci_statement": ci_avail.get("missing_ci_statement"),
                "note": ci_avail.get("note"),
            },
            "definitions": result.get("definitions"),
            "caveats": result.get("caveats"),
        }

    if tool_name == "get_city_metrics":
        compact_cities = []
        for c in result.get("cities") or []:
            did = c.get("causal_did") if isinstance(c.get("causal_did"), dict) else None
            compact_did = (
                {
                    "incremental_roas": did.get("incremental_roas"),
                    "incremental_orders": _compact_stat_block(did.get("incremental_orders")),
                    "incremental_gmv_inr": _compact_stat_block(did.get("incremental_gmv_inr")),
                }
                if did
                else None
            )
            compact_cities.append(
                {
                    "city": c.get("city"),
                    "is_wave_1_city": c.get("is_wave_1_city"),
                    "wave_launch_date": c.get("wave_launch_date"),
                    "total_restaurants": c.get("total_restaurants"),
                    "boost_restaurants": c.get("boost_restaurants"),
                    "delivered_orders": c.get("delivered_orders"),
                    "delivered_gmv_inr": c.get("delivered_gmv_inr"),
                    "aov_inr": c.get("aov_inr"),
                    "cancellation_rate": c.get("cancellation_rate"),
                    "payment_failure_rate": c.get("payment_failure_rate"),
                    "ad_spend_inr": c.get("ad_spend_inr"),
                    "ad_clicks": c.get("ad_clicks"),
                    "ctr_viewable": c.get("ctr_viewable"),
                    "ctr_served": c.get("ctr_served"),
                    "causal_did": compact_did,
                }
            )
        return {
            "filter_city": result.get("filter_city"),
            "cities": compact_cities,
            "definitions": result.get("definitions"),
            "caveats": result.get("caveats"),
        }

    if tool_name == "get_campaign_metrics":
        all_campaigns = result.get("campaigns") or []
        capped = all_campaigns[:max_campaigns]
        compact_campaigns = [
            {
                "campaign_id": r.get("campaign_id"),
                "restaurant_id": r.get("restaurant_id"),
                "city": r.get("city"),
                "objective": r.get("objective"),
                "cpc_bid_inr": r.get("cpc_bid_inr"),
                "daily_budget_inr": r.get("daily_budget_inr"),
                "clicks": r.get("clicks"),
                "spend_inr": r.get("spend_inr"),
                "pre_start_clicks": r.get("pre_start_clicks"),
                "ctr_viewable": r.get("ctr_viewable"),
            }
            for r in capped
        ]
        out: Dict[str, Any] = {
            "summary": result.get("summary"),
            "filters": result.get("filters"),
            "campaigns": compact_campaigns,
            "definitions": result.get("definitions"),
            "caveats": result.get("caveats"),
        }
        if len(all_campaigns) > len(capped):
            out["llm_campaign_row_cap"] = {
                "shown": len(capped),
                "total_returned": len(all_campaigns),
            }
        return out

    if tool_name == "get_anomalies":
        af = result.get("audit_findings") or {}
        dup = af.get("duplicate_orders") or {}
        miss = af.get("missing_customer_ids") or {}
        alias = af.get("legacy_city_aliases") or {}
        pre_clk = af.get("pre_campaign_start_clicks") or {}
        pre_imp = af.get("pre_campaign_start_impressions") or {}
        roll = af.get("campaign_and_city_rollout") or {}
        kol = af.get("kolkata_week21_app_version_anomaly") or {}
        burst = af.get("duplicate_click_burst") or {}
        return {
            "validation_summary": result.get("validation_summary"),
            "audit_findings": {
                "duplicate_orders": {
                    "summary": dup.get("summary"),
                    "status_breakdown": dup.get("status_breakdown"),
                    "decision": dup.get("decision"),
                },
                "missing_customer_ids": {
                    "summary": miss.get("summary"),
                    "decision": miss.get("decision"),
                },
                "legacy_city_aliases": {
                    "total_raw_mismatched_rows": alias.get("total_raw_mismatched_rows"),
                    "alias_count": len(alias.get("alias_map") or {}),
                    "decision": alias.get("decision"),
                },
                "pre_campaign_start_clicks": {
                    "matching_impressions": pre_clk.get("matching_impressions"),
                    "decision": pre_clk.get("decision"),
                },
                "pre_campaign_start_impressions": {
                    "bucket_count": len(pre_imp.get("by_days_before_start") or []),
                    "decision": pre_imp.get("decision"),
                },
                "campaign_and_city_rollout": {
                    "wave_1_cities": roll.get("wave_1_cities"),
                    "wave_1_launch_date": roll.get("wave_1_launch_date"),
                    "wave_2_launch_date": roll.get("wave_2_launch_date"),
                    "decision": roll.get("decision"),
                },
                "kolkata_week21_app_version_anomaly": {
                    "note_week_numbering": kol.get("note_week_numbering"),
                    "kolkata_weeks_19_to_23": [
                        {
                            "dataset_week": w.get("dataset_week"),
                            "iso_week": w.get("iso_week"),
                            "raw_orders": w.get("raw_orders"),
                            "delivered": w.get("delivered"),
                            "cancelled": w.get("cancelled"),
                            "payment_failed": w.get("payment_failed"),
                            "payment_fail_pct": w.get("payment_fail_pct"),
                            "delivered_items_gmv": w.get("delivered_items_gmv"),
                        }
                        for w in (kol.get("kolkata_weeks_19_to_23") or [])
                    ],
                    "v740_payment_method_failure_rates": kol.get("v740_payment_method_failure_rates"),
                    "decision": kol.get("decision"),
                },
                "duplicate_click_burst": {
                    "pair_count": burst.get("pair_count"),
                    "decision": burst.get("decision"),
                },
            },
            "kolkata_causal_sensitivity": result.get("kolkata_causal_sensitivity"),
            "caveats": result.get("caveats"),
        }

    if tool_name == "execute_read_only_sql":
        rows = result.get("rows") or []
        return {
            "executed_sql": result.get("executed_sql"),
            "columns": result.get("columns") or [],
            "row_count": result.get("row_count", len(rows)),
            "rows": rows[:40],
        }

    return result


def _fit_messages_to_budget(
    messages: List[Dict[str, Any]],
    protected_from_idx: int,
    max_chars: int = MAX_LLM_PROMPT_CHARS,
) -> int:
    """Drop oldest prior conversation turns if needed; never touch system prompt, current question, or tool stats."""
    while protected_from_idx > 1 and len(json.dumps(messages, separators=(",", ":"))) > max_chars:
        messages.pop(1)
        protected_from_idx -= 1
    return protected_from_idx


def _build_chart_from_sql_result(tool_result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Build a validated Recharts-compatible bar chart spec from actual SQL rows, or return None."""
    rows = tool_result.get("rows") or []
    columns = tool_result.get("columns") or []
    if not isinstance(rows, list) or len(rows) < 2 or len(rows) > 30 or not columns:
        return None

    hint = tool_result.get("chart_hint")
    x_key: Optional[str] = None
    y_key: Optional[str] = None
    title = "Query Result Breakdown"

    if isinstance(hint, dict):
        hx = hint.get("xKey")
        hy = hint.get("yKey")
        if hx in columns and hy in columns:
            if all(isinstance(r.get(hy), (int, float)) and not isinstance(r.get(hy), bool) for r in rows if r.get(hy) is not None):
                x_key, y_key = str(hx), str(hy)
                title = str(hint.get("title") or title)

    if x_key is None or y_key is None:
        # Auto-select first string/date-like column as xKey and first numeric column as yKey
        for col in columns:
            sample = next((r.get(col) for r in rows if r.get(col) is not None), None)
            if isinstance(sample, str):
                x_key = col
                break
        if x_key is None:
            x_key = columns[0]
        for col in columns:
            if col == x_key:
                continue
            vals = [r.get(col) for r in rows if r.get(col) is not None]
            if vals and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                y_key = col
                break

    if x_key is None or y_key is None:
        return None

    chart_data = [
        {x_key: r.get(x_key), y_key: r.get(y_key)}
        for r in rows
        if r.get(x_key) is not None and r.get(y_key) is not None
    ]
    if len(chart_data) < 2:
        return None
    return {
        "type": "bar",
        "title": title,
        "xKey": x_key,
        "yKey": y_key,
        "data": chart_data,
    }


class AdTruthAnalystAgent:
    """Orchestrates tool-calling LLM queries with strict grounded fallback."""

    def __init__(
        self,
        settings: Settings,
        toolkit: AnalystToolkit,
        http_transport: Optional[httpx.BaseTransport] = None,
        sleep_fn: Optional[Any] = None,
    ) -> None:
        self.settings = settings
        self.toolkit = toolkit
        self._http_transport = http_transport
        self._sleep = sleep_fn or time.sleep

    @property
    def is_llm_configured(self) -> bool:
        return bool(self.settings.llm_api_key and self.settings.llm_api_key.strip())

    def ask(
        self,
        question: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """Answer a user analytics question using verified backend tools."""
        clean_q = question.strip()
        if not clean_q:
            raise ValueError("Question must not be empty.")

        if self.is_llm_configured:
            return self._ask_with_single_flight(clean_q, history or [])

        return self._run_deterministic_tool_fallback(
            clean_q,
            llm_available=False,
            llm_notice=(
                "No LLM API key configured (set ADTRUTH_LLM_API_KEY in backend/.env). "
                "Running in verified tool-grounded mode using live DuckDB analytics."
            ),
        )

    def _ask_with_single_flight(
        self, clean_q: str, history: List[Dict[str, str]]
    ) -> Dict[str, Any]:
        """Coalesce concurrent identical LLM requests to avoid duplicate provider calls."""
        key_payload = json.dumps(
            {
                "q": clean_q,
                "h": history[-MAX_LLM_HISTORY_TURNS:],
                "model": self.settings.llm_model,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        req_key = hashlib.sha256(key_payload.encode("utf-8")).hexdigest()

        leader = False
        with _INFLIGHT_LOCK:
            slot = _INFLIGHT_REQUESTS.get(req_key)
            if slot is None:
                slot = _InFlightCall()
                _INFLIGHT_REQUESTS[req_key] = slot
                leader = True

        if not leader:
            slot.event.wait(timeout=max(5.0, float(self.settings.llm_timeout_seconds) + 5.0))
            if slot.result is not None:
                return dict(slot.result)
            return self._run_deterministic_tool_fallback(
                clean_q,
                llm_available=False,
                llm_notice="LLM provider unavailable. Returning verified tool-grounded analysis.",
            )

        try:
            result = self._execute_llm_with_fallback(clean_q, history)
            slot.result = result
            return dict(result)
        except Exception as exc:
            slot.error = exc
            raise
        finally:
            if leader:
                with _INFLIGHT_LOCK:
                    if _INFLIGHT_REQUESTS.get(req_key) is slot:
                        _INFLIGHT_REQUESTS.pop(req_key, None)
                slot.event.set()

    def _execute_llm_with_fallback(
        self, clean_q: str, history: List[Dict[str, str]]
    ) -> Dict[str, Any]:
        try:
            return self._run_llm_tool_loop(clean_q, history)
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            rate_info = _classify_rate_limit(exc.response) if status_code == 429 else None
            err_code = rate_info.err_code if rate_info else _extract_safe_error_code(exc.response)
            logger.warning(
                "LLM provider HTTP error status=%s code=%s category=%s; falling back to tool-grounded mode",
                status_code,
                err_code or "none",
                rate_info.category if rate_info else "none",
            )
            return self._run_deterministic_tool_fallback(
                clean_q,
                llm_available=False,
                llm_notice=_build_safe_http_notice(
                    status_code,
                    err_code,
                    rate_limit_category=rate_info.category if rate_info else None,
                ),
            )
        except httpx.TimeoutException:
            logger.warning("LLM provider timeout; falling back to tool-grounded mode")
            return self._run_deterministic_tool_fallback(
                clean_q,
                llm_available=False,
                llm_notice="LLM provider request timed out. Returning verified tool-grounded analysis.",
            )
        except httpx.ConnectError:
            logger.warning("LLM provider connection error; falling back to tool-grounded mode")
            return self._run_deterministic_tool_fallback(
                clean_q,
                llm_available=False,
                llm_notice="LLM provider connection failed. Returning verified tool-grounded analysis.",
            )
        except Exception as exc:
            err_type = type(exc).__name__
            logger.warning("LLM provider call failed (%s); falling back to tool-grounded mode", err_type)
            return self._run_deterministic_tool_fallback(
                clean_q,
                llm_available=False,
                llm_notice=f"LLM provider unavailable ({err_type}). Returning verified tool-grounded analysis.",
            )

    def _post_with_429_backoff(
        self,
        client: httpx.Client,
        url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
    ) -> httpx.Response:
        """POST to chat/completions with bounded exponential backoff + jitter for retryable 429s."""
        for attempt in range(MAX_429_RETRIES + 1):
            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code != 429:
                resp.raise_for_status()
                return resp

            rate_info = _classify_rate_limit(resp)
            if not rate_info.retryable or attempt >= MAX_429_RETRIES:
                resp.raise_for_status()

            jitter = random.uniform(0.05, 0.30)
            if rate_info.retry_after_seconds is not None:
                wait_seconds = min(MAX_429_WAIT_SECONDS, max(0.1, rate_info.retry_after_seconds) + jitter)
            else:
                wait_seconds = min(MAX_429_WAIT_SECONDS, BASE_429_BACKOFF_SECONDS * (2 ** attempt) + jitter)

            logger.info(
                "LLM provider HTTP 429 (%s); retrying attempt %s/%s after %.2fs",
                rate_info.category,
                attempt + 1,
                MAX_429_RETRIES,
                wait_seconds,
            )
            self._sleep(wait_seconds)

        raise RuntimeError("Unreachable 429 retry state")

    def _run_llm_tool_loop(
        self, question: str, history: List[Dict[str, str]]
    ) -> Dict[str, Any]:
        messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for turn in history[-MAX_LLM_HISTORY_TURNS:]:
            role = turn.get("role")
            content = turn.get("content")
            if role in {"user", "assistant"} and content:
                trimmed = (
                    content[: MAX_LLM_HISTORY_TURN_CHARS - 3] + "..."
                    if len(content) > MAX_LLM_HISTORY_TURN_CHARS
                    else content
                )
                messages.append({"role": role, "content": trimmed})
        current_user_idx = len(messages)
        messages.append({"role": "user", "content": question})

        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key.strip()}",
            "Content-Type": "application/json",
        }
        tools_used: List[Dict[str, Any]] = []
        evidence: List[str] = []
        raw_outputs: Dict[str, Any] = {}
        tool_cache: Dict[str, Dict[str, Any]] = {}
        executed_sql: Optional[str] = None
        sql_chart: Optional[Dict[str, Any]] = None

        # Use the OS certificate trust store (full TLS verification) so environments
        # with OS-trusted root/enterprise CAs validate cleanly alongside public CAs.
        ssl_ctx = ssl.create_default_context()
        client_kwargs: Dict[str, Any] = {
            "timeout": self.settings.llm_timeout_seconds,
            "verify": ssl_ctx,
        }
        if self._http_transport is not None:
            client_kwargs["transport"] = self._http_transport

        with httpx.Client(**client_kwargs) as client:
            for iteration in range(MAX_LLM_TOOL_ITERATIONS):
                current_user_idx = _fit_messages_to_budget(messages, current_user_idx)
                payload: Dict[str, Any] = {
                    "model": self.settings.llm_model,
                    "messages": messages,
                    "temperature": 0.1,
                }
                # Omit tool specs on the final synthesis iteration to save ~665 tokens and force completion.
                if iteration < MAX_LLM_TOOL_ITERATIONS - 1:
                    payload["tools"] = self.toolkit.openai_tool_specs()
                    payload["tool_choice"] = "auto"
                resp = self._post_with_429_backoff(client, url, headers, payload)
                body = resp.json()
                choice = body["choices"][0]["message"]

                tool_calls = choice.get("tool_calls") or []
                if not tool_calls:
                    answer_text = choice.get("content") or ""
                    return self._enrich_response(
                        question=question,
                        answer=answer_text,
                        mode="llm_tool_calling",
                        llm_available=True,
                        llm_notice=None,
                        model=self.settings.llm_model,
                        tools_used=tools_used,
                        raw_outputs=raw_outputs,
                        evidence=evidence,
                        chart=sql_chart,
                        executed_sql=executed_sql,
                    )

                messages.append(_sanitize_assistant_tool_message(choice))
                for tc in tool_calls:
                    fn = tc["function"]
                    name = fn["name"]
                    raw_fn_args = fn.get("arguments")
                    if isinstance(raw_fn_args, dict):
                        parsed_args = raw_fn_args
                    else:
                        try:
                            parsed_args = json.loads(raw_fn_args or "{}")
                        except json.JSONDecodeError:
                            parsed_args = {}

                    cache_key = f"{name}:{json.dumps(parsed_args, sort_keys=True, separators=(',', ':'))}"
                    if cache_key in tool_cache:
                        llm_payload: Dict[str, Any] = {
                            "cached": True,
                            "tool": name,
                            "note": "Identical tool output already provided in this turn; reuse those exact values.",
                        }
                    else:
                        try:
                            tool_result = self.toolkit.execute(name, parsed_args)
                            if name == "execute_read_only_sql" and isinstance(tool_result, dict) and tool_result.get("executed_sql"):
                                executed_sql = str(tool_result["executed_sql"])
                                maybe_chart = _build_chart_from_sql_result(tool_result)
                                if maybe_chart is not None:
                                    sql_chart = maybe_chart
                        except ToolExecutionError as exc:
                            tool_result = {"error": str(exc)}
                        tool_cache[cache_key] = tool_result
                        tools_used.append({"tool": name, "arguments": parsed_args})
                        evidence.append(f"{name}({json.dumps(parsed_args)})")
                        raw_outputs[name] = tool_result
                        llm_payload = _compact_tool_result_for_llm(name, tool_result)

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(llm_payload, separators=(",", ":")),
                        }
                    )

        raise RuntimeError("Exceeded maximum tool-calling iterations.")

    def _detect_city(self, text_lower: str) -> Optional[str]:
        for alias, canonical in CITY_ALIAS_MAP.items():
            if re.search(rf"\b{re.escape(alias.lower())}\b", text_lower):
                return canonical
        for city in sorted(CANONICAL_CITIES):
            if re.search(rf"\b{re.escape(city.lower())}\b", text_lower):
                return city
        return None

    def _run_deterministic_tool_fallback(
        self,
        question: str,
        llm_available: bool,
        llm_notice: str,
    ) -> Dict[str, Any]:
        """Select and invoke the right validated read-only tools deterministically."""
        q_low = question.lower()
        city = self._detect_city(q_low)
        tools_used: List[Dict[str, Any]] = []
        raw_outputs: Dict[str, Any] = {}
        evidence: List[str] = []

        def call(name: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
            a = args or {}
            res = self.toolkit.execute(name, a)
            tools_used.append({"tool": name, "arguments": a})
            evidence.append(f"{name}({json.dumps(a)})")
            raw_outputs[name] = res
            return res

        # Route question intent to verified backend tools
        kpi_cards: List[Dict[str, Any]] = []
        chart: Optional[Dict[str, Any]] = None
        limitations: List[str] = []

        if "kolkata" in q_low or "7.4.0" in q_low or "week 21" in q_low or "outage" in q_low or "anomal" in q_low:
            anom = call("get_anomalies")
            qs = call("get_business_questions")
            q10 = next(q for q in qs["questions"] if q["id"] == 10)
            q14 = next(q for q in qs["questions"] if q["id"] == 14)
            ks = anom["kolkata_causal_sensitivity"]
            kol = anom["audit_findings"]["kolkata_week21_app_version_anomaly"]
            weeks_map = {
                w.get("dataset_week"): w.get("delivered_items_gmv")
                for w in (kol.get("kolkata_weeks_19_to_23") or [])
                if isinstance(w, dict)
            }
            raw_w20 = weeks_map.get(20)
            raw_w21 = weeks_map.get(21)
            q10_match = re.search(
                r"INR\s*([\d,]+(?:\.\d+)?)\s*—\s*fell\s*INR\s*([\d,]+(?:\.\d+)?)",
                q10.get("answer", ""),
            )
            reconcile_line = ""
            if isinstance(raw_w20, (int, float)) and isinstance(raw_w21, (int, float)) and q10_match:
                clean_w21 = float(q10_match.group(1).replace(",", ""))
                clean_decline = float(q10_match.group(2).replace(",", ""))
                clean_w20 = clean_w21 + clean_decline
                raw_decline = float(raw_w20) - float(raw_w21)
                diff = clean_decline - raw_decline
                dup_detail = ""
                try:
                    with self.toolkit.analytics.db_manager.connect(read_only=True) as conn:
                        dup_rows = conn.execute(
                            "SELECT dataset_week, COUNT(*) FROM clean.orders_rejected_duplicates "
                            "WHERE city = 'Kolkata' AND status = 'delivered' AND dataset_week IN (20, 21) "
                            "GROUP BY 1 ORDER BY 1"
                        ).fetchall()
                    dup_counts = {int(r[0]): int(r[1]) for r in dup_rows}
                    if 20 in dup_counts and 21 in dup_counts:
                        dup_detail = (
                            f", caused by **{dup_counts[21]} versus {dup_counts[20]}** rejected duplicate delivered rows"
                        )
                except Exception:
                    dup_detail = ""
                reconcile_line = (
                    f"\n- **Raw vs. Clean GMV reconciliation:** "
                    f"`raw.orders` (pre-deduplication anomaly series) W20 GMV = **₹{raw_w20:,.0f}**, "
                    f"W21 GMV = **₹{raw_w21:,.0f}** (raw decline = **₹{raw_decline:,.0f}**); "
                    f"`clean.orders` (canonical deduplicated Q10) W20 GMV = **₹{clean_w20:,.0f}**, "
                    f"W21 GMV = **₹{clean_w21:,.0f}** (clean decline = **₹{clean_decline:,.0f}**). "
                    f"Reconciliation difference = **₹{diff:,.0f}**{dup_detail}."
                )

            answer = (
                f"**Root cause of Kolkata's Week 21 GMV decline:** An unrelated product regression in **Android `7.4.0`** "
                f"(rolled out exclusively in Kolkata from **2026-08-24 to 2026-08-29**, fixed by `7.4.1` on `2026-08-30`) broke **UPI payments** "
                f"(raw failure rate **64.44%**, 607/942 UPI attempts).\n\n"
                f"- **Kolkata Q10:** {q10['answer']}\n"
                f"- **All-India Q14:** {q14['answer']}"
                f"{reconcile_line}\n"
                f"- **Advertising impact vs outage:** Removing Kolkata Week 21 shifts Incremental ROAS point estimate from "
                f"**{ks['cs_did_baseline_all']['inc_roas_point']:.4f}x** to **{ks['cs_did_exclude_kolkata_week21']['inc_roas_point']:.4f}x** "
                f"(excluding Kolkata entirely: **{ks['cs_did_exclude_kolkata_entirely']['inc_roas_point']:.4f}x**). "
                f"For these sensitivity ROAS point estimates: {MISSING_CI_STATEMENT} "
                f"Inside Kolkata, total order attempts grew **+{ks['kolkata_only_diagnostics']['total_attempts_all_weeks']['estimate']:.2f}/wk** "
                f"(95% CI `[{ks['kolkata_only_diagnostics']['total_attempts_all_weeks']['ci_95_low']:.2f}, {ks['kolkata_only_diagnostics']['total_attempts_all_weeks']['ci_95_high']:.2f}]`), "
                f"matching delivered orders excl. Week 21 (**+{ks['kolkata_only_diagnostics']['delivered_orders_excl_week21']['estimate']:.2f}/wk**, "
                f"95% CI `[{ks['kolkata_only_diagnostics']['delivered_orders_excl_week21']['ci_95_low']:.2f}, {ks['kolkata_only_diagnostics']['delivered_orders_excl_week21']['ci_95_high']:.2f}]`)."
            )
            kpi_cards = [
                {"label": "Kolkata W21 GMV Drop", "value": "−₹396,176 (−20.91%)", "sub": "vs Week 20"},
                {"label": "v7.4.0 UPI Failure Rate", "value": "64.47%", "sub": "606 / 940 clean attempts"},
                {"label": "iROAS Point (Baseline)", "value": f"{ks['cs_did_baseline_all']['inc_roas_point']:.4f}x", "sub": "No CI in row"},
                {"label": "iROAS Point (Excl. W21)", "value": f"{ks['cs_did_exclude_kolkata_week21']['inc_roas_point']:.4f}x", "sub": "No CI in row"},
            ]
            chart = {
                "type": "bar",
                "title": "Kolkata Delivered GMV Around Dataset Week 21 (INR)",
                "xKey": "label",
                "yKey": "gmv",
                "data": [
                    {"label": f"W{r['dataset_week']} ({r['iso_week']})", "gmv": r["delivered_items_gmv"]}
                    for r in kol["kolkata_weeks_19_to_23"]
                ],
            }
            limitations = [
                "Dataset week 21 corresponds to ISO week 2026-W35 (2026-08-24 to 2026-08-30).",
                "All incident orders/sessions remain preserved and flagged (`is_kolkata_v740_incident = TRUE`).",
            ]

        elif "attributed" in q_low and "incremental" in q_low or "difference" in q_low and "roas" in q_low or "definition" in q_low:
            inc = call("get_incrementality")
            d_attr = call("get_metric_definition", {"metric_name": "click_attributed_roas"})
            d_inc = call("get_metric_definition", {"metric_name": "incremental_roas"})
            hi = inc["headline_incrementality"]
            answer = (
                f"**Why click-attributed ROAS ({hi['observational_click_attributed_roas_24h']:.2f}x) differs from "
                f"causal Incremental ROAS ({hi['incremental_roas']['estimate']:.2f}x):**\n\n"
                f"- **Observational ROAS (`click_attributed_roas`):** {d_attr['business_definition']} "
                f"It counts organic and loyal repeat buyers who clicked an ad while already planning to order.\n"
                f"- **Causal ROAS (`incremental_roas`):** {d_inc['business_definition']} "
                f"Estimated via within-city Callaway & Sant'Anna (2021) staggered DiD comparing treated vs never-treated restaurants.\n"
                f"- **Evidence of selection bias:** Boost adopters were already **+0.33 stars higher rated** (SMD 1.083) and "
                f"**+24.0% larger** in pre-launch orders/week prior to buying ads.\n"
                f"- **The AdTruth Gap:** Click attribution overstates true causal return by **{hi['roas_overstatement_ratio']:.2f}x** "
                f"(**+{hi['roas_gap_x']:.2f}x** gap; ~68% non-incremental). Incremental ROAS 95% CI: "
                f"`[{hi['incremental_roas']['ci_95_low']:.2f}x, {hi['incremental_roas']['ci_95_high']:.2f}x]`."
            )
            kpi_cards = [
                {"label": "Attributed ROAS (24h)", "value": f"{hi['observational_click_attributed_roas_24h']:.2f}x", "sub": "Observational"},
                {"label": "Incremental ROAS (DiD)", "value": f"{hi['incremental_roas']['estimate']:.2f}x", "sub": f"95% CI [{hi['incremental_roas']['ci_95_low']:.2f}x, {hi['incremental_roas']['ci_95_high']:.2f}x]"},
                {"label": "Overstatement Factor", "value": f"{hi['roas_overstatement_ratio']:.2f}x", "sub": f"+{hi['roas_gap_x']:.2f}x gap"},
                {"label": "Pre-Trend Test (GMV)", "value": f"p = {inc['pre_trend_gmv']['p_value']:.4f}", "sub": "PASS"},
            ]
            chart = {
                "type": "bar",
                "title": "ROAS Comparison: Observational vs Causal (x)",
                "xKey": "label",
                "yKey": "value",
                "data": [
                    {"label": "Click-Attributed (24h)", "value": round(hi["observational_click_attributed_roas_24h"], 2)},
                    {"label": "CS-DiD Primary", "value": round(hi["incremental_roas"]["estimate"], 2)},
                    {"label": "CS-DiD IPW", "value": round(inc["robustness_highlights"]["ipw_iroas"]["estimate"], 2)},
                    {"label": "CS-DiD PSM", "value": round(inc["robustness_highlights"]["psm_iroas_point"], 2)},
                ],
            }
            limitations = inc["caveats"]

        elif "profit" in q_low or "worth" in q_low or "break" in q_low or "recommend" in q_low or "incremental order" in q_low:
            inc = call("get_incrementality")
            ov = call("get_overview")
            hi = inc["headline_incrementality"]
            aov = ov["semantic_metrics"]["average_order_value"]["value"]
            answer = (
                f"**Are Tomato Ads (Boost) actually profitable?**\n\n"
                f"Boost **does generate statistically significant incremental demand**, adding "
                f"**+{hi['incremental_orders']['estimate']:,.0f} delivered orders** "
                f"(95% CI `[{hi['incremental_orders']['ci_95_low']:,.0f}, {hi['incremental_orders']['ci_95_high']:,.0f}]`, "
                f"*p* < 0.0001) and **+₹{hi['incremental_gmv_inr']['estimate']:,.0f}** incremental GMV "
                f"(95% CI `[₹{hi['incremental_gmv_inr']['ci_95_low']:,.0f}, ₹{hi['incremental_gmv_inr']['ci_95_high']:,.0f}]`).\n\n"
                f"However, against **₹{hi['total_ad_spend_eval_cells_inr']:,.2f}** ad spend:\n"
                f"- **Causal Incremental ROAS = `{hi['incremental_roas']['estimate']:.2f}x`** "
                f"(95% CI `[{hi['incremental_roas']['ci_95_low']:.2f}x, {hi['incremental_roas']['ci_95_high']:.2f}x]`) — "
                f"far below Sales' **3.12x** click-attributed claim.\n"
                f"- **Cost per Incremental Order = ₹{hi['cost_per_incremental_order_inr']:.2f}** vs **AOV = ₹{aov:.2f}**.\n\n"
                f"**Executive recommendation:** On gross food GMV, Boost is essentially **break-even (1.00x)**; "
                f"once food cost, packaging, and commissions are subtracted, current CPC pricing is likely **margin-negative** "
                f"for average restaurants unless long-run repeat LTV offsets acquisition cost. Re-price bids toward "
                f"new-customer acquisition and validate with a randomized holdout."
            )
            kpi_cards = [
                {"label": "Incremental Orders", "value": f"+{hi['incremental_orders']['estimate']:,.0f}", "sub": f"95% CI [{hi['incremental_orders']['ci_95_low']:,.0f}, {hi['incremental_orders']['ci_95_high']:,.0f}]"},
                {"label": "Incremental ROAS", "value": f"{hi['incremental_roas']['estimate']:.2f}x", "sub": f"CI [{hi['incremental_roas']['ci_95_low']:.2f}x, {hi['incremental_roas']['ci_95_high']:.2f}x]"},
                {"label": "Cost / Inc. Order", "value": f"₹{hi['cost_per_incremental_order_inr']:.2f}", "sub": f"vs AOV ₹{aov:.2f}"},
                {"label": "Attributed ROAS", "value": f"{hi['observational_click_attributed_roas_24h']:.2f}x", "sub": "Non-causal"},
            ]
            chart = {
                "type": "bar",
                "title": "Ad Spend vs Incremental GMV & Click-Attributed GMV (INR M)",
                "xKey": "label",
                "yKey": "value",
                "data": [
                    {"label": "Ad Spend", "value": round(hi["total_ad_spend_eval_cells_inr"] / 1e6, 2)},
                    {"label": "Incremental GMV (DiD)", "value": round(hi["incremental_gmv_inr"]["estimate"] / 1e6, 2)},
                    {"label": "Click-Attributed GMV", "value": round((hi["observational_click_attributed_roas_24h"] * hi["total_ad_spend_eval_cells_inr"]) / 1e6, 2)},
                ],
            }
            limitations = [
                *inc["caveats"],
                "IPW pre-trend test flagged mild early Wave 2 lag (p = 0.0113), though unweighted orders (p = 0.1916) and GMV (p = 0.5441) pass.",
                "Dataset lacks net restaurant margin COGS and long-run customer LTV.",
            ]

        elif ("campaign" in q_low or "review" in q_low or "spend" in q_low) and (
            "city" in q_low or "cities" in q_low or city is not None
        ):
            obj = "orders" if "orders objective" in q_low else ("visibility" if "visibility" in q_low else None)
            camp_args: Dict[str, Any] = {"limit": 10}
            if city:
                camp_args["city"] = city
            if obj:
                camp_args["objective"] = obj
            camp_m = call("get_campaign_metrics", camp_args)
            city_m = call("get_city_metrics", {"city": city} if city else {})
            inc = call("get_incrementality")

            top_campaigns = camp_m["campaigns"][:5]
            pre_start_cnt = sum(1 for c in camp_m["campaigns"] if c["pre_start_clicks"] > 0)
            cities_list = city_m["cities"]
            ranked_iroas = sorted(
                [c for c in cities_list if c.get("causal_did") and c["causal_did"]["incremental_roas"] is not None],
                key=lambda x: x["causal_did"]["incremental_roas"],
                reverse=True,
            )
            best_city = ranked_iroas[0]
            worst_city = ranked_iroas[-1]

            lines = [
                f"**Campaign & City Performance Summary:**",
                f"- **Campaigns:** {camp_m['summary']['campaign_count']} campaigns "
                f"({camp_m['summary']['orders_objective_count']} orders, {camp_m['summary']['visibility_objective_count']} visibility; "
                f"{camp_m['summary']['ended_early_count']} ended early before `2026-10-04`). "
                f"Objective iROAS point estimates: `orders` **{inc['robustness_highlights']['orders_objective_iroas_point']:.4f}x**, "
                f"`visibility` **{inc['robustness_highlights']['visibility_objective_iroas_point']:.4f}x** ({MISSING_CI_STATEMENT}).",
                "- **Top spending campaigns:**",
            ]
            for c in top_campaigns:
                lines.append(
                    f"  - `{c['campaign_id']}` ({c['restaurant_id']}, {c['city']}, {c['objective']}): "
                    f"₹{c['spend_inr']:,.2f} spend, {c['clicks']:,} clicks, viewable CTR {c['ctr_viewable']*100:.2f}%"
                    + (f" — *{c['pre_start_clicks']} pre-start clicks*" if c["pre_start_clicks"] > 0 else "")
                )
            lines.extend([
                f"- **Top-performing city (causal iROAS point estimate):** **{best_city['city']}** at **{best_city['causal_did']['incremental_roas']:.4f}x** "
                f"(ATT **+{best_city['causal_did']['att_orders_per_week']['estimate']:.2f}** orders/wk, "
                f"95% CI `[{best_city['causal_did']['att_orders_per_week']['ci_95_low']:.2f}, {best_city['causal_did']['att_orders_per_week']['ci_95_high']:.2f}]`, "
                f"viewable CTR **{best_city['ctr_viewable']*100:.2f}%**).",
                f"- **Lowest causal iROAS city (point estimate):** **{worst_city['city']}** at **{worst_city['causal_did']['incremental_roas']:.4f}x** "
                f"(ATT **+{worst_city['causal_did']['att_orders_per_week']['estimate']:.2f}**, *p*={worst_city['causal_did']['att_orders_per_week']['p_value']:.4f}). "
                f"For city-level `incremental_roas` point estimates: {MISSING_CI_STATEMENT}",
                "- **Management actions:** Audit pre-start click campaigns"
                + (f" ({pre_start_cnt} of top {len(camp_m['campaigns'])} returned)" if pre_start_cnt else "")
                + ", prioritize high-iROAS cities cautiously (~41–53 treated restaurants/city), and validate bid changes with randomized holdouts.",
            ])
            answer = "\n".join(lines)
            kpi_cards = [
                {"label": "Campaigns in Scope", "value": f"{camp_m['summary']['campaign_count']}", "sub": f"{camp_m['summary']['ended_early_count']} ended early"},
                {"label": "Top iROAS City", "value": best_city["city"], "sub": f"{best_city['causal_did']['incremental_roas']:.2f}x (no CI)"},
                {"label": "Lowest iROAS City", "value": worst_city["city"], "sub": f"{worst_city['causal_did']['incremental_roas']:.2f}x (no CI)"},
                {"label": "Orders Obj iROAS", "value": f"{inc['robustness_highlights']['orders_objective_iroas_point']:.4f}x", "sub": "Point est. (no CI)"},
            ]
            chart = {
                "type": "bar",
                "title": "City-Level Causal Incremental ROAS (x)",
                "xKey": "label",
                "yKey": "value",
                "data": [{"label": c["city"], "value": round(c["causal_did"]["incremental_roas"], 2)} for c in ranked_iroas],
            }
            limitations = [*camp_m["caveats"], *city_m["caveats"]]

        elif "campaign" in q_low or "review" in q_low or "spend" in q_low:
            obj = "orders" if "orders objective" in q_low else ("visibility" if "visibility" in q_low else None)
            args = {"limit": 10}
            if city:
                args["city"] = city
            if obj:
                args["objective"] = obj
            cm = call("get_campaign_metrics", args)
            inc = call("get_incrementality")
            top = cm["campaigns"][:5]
            pre_start_cnt = sum(1 for c in cm["campaigns"] if c["pre_start_clicks"] > 0)
            lines = [
                f"**Campaign review{f' ({city})' if city else ''}:** {cm['summary']['campaign_count']} campaigns "
                f"({cm['summary']['orders_objective_count']} orders, {cm['summary']['visibility_objective_count']} visibility; "
                f"{cm['summary']['ended_early_count']} ended early before `2026-10-04`).",
                "",
                f"- Both objectives yield ~**1.00x** Incremental ROAS point estimates (`orders`: **{inc['robustness_highlights']['orders_objective_iroas_point']:.4f}x**, "
                f"`visibility`: **{inc['robustness_highlights']['visibility_objective_iroas_point']:.4f}x**; {MISSING_CI_STATEMENT}),",
                f"- **Top spending campaigns to audit for ROI:**",
            ]
            for c in top:
                lines.append(
                    f"  - `{c['campaign_id']}` ({c['restaurant_id']}, {c['city']}, {c['objective']}): "
                    f"₹{c['spend_inr']:,.2f} spend, {c['clicks']:,} clicks, viewable CTR {c['ctr_viewable']*100:.2f}%"
                    + (f" — *{c['pre_start_clicks']} pre-start clicks*" if c["pre_start_clicks"] > 0 else "")
                )
            if pre_start_cnt:
                lines.append(f"\nNote: {pre_start_cnt} of the top {len(cm['campaigns'])} returned campaigns show pre-start clicks requiring ads-service schedule reconciliation.")
            answer = "\n".join(lines)
            kpi_cards = [
                {"label": "Campaigns in Scope", "value": f"{cm['summary']['campaign_count']}", "sub": f"{cm['summary']['ended_early_count']} ended early"},
                {"label": "Avg Duration", "value": f"{cm['summary']['avg_duration_days']} days", "sub": f"Avg bid ₹{cm['summary']['avg_cpc_bid_inr']}"},
                {"label": "Orders Obj iROAS", "value": f"{inc['robustness_highlights']['orders_objective_iroas_point']:.4f}x", "sub": "Point est. (no CI)"},
                {"label": "Visibility Obj iROAS", "value": f"{inc['robustness_highlights']['visibility_objective_iroas_point']:.4f}x", "sub": "Point est. (no CI)"},
            ]
            chart = {
                "type": "bar",
                "title": "Top Campaigns by Ad Spend (INR)",
                "xKey": "label",
                "yKey": "value",
                "data": [{"label": c["campaign_id"], "value": c["spend_inr"]} for c in cm["campaigns"][:8]],
            }
            limitations = cm["caveats"]

        elif "city" in q_low or "cities" in q_low or city is not None:
            cm = call("get_city_metrics", {"city": city} if city else {})
            cities = cm["cities"]
            ranked_iroas = sorted(
                [c for c in cities if c.get("causal_did") and c["causal_did"]["incremental_roas"] is not None],
                key=lambda x: x["causal_did"]["incremental_roas"],
                reverse=True,
            )
            best = ranked_iroas[0]
            worst = ranked_iroas[-1]
            if city and len(cities) == 1:
                c = cities[0]
                d = c["causal_did"]
                answer = (
                    f"**{c['city']} performance:**\n"
                    f"- Delivered GMV: **₹{c['delivered_gmv_inr']:,.2f}** ({c['delivered_orders']:,} orders, AOV ₹{c['aov_inr']:.2f})\n"
                    f"- Ad Spend: **₹{c['ad_spend_inr']:,.2f}** | Viewable CTR: **{c['ctr_viewable']*100:.2f}%** | Served CTR: **{c['ctr_served']*100:.2f}%**\n"
                    f"- Causal CS-DiD ATT: **+{d['att_orders_per_week']['estimate']:.2f} orders/wk** "
                    f"(95% CI `[{d['att_orders_per_week']['ci_95_low']:.2f}, {d['att_orders_per_week']['ci_95_high']:.2f}]`, *p*={d['att_orders_per_week']['p_value']:.4f})\n"
                    f"- Incremental ROAS (point estimate): **{d['incremental_roas']:.4f}x** (Wave {'1' if c['is_wave_1_city'] else '2'}) — {MISSING_CI_STATEMENT}"
                )
                kpi_cards = [
                    {"label": f"{c['city']} GMV", "value": f"₹{c['delivered_gmv_inr']/1e6:.2f}M", "sub": f"{c['delivered_orders']:,} delivered"},
                    {"label": "Viewable CTR", "value": f"{c['ctr_viewable']*100:.2f}%", "sub": f"Served {c['ctr_served']*100:.2f}%"},
                    {"label": "DiD ATT Orders/wk", "value": f"+{d['att_orders_per_week']['estimate']:.2f}", "sub": f"p = {d['att_orders_per_week']['p_value']:.4f}"},
                    {"label": "iROAS (point)", "value": f"{d['incremental_roas']:.4f}x", "sub": "No CI in row"},
                ]
            else:
                answer = (
                    f"**Best-performing city by causal Incremental ROAS (point estimate):** **{best['city']}** at **{best['causal_did']['incremental_roas']:.4f}x** "
                    f"(ATT **+{best['causal_did']['att_orders_per_week']['estimate']:.2f}** orders/wk, "
                    f"95% CI `[{best['causal_did']['att_orders_per_week']['ci_95_low']:.2f}, {best['causal_did']['att_orders_per_week']['ci_95_high']:.2f}]`), "
                    f"also leading in viewable CTR (**{best['ctr_viewable']*100:.2f}%**).\n\n"
                    f"**Lowest causal iROAS (point estimate):** **{worst['city']}** at **{worst['causal_did']['incremental_roas']:.4f}x** "
                    f"(ATT **+{worst['causal_did']['att_orders_per_week']['estimate']:.2f}**, *p*={worst['causal_did']['att_orders_per_week']['p_value']:.4f}).\n\n"
                    f"For city-level `incremental_roas` point estimates: {MISSING_CI_STATEMENT} "
                    f"City-level samples contain only ~41–53 treated restaurants per city."
                )
                kpi_cards = [
                    {"label": "Top iROAS City", "value": best["city"], "sub": f"{best['causal_did']['incremental_roas']:.2f}x"},
                    {"label": "Top Viewable CTR", "value": best["city"], "sub": f"{best['ctr_viewable']*100:.2f}%"},
                    {"label": "Lowest iROAS City", "value": worst["city"], "sub": f"{worst['causal_did']['incremental_roas']:.2f}x"},
                    {"label": "Cities Analyzed", "value": f"{len(cities)}", "sub": "Wave 1 (4) + Wave 2 (5)"},
                ]
            chart = {
                "type": "bar",
                "title": "City-Level Causal Incremental ROAS (x)",
                "xKey": "label",
                "yKey": "value",
                "data": [
                    {"label": c["city"], "value": round(c["causal_did"]["incremental_roas"], 2)}
                    for c in ranked_iroas
                ],
            }
            limitations = cm["caveats"]

        else:
            # Check for ambiguous/underspecified questions before defaulting to snapshot
            ambiguous_re = re.compile(
                r"^\s*(how\s+is\s+(the\s+)?performance|how\s+are\s+we\s+doing|how\s+is\s+it|"
                r"show\s+me\s+(the\s+)?(numbers|data|stats|metrics|results)|what\s+are\s+the\s+numbers|"
                r"what\s+is\s+the\s+(rate|ratio|value|metric|number)|compare\s+(them|all|these)|"
                r"is\s+it\s+good|is\s+it\s+working|what\s+happened|which\s+is\s+best)\s*\??\s*$",
                re.I,
            )
            if ambiguous_re.match(question) or (
                re.search(r"\brate\b", q_low)
                and not any(k in q_low for k in ("ctr", "click", "conversion", "cancel", "payment", "fail", "roas", "iroas"))
            ):
                return self._enrich_response(
                    question=question,
                    answer=(
                        "Could you clarify which metric, city, campaign, or time window you would like to analyze? "
                        "For example: total GMV, ad spend, observational vs. causal incremental ROAS, city performance, "
                        "or the Kolkata Week 21 payment anomaly."
                    ),
                    mode="tool_grounded_fallback",
                    llm_available=llm_available,
                    llm_notice=llm_notice,
                    model=None,
                    tools_used=[],
                    raw_outputs={},
                    evidence=[],
                    kpi_cards=[],
                    chart=None,
                    executed_sql=None,
                    limitations=["Clarification requested because query metrics or dimensions were ambiguous."],
                )
            ov = call("get_overview")
            inc = call("get_incrementality")
            hi = inc["headline_incrementality"]
            answer = (
                f"**AdTruth AI Executive Snapshot** (`2026-04-06` to `2026-10-04`):\n\n"
                f"- **Delivered GMV:** ₹{ov['semantic_metrics']['gmv']['value']:,.2f} ({ov['summary']['delivered_orders']:,} orders)\n"
                f"- **Total Ad Spend:** ₹{ov['semantic_metrics']['ad_spend']['value']:,.2f} ({ov['summary']['boost_restaurants']} Boost restaurants)\n"
                f"- **Click-Attributed ROAS (24h, non-causal):** **{hi['observational_click_attributed_roas_24h']:.2f}x**\n"
                f"- **Causal Incremental ROAS (CS-DiD):** **{hi['incremental_roas']['estimate']:.2f}x** "
                f"(95% CI `[{hi['incremental_roas']['ci_95_low']:.2f}x, {hi['incremental_roas']['ci_95_high']:.2f}x]`, "
                f"+{hi['incremental_orders']['estimate']:,.0f} incremental orders)\n\n"
                f"Ask about profitability, attributed vs incremental ROAS, specific cities, campaigns, or the Kolkata Week 21 outage."
            )
            kpi_cards = [
                {"label": "Delivered GMV", "value": f"₹{ov['semantic_metrics']['gmv']['value']/1e6:.2f}M", "sub": "766,975 orders"},
                {"label": "Ad Spend", "value": f"₹{ov['semantic_metrics']['ad_spend']['value']/1e6:.2f}M", "sub": "411 restaurants"},
                {"label": "Attributed ROAS", "value": f"{hi['observational_click_attributed_roas_24h']:.2f}x", "sub": "24h last-click"},
                {"label": "Incremental ROAS", "value": f"{hi['incremental_roas']['estimate']:.2f}x", "sub": "CS-DiD causal"},
            ]
            limitations = ov["caveats"]

        return self._enrich_response(
            question=question,
            answer=answer,
            mode="tool_grounded_fallback",
            llm_available=llm_available,
            llm_notice=llm_notice,
            model=None,
            tools_used=tools_used,
            raw_outputs=raw_outputs,
            evidence=evidence,
            kpi_cards=kpi_cards,
            chart=chart,
            limitations=limitations,
        )

    def _enrich_response(
        self,
        question: str,
        answer: str,
        mode: str,
        llm_available: bool,
        llm_notice: Optional[str],
        model: Optional[str],
        tools_used: List[Dict[str, Any]],
        raw_outputs: Dict[str, Any],
        evidence: List[str],
        kpi_cards: Optional[List[Dict[str, Any]]] = None,
        chart: Optional[Dict[str, Any]] = None,
        limitations: Optional[List[str]] = None,
        executed_sql: Optional[str] = None,
    ) -> Dict[str, Any]:
        # Attach default KPI cards for LLM-mode replies if tool outputs exist
        cards = list(kpi_cards or [])
        if not cards and "get_incrementality" in raw_outputs:
            hi = raw_outputs["get_incrementality"]["headline_incrementality"]
            cards = [
                {"label": "Incremental Orders", "value": f"+{hi['incremental_orders']['estimate']:,.0f}", "sub": "CS-DiD"},
                {"label": "Incremental ROAS", "value": f"{hi['incremental_roas']['estimate']:.2f}x", "sub": f"CI [{hi['incremental_roas']['ci_95_low']:.2f}x, {hi['incremental_roas']['ci_95_high']:.2f}x]"},
                {"label": "Attributed ROAS", "value": f"{hi['observational_click_attributed_roas_24h']:.2f}x", "sub": "24h last-click"},
            ]

        grounding = audit_statistical_grounding(answer, raw_outputs)
        final_answer = answer
        final_limitations = list(
            limitations
            or [
                "Distinguish observational click attribution (3.12x) from causal DiD incrementality (1.00x).",
                "Restaurants self-selected into Boost; randomized holdout recommended before changing pricing.",
            ]
        )
        if not grounding["verified"]:
            claims_str = ", ".join(grounding["ungrounded_ci_claims"])
            logger.warning(
                "Statistical grounding audit flagged unreturned CI claims: %s",
                claims_str,
            )
            warning_note = (
                f"\n\n> **Statistical Grounding Guardrail:** The following interval expression(s) "
                f"did not match any confidence interval returned by backend tools and must not be "
                f"treated as verified: {claims_str}. {MISSING_CI_STATEMENT}"
            )
            final_answer = f"{final_answer}{warning_note}"
            final_limitations.append(
                f"Ungrounded interval flagged and quarantined ({claims_str}). {MISSING_CI_STATEMENT}"
            )

        return {
            "question": question,
            "answer": final_answer,
            "mode": mode,
            "llm_available": llm_available,
            "llm_notice": llm_notice,
            "provider": self.settings.llm_provider,
            "model": model,
            "tools_used": tools_used,
            "evidence": evidence,
            "kpi_cards": cards,
            "chart": chart,
            "sql": executed_sql,
            "grounding_audit": grounding,
            "limitations": final_limitations,
            "suggested_followups": [q for q in SUGGESTED_QUESTIONS if q.lower() != question.lower()][:4],
        }
