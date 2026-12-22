"""Automated anomaly detection and alerting (Bonus Feature 1) on clean DuckDB tables."""

from __future__ import annotations

import statistics
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import duckdb

# Configurable baseline and safeguard constants
BASELINE_WINDOW_WEEKS = 4
MIN_ATTEMPTS_PAYMENT_FAILURE = 100
MIN_BASELINE_GMV_INR = 100_000.0
MIN_SESSIONS_CONVERSION = 500

# Payment failure rate thresholds (% of total attempts)
PAYMENT_FAIL_CRITICAL_PCT = 5.0
PAYMENT_FAIL_CRITICAL_MULT = 2.5
PAYMENT_FAIL_WARNING_PCT = 3.0
PAYMENT_FAIL_WARNING_MULT = 2.0

# Delivered GMV thresholds (% change vs trailing 4-week median)
GMV_CRITICAL_PCT = -15.0
GMV_WARNING_PCT = -10.0
GMV_INFO_PCT = 15.0

# Conversion rate thresholds (percentage points vs trailing 4-week median)
CONV_CRITICAL_PP = -2.0
CONV_WARNING_PP = -1.0
CONV_INFO_PP = 2.0

_SEVERITY_RANK = {"Critical": 0, "Warning": 1, "Info": 2}


def _make_alert_id(city: str, platform: Optional[str], week: int, metric: str) -> str:
    city_slug = city.strip().lower().replace(" ", "_")
    plat_slug = platform.strip().lower() if platform else "all"
    return f"{city_slug}_{plat_slug}_w{week}_{metric}"


