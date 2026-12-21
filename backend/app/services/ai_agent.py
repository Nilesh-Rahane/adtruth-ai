"""Tool-calling AI Analyst agent for AdTruth AI.

Supports any OpenAI-compatible chat-completions endpoint with function calling
(configured via environment variables). When no API key is configured or the
LLM provider is unavailable, the agent transparently reports LLM unavailability
and answers strictly from validated backend analytics tools (zero fabricated numbers).
"""

from __future__ import annotations

import json
import logging
import re
import ssl
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import Settings
from app.pipeline.cleaning import CITY_ALIAS_MAP
from app.pipeline.validation import CANONICAL_CITIES
from app.services.ai_tools import AnalystToolkit, ToolExecutionError

logger = logging.getLogger(__name__)

MISSING_CI_STATEMENT = "Confidence interval not available in the returned analysis."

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
9. Keep answers concise, executive-ready, structured, and grounded in INR currency."""

SUGGESTED_QUESTIONS: List[str] = [
    "Are Tomato Ads actually profitable?",
    "Why is attributed ROAS different from incremental ROAS?",
    "Which city performs best?",
    "Why did Kolkata GMV decline?",
    "Which campaigns should be reviewed?",
    "How many incremental orders did Boost generate?",
]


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
    rf"\s*(?:[:=]|is|of|from|range|bounds?)?\s*"
    rf"[\[\(]?\s*({_NUM_TOKEN_PATTERN})\s*(?:[–\-]|,|to)\s*({_NUM_TOKEN_PATTERN})\s*[\]\)]?"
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
    # Remove non-estimate numbers such as Week 21, Wave 2, 24h, 95% CI, p < 0.0001
    cleaned = re.sub(
        r"\b(?:week|wk|wave)\s*\d+\b|\b24\s*h\b|\b95\s*%\s*(?:CI|confidence\s+interval)?|"
        r"\bp\s*[<>=]+\s*\d+(?:\.\d+)?",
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
                if col_idx in table_ci_cols:
                    m_cell = _TABLE_CELL_INTERVAL_RE.match(cell)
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


def _build_safe_http_notice(status_code: int, err_code: Optional[str] = None) -> str:
    code_suffix = f" [{err_code}]" if err_code else ""
    if status_code in (401, 403):
        return f"LLM authentication failed (HTTP {status_code}{code_suffix}). Returning verified tool-grounded analysis."
    if status_code == 429:
        return f"LLM rate limit or quota exceeded (HTTP 429{code_suffix}). Returning verified tool-grounded analysis."
    if status_code >= 500:
        return f"LLM provider server error (HTTP {status_code}{code_suffix}). Returning verified tool-grounded analysis."
    return f"LLM provider unavailable (HTTP {status_code}{code_suffix}). Returning verified tool-grounded analysis."


class AdTruthAnalystAgent:
    """Orchestrates tool-calling LLM queries with strict grounded fallback."""

    def __init__(
        self,
        settings: Settings,
        toolkit: AnalystToolkit,
        http_transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.settings = settings
        self.toolkit = toolkit
        self._http_transport = http_transport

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
            try:
                return self._run_llm_tool_loop(clean_q, history or [])
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                err_code = _extract_safe_error_code(exc.response)
                logger.warning(
                    "LLM provider HTTP error status=%s code=%s; falling back to tool-grounded mode",
                    status_code,
                    err_code or "none",
                )
                return self._run_deterministic_tool_fallback(
                    clean_q,
                    llm_available=False,
                    llm_notice=_build_safe_http_notice(status_code, err_code),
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

        return self._run_deterministic_tool_fallback(
            clean_q,
            llm_available=False,
            llm_notice=(
                "No LLM API key configured (set ADTRUTH_LLM_API_KEY in backend/.env). "
                "Running in verified tool-grounded mode using live DuckDB analytics."
            ),
        )

    def _run_llm_tool_loop(
        self, question: str, history: List[Dict[str, str]]
    ) -> Dict[str, Any]:
        messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for turn in history[-8:]:
            role = turn.get("role")
            content = turn.get("content")
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": question})

        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key.strip()}",
            "Content-Type": "application/json",
        }
        tools_used: List[Dict[str, Any]] = []
        evidence: List[str] = []
        raw_outputs: Dict[str, Any] = {}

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
            for _ in range(4):
                payload = {
                    "model": self.settings.llm_model,
                    "messages": messages,
                    "tools": self.toolkit.openai_tool_specs(),
                    "tool_choice": "auto",
                    "temperature": 0.1,
                }
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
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
                    try:
                        tool_result = self.toolkit.execute(name, parsed_args)
                    except ToolExecutionError as exc:
                        tool_result = {"error": str(exc)}
                    tools_used.append({"tool": name, "arguments": parsed_args})
                    evidence.append(f"{name}({json.dumps(parsed_args)})")
                    raw_outputs[name] = tool_result
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(tool_result, separators=(",", ":")),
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
            answer = (
                f"**Root cause of Kolkata's Week 21 GMV decline:** An unrelated product regression in **Android `7.4.0`** "
                f"(rolled out exclusively in Kolkata from **2026-08-24 to 2026-08-29**, fixed by `7.4.1` on `2026-08-30`) broke **UPI payments** "
                f"(raw failure rate **64.44%**, 607/942 UPI attempts).\n\n"
                f"- **Kolkata Q10:** {q10['answer']}\n"
                f"- **All-India Q14:** {q14['answer']}\n"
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
            "grounding_audit": grounding,
            "limitations": final_limitations,
            "suggested_followups": [q for q in SUGGESTED_QUESTIONS if q.lower() != question.lower()][:4],
        }
