"""Formatting and safe data-extraction helpers for the AdTruth AI Streamlit app."""

from __future__ import annotations

from typing import Any, Dict, Optional


def format_inr(value: Any, decimals: int = 0) -> str:
    """Format a numeric value as Indian Rupees (₹) with comma separators."""
    if value is None or isinstance(value, bool):
        return "Unavailable"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "Unavailable"
    sign = "−" if num < 0 else ""
    abs_num = abs(num)
    if decimals <= 0:
        return f"{sign}₹{abs_num:,.0f}"
    return f"{sign}₹{abs_num:,.{decimals}f}"


def format_inr_compact(value: Any) -> str:
    """Format INR dynamically in Indian numbering units (Cr / L) without hardcoding."""
    if value is None or isinstance(value, bool):
        return "Unavailable"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "Unavailable"
    sign = "−" if num < 0 else ""
    abs_num = abs(num)
    if abs_num >= 1e7:
        return f"{sign}₹{abs_num / 1e7:,.2f} Cr"
    if abs_num >= 1e5:
        return f"{sign}₹{abs_num / 1e5:,.2f} L"
    return f"{sign}₹{abs_num:,.0f}"


def format_number(value: Any, decimals: int = 0) -> str:
    if value is None or isinstance(value, bool):
        return "Unavailable"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "Unavailable"
    if decimals <= 0:
        return f"{num:,.0f}"
    return f"{num:,.{decimals}f}"


def format_pct(value: Any, decimals: int = 2, already_percent: bool = False) -> str:
    if value is None or isinstance(value, bool):
        return "Unavailable"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "Unavailable"
    pct = num if already_percent else num * 100.0
    return f"{pct:.{decimals}f}%"


def format_roas(value: Any, decimals: int = 2) -> str:
    if value is None or isinstance(value, bool):
        return "Unavailable"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "Unavailable"
    return f"{num:.{decimals}f}x"


def format_ci(
    stat_obj: Optional[Dict[str, Any]],
    decimals: int = 2,
    unit: str = "",
    currency_inr: bool = False,
) -> str:
    """Format a 95% CI object; never fabricate a missing CI."""
    if not isinstance(stat_obj, dict):
        return "Confidence interval not available"
    lo = stat_obj.get("ci_95_low")
    hi = stat_obj.get("ci_95_high")
    if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
        return "Confidence interval not available"
    if currency_inr:
        return f"95% CI [{format_inr(lo, decimals)}, {format_inr(hi, decimals)}]"
    return f"95% CI [{float(lo):,.{decimals}f}{unit}, {float(hi):,.{decimals}f}{unit}]"