def evaluate_series_alerts(
    series: List[Dict[str, Any]],
    *,
    city: str,
    platform: Optional[str],
    generated_at_utc: str,
    week21_context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Evaluate a chronologically ordered city or city-platform weekly series for anomalies."""
    ordered = sorted(series, key=lambda r: int(r["dataset_week"]))
    alerts: List[Dict[str, Any]] = []

    for idx in range(BASELINE_WINDOW_WEEKS, len(ordered)):
        cur = ordered[idx]
        wk = int(cur["dataset_week"])
        history = ordered[idx - BASELINE_WINDOW_WEEKS : idx]
        if len(history) < BASELINE_WINDOW_WEEKS:
            continue

        scope_label = f"{city} ({platform})" if platform else f"{city} (city-wide)"
        iso_week = str(cur.get("iso_week") or "")
        period_date = str(cur.get("period_date") or "")

        # Optional M4 context enrichment for Kolkata Week 21 (city-wide and Android only)
        extra_m4_note = ""
        if week21_context and city == "Kolkata" and wk == 21 and platform in (None, "android"):
            rows = (
                week21_context.get("kolkata_drilldown", {}).get("week21_android_version_by_payment")
                or []
            )
            v740_upi = next(
                (
                    r
                    for r in rows
                    if r.get("app_version") == "7.4.0" and str(r.get("payment_method", "")).upper() == "UPI"
                ),
                None,
            )
            if v740_upi and v740_upi.get("failure_rate_pct") is not None:
                extra_m4_note = (
                    f" Supporting M4 telemetry: Android 7.4.0 + UPI reached "
                    f"{v740_upi['failure_rate_pct']:.2f}% failure rate "
                    f"({v740_upi['payment_failed']}/{v740_upi['attempts']} attempts), "
                    f"distinct from ad-spend causal effects."
                )

        # 1. Payment failure rate
        attempts = int(cur.get("attempts") or 0)
        if attempts >= MIN_ATTEMPTS_PAYMENT_FAILURE:
            valid_pf = [
                float(h["payment_fail_pct"])
                for h in history
                if int(h.get("attempts") or 0) >= MIN_ATTEMPTS_PAYMENT_FAILURE
                and h.get("payment_fail_pct") is not None
                and float(h["payment_fail_pct"]) > 0.0
            ]
            if len(valid_pf) == BASELINE_WINDOW_WEEKS:
                base_pf = float(statistics.median(valid_pf))
                obs_pf = float(cur["payment_fail_pct"])
                mult = obs_pf / base_pf
                sev: Optional[str] = None
                if obs_pf >= PAYMENT_FAIL_CRITICAL_PCT and mult >= PAYMENT_FAIL_CRITICAL_MULT:
                    sev = "Critical"
                elif obs_pf >= PAYMENT_FAIL_WARNING_PCT and mult >= PAYMENT_FAIL_WARNING_MULT:
                    sev = "Warning"
                if sev:
                    dev_pp = round(obs_pf - base_pf, 2)
                    alerts.append(
                        {
                            "id": _make_alert_id(city, platform, wk, "payment_failure_rate"),
                            "severity": sev,
                            "metric": "payment_failure_rate",
                            "city": city,
                            "platform": platform,
                            "dataset_week": wk,
                            "iso_week": iso_week,
                            "period_date": period_date,
                            "observed_value": round(obs_pf, 2),
                            "baseline_value": round(base_pf, 2),
                            "deviation": dev_pp,
                            "unit": "%",
                            "reason": (
                                f"{scope_label} Week {wk} payment failure rate reached {obs_pf:.2f}% "
                                f"({int(cur.get('failed_orders') or 0)}/{attempts} attempts) vs "
                                f"{base_pf:.2f}% trailing 4-week median ({mult:.2f}x baseline).{extra_m4_note}"
                            ),
                            "recommended_investigation": (
                                "Inspect checkout gateway errors by app_version and payment_method; "
                                "verify hotfix recovery and isolate from ad incrementality estimates."
                            ),
                            "generated_at_utc": generated_at_utc,
                        }
                    )

        # 2. Delivered GMV
        valid_gmv = [
            float(h["delivered_gmv_inr"])
            for h in history
            if h.get("delivered_gmv_inr") is not None and float(h["delivered_gmv_inr"]) > 0.0
        ]
        if len(valid_gmv) == BASELINE_WINDOW_WEEKS:
            base_gmv = float(statistics.median(valid_gmv))
            if base_gmv >= MIN_BASELINE_GMV_INR:
                obs_gmv = float(cur.get("delivered_gmv_inr") or 0.0)
                pct_diff = 100.0 * (obs_gmv - base_gmv) / base_gmv
                sev = None
                if pct_diff <= GMV_CRITICAL_PCT:
                    sev = "Critical"
                elif pct_diff <= GMV_WARNING_PCT:
                    sev = "Warning"
                elif pct_diff >= GMV_INFO_PCT:
                    sev = "Info"
                if sev:
                    alerts.append(
                        {
                            "id": _make_alert_id(city, platform, wk, "delivered_gmv_inr"),
                            "severity": sev,
                            "metric": "delivered_gmv_inr",
                            "city": city,
                            "platform": platform,
                            "dataset_week": wk,
                            "iso_week": iso_week,
                            "period_date": period_date,
                            "observed_value": round(obs_gmv, 2),
                            "baseline_value": round(base_gmv, 2),
                            "deviation": round(pct_diff, 2),
                            "unit": "%",
                            "reason": (
                                f"{scope_label} Week {wk} delivered GMV was ₹{obs_gmv:,.2f} "
                                f"({pct_diff:+.2f}% vs ₹{base_gmv:,.2f} trailing 4-week median).{extra_m4_note}"
                            ),
                            "recommended_investigation": (
                                "Decompose GMV change into sessions, conversion rate, and AOV; "
                                "check platform outages, festivals, or post-incident rebound."
                            ),
                            "generated_at_utc": generated_at_utc,
                        }
                    )

        # 3. Conversion rate
        sessions = int(cur.get("sessions") or 0)
        if sessions >= MIN_SESSIONS_CONVERSION:
            valid_conv = [
                float(h["conversion_rate_pct"])
                for h in history
                if int(h.get("sessions") or 0) >= MIN_SESSIONS_CONVERSION
                and h.get("conversion_rate_pct") is not None
                and float(h["conversion_rate_pct"]) > 0.0
            ]
            if len(valid_conv) == BASELINE_WINDOW_WEEKS:
                base_conv = float(statistics.median(valid_conv))
                obs_conv = float(cur["conversion_rate_pct"])
                diff_pp = obs_conv - base_conv
                sev = None
                if diff_pp <= CONV_CRITICAL_PP:
                    sev = "Critical"
                elif diff_pp <= CONV_WARNING_PP:
                    sev = "Warning"
                elif diff_pp >= CONV_INFO_PP:
                    sev = "Info"
                if sev:
                    alerts.append(
                        {
                            "id": _make_alert_id(city, platform, wk, "conversion_rate"),
                            "severity": sev,
                            "metric": "conversion_rate",
                            "city": city,
                            "platform": platform,
                            "dataset_week": wk,
                            "iso_week": iso_week,
                            "period_date": period_date,
                            "observed_value": round(obs_conv, 2),
                            "baseline_value": round(base_conv, 2),
                            "deviation": round(diff_pp, 2),
                            "unit": "pp",
                            "reason": (
                                f"{scope_label} Week {wk} conversion rate was {obs_conv:.2f}% "
                                f"({diff_pp:+.2f} pp vs {base_conv:.2f}% trailing 4-week median across {sessions:,} sessions).{extra_m4_note}"
                            ),
                            "recommended_investigation": (
                                "Check payment failure and cancellation rates across Android/iOS/Web "
                                "to separate checkout friction from demand shifts."
                            ),
                            "generated_at_utc": generated_at_utc,
                        }
                    )

    return alerts


def compute_anomaly_alerts(
    conn: duckdb.DuckDBPyConnection,
    week21_decomp: Optional[Dict[str, Any]] = None,
    generated_at_utc: Optional[str] = None,
) -> Dict[str, Any]:
    """Scan city-week and city-platform-week metrics in DuckDB and emit sorted alerts."""
    ts = generated_at_utc or datetime.now(timezone.utc).isoformat()

    city_rows = conn.execute(
        """
        WITH s AS (
            SELECT
                city,
                dataset_week,
                MIN(iso_week) AS iso_week,
                MIN(week_start_date) AS period_date,
                SUM(sessions)::BIGINT AS sessions
            FROM clean.sessions
            GROUP BY city, dataset_week
        ),
        o AS (
            SELECT
                city,
                dataset_week,
                COUNT(*)::BIGINT AS attempts,
                SUM(CASE WHEN is_delivered THEN 1 ELSE 0 END)::BIGINT AS delivered_orders,
                ROUND(SUM(CASE WHEN is_delivered THEN items_value_inr ELSE 0 END), 2) AS delivered_gmv_inr,
                SUM(CASE WHEN is_payment_failed THEN 1 ELSE 0 END)::BIGINT AS failed_orders
            FROM clean.orders
            GROUP BY city, dataset_week
        )
        SELECT
            s.city,
            s.dataset_week,
            s.iso_week,
            CAST(s.period_date AS VARCHAR) AS period_date,
            s.sessions,
            o.attempts,
            o.delivered_orders,
            o.delivered_gmv_inr,
            o.failed_orders
        FROM s
        JOIN o USING (city, dataset_week)
        ORDER BY s.city, s.dataset_week
        """
    ).fetchall()

    city_series: Dict[str, List[Dict[str, Any]]] = {}
    for city, wk, iso_wk, pdate, sess, att, deliv, gmv, failed in city_rows:
        s_cnt = int(sess)
        a_cnt = int(att)
        d_cnt = int(deliv)
        f_cnt = int(failed)
        city_series.setdefault(str(city), []).append(
            {
                "dataset_week": int(wk),
                "iso_week": str(iso_wk),
                "period_date": str(pdate),
                "sessions": s_cnt,
                "attempts": a_cnt,
                "delivered_orders": d_cnt,
                "delivered_gmv_inr": float(gmv),
                "failed_orders": f_cnt,
                "conversion_rate_pct": (100.0 * d_cnt / s_cnt) if s_cnt > 0 else None,
                "payment_fail_pct": (100.0 * f_cnt / a_cnt) if a_cnt > 0 else None,
            }
        )

    plat_rows = conn.execute(
        """
        WITH s AS (
            SELECT
                city,
                platform,
                dataset_week,
                MIN(iso_week) AS iso_week,
                MIN(week_start_date) AS period_date,
                SUM(sessions)::BIGINT AS sessions
            FROM clean.sessions
            GROUP BY city, platform, dataset_week
        ),
        o AS (
            SELECT
                city,
                platform,
                dataset_week,
                COUNT(*)::BIGINT AS attempts,
                SUM(CASE WHEN is_delivered THEN 1 ELSE 0 END)::BIGINT AS delivered_orders,
                ROUND(SUM(CASE WHEN is_delivered THEN items_value_inr ELSE 0 END), 2) AS delivered_gmv_inr,
                SUM(CASE WHEN is_payment_failed THEN 1 ELSE 0 END)::BIGINT AS failed_orders
            FROM clean.orders
            GROUP BY city, platform, dataset_week
        )
        SELECT
            s.city,
            s.platform,
            s.dataset_week,
            s.iso_week,
            CAST(s.period_date AS VARCHAR) AS period_date,
            s.sessions,
            o.attempts,
            o.delivered_orders,
            o.delivered_gmv_inr,
            o.failed_orders
        FROM s
        JOIN o USING (city, platform, dataset_week)
        ORDER BY s.city, s.platform, s.dataset_week
        """
    ).fetchall()

    plat_series: Dict[tuple[str, str], List[Dict[str, Any]]] = {}
    for city, plat, wk, iso_wk, pdate, sess, att, deliv, gmv, failed in plat_rows:
        s_cnt = int(sess)
        a_cnt = int(att)
        d_cnt = int(deliv)
        f_cnt = int(failed)
        plat_series.setdefault((str(city), str(plat)), []).append(
            {
                "dataset_week": int(wk),
                "iso_week": str(iso_wk),
                "period_date": str(pdate),
                "sessions": s_cnt,
                "attempts": a_cnt,
                "delivered_orders": d_cnt,
                "delivered_gmv_inr": float(gmv),
                "failed_orders": f_cnt,
                "conversion_rate_pct": (100.0 * d_cnt / s_cnt) if s_cnt > 0 else None,
                "payment_fail_pct": (100.0 * f_cnt / a_cnt) if a_cnt > 0 else None,
            }
        )

    all_alerts: List[Dict[str, Any]] = []
    for city, series in sorted(city_series.items()):
        all_alerts.extend(
            evaluate_series_alerts(
                series,
                city=city,
                platform=None,
                generated_at_utc=ts,
                week21_context=week21_decomp,
            )
        )
    for (city, plat), series in sorted(plat_series.items()):
        all_alerts.extend(
            evaluate_series_alerts(
                series,
                city=city,
                platform=plat,
                generated_at_utc=ts,
                week21_context=week21_decomp,
            )
        )

    all_alerts.sort(
        key=lambda a: (
            _SEVERITY_RANK.get(a["severity"], 99),
            -abs(float(a["deviation"])),
            a["id"],
        )
    )

    critical_cnt = sum(1 for a in all_alerts if a["severity"] == "Critical")
    warning_cnt = sum(1 for a in all_alerts if a["severity"] == "Warning")
    info_cnt = sum(1 for a in all_alerts if a["severity"] == "Info")

    return {
        "generated_at_utc": ts,
        "baseline_window_weeks": BASELINE_WINDOW_WEEKS,
        "summary": {
            "total_alerts": len(all_alerts),
            "critical_count": critical_cnt,
            "warning_count": warning_cnt,
            "info_count": info_cnt,
        },
        "alerts": all_alerts,
    }
