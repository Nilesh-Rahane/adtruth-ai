"""Read-only Week 20 vs Week 21 GMV decomposition (M4) using DuckDB clean & raw tables.

Methodology (Logarithmic Mean Divisia Index — LMDI):
    GMV = Sessions * (Delivered Orders / Sessions) * (Delivered GMV / Delivered Orders)
        = Traffic * Conversion * AOV

For positive period values (GMV_20, GMV_21), the logarithmic mean is:
    LM(GMV_21, GMV_20) = (GMV_21 - GMV_20) / ln(GMV_21 / GMV_20)   [or GMV_20 if equal]

Contributions sum identically (zero residual) to Delta_GMV = GMV_21 - GMV_20:
    Delta_Traffic    = LM * ln(Sessions_21 / Sessions_20)
    Delta_Conversion = LM * ln(Conv_21 / Conv_20)
    Delta_AOV        = LM * ln(AOV_21 / AOV_20)
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import duckdb


def compute_lmdi_metrics(
    gmv20: float,
    gmv21: float,
    s20: int,
    s21: int,
    o20: int,
    o21: int,
) -> Dict[str, Any]:
    """Compute Week 20 vs Week 21 KPIs and exact LMDI decomposition with safe zero guards."""
    delta_gmv = gmv21 - gmv20
    gmv_pct = (100.0 * delta_gmv / gmv20) if gmv20 > 0 else None
    sessions_pct = (100.0 * (s21 - s20) / s20) if s20 > 0 else None
    orders_pct = (100.0 * (o21 - o20) / o20) if o20 > 0 else None

    c20 = (o20 / s20) if s20 > 0 else 0.0
    c21 = (o21 / s21) if s21 > 0 else 0.0
    conv_delta_pp = (c21 - c20) * 100.0
    conv_rel_pct = (100.0 * (c21 - c20) / c20) if c20 > 0 else None

    a20 = (gmv20 / o20) if o20 > 0 else 0.0
    a21 = (gmv21 / o21) if o21 > 0 else 0.0
    aov_delta = a21 - a20
    aov_pct = (100.0 * aov_delta / a20) if a20 > 0 else None

    d_traffic: Optional[float] = None
    d_conv: Optional[float] = None
    d_aov: Optional[float] = None
    lmdi_sum: Optional[float] = None

    if gmv20 > 0 and gmv21 > 0 and s20 > 0 and s21 > 0 and o20 > 0 and o21 > 0 and c20 > 0 and c21 > 0 and a20 > 0 and a21 > 0:
        if abs(gmv21 - gmv20) < 1e-12:
            lm = gmv20
        else:
            lm = (gmv21 - gmv20) / math.log(gmv21 / gmv20)
        d_traffic = round(lm * math.log(s21 / s20), 2)
        d_conv = round(lm * math.log(c21 / c20), 2)
        d_aov = round(lm * math.log(a21 / a20), 2)
        lmdi_sum = round(d_traffic + d_conv + d_aov, 2)

    return {
        "week20": {
            "sessions": int(s20),
            "delivered_orders": int(o20),
            "conversion_rate": round(c20, 6),
            "conversion_rate_pct": round(c20 * 100.0, 4),
            "delivered_aov_inr": round(a20, 2),
            "delivered_gmv_inr": round(gmv20, 2),
        },
        "week21": {
            "sessions": int(s21),
            "delivered_orders": int(o21),
            "conversion_rate": round(c21, 6),
            "conversion_rate_pct": round(c21 * 100.0, 4),
            "delivered_aov_inr": round(a21, 2),
            "delivered_gmv_inr": round(gmv21, 2),
        },
        "changes": {
            "sessions_delta": int(s21 - s20),
            "sessions_pct": round(sessions_pct, 4) if sessions_pct is not None else None,
            "delivered_orders_delta": int(o21 - o20),
            "delivered_orders_pct": round(orders_pct, 4) if orders_pct is not None else None,
            "conversion_rate_delta_pp": round(conv_delta_pp, 4),
            "conversion_rate_rel_pct": round(conv_rel_pct, 4) if conv_rel_pct is not None else None,
            "delivered_aov_delta_inr": round(aov_delta, 2),
            "delivered_aov_pct": round(aov_pct, 4) if aov_pct is not None else None,
            "delivered_gmv_delta_inr": round(delta_gmv, 2),
            "delivered_gmv_pct": round(gmv_pct, 4) if gmv_pct is not None else None,
        },
        "lmdi_decomposition": {
            "traffic_contribution_inr": d_traffic,
            "conversion_contribution_inr": d_conv,
            "aov_contribution_inr": d_aov,
            "reconciled_sum_inr": lmdi_sum,
            "reconciliation_residual_inr": (
                round(delta_gmv - lmdi_sum, 4) if lmdi_sum is not None else None
            ),
        },
    }


def compute_week21_gmv_decomposition(conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
    """Compute All-India, city-level, Kolkata segment, and raw/clean Week 20 vs 21 decomposition."""
    w20, w21 = 20, 21

    # A & B. All-India Week 20 vs Week 21
    sess_rows = conn.execute(
        """
        SELECT dataset_week, SUM(sessions)::BIGINT AS total_sessions
        FROM clean.sessions
        WHERE dataset_week IN (?, ?)
        GROUP BY dataset_week
        """,
        [w20, w21],
    ).fetchall()
    sess_by_wk = {int(r[0]): int(r[1]) for r in sess_rows}

    ord_rows = conn.execute(
        """
        SELECT
            dataset_week,
            SUM(CASE WHEN is_delivered THEN 1 ELSE 0 END)::BIGINT AS delivered_orders,
            ROUND(SUM(CASE WHEN is_delivered THEN items_value_inr ELSE 0 END), 2) AS delivered_gmv_inr
        FROM clean.orders
        WHERE dataset_week IN (?, ?)
        GROUP BY dataset_week
        """,
        [w20, w21],
    ).fetchall()
    ord_by_wk = {int(r[0]): (int(r[1]), float(r[2])) for r in ord_rows}

    all_india = compute_lmdi_metrics(
        gmv20=ord_by_wk.get(w20, (0, 0.0))[1],
        gmv21=ord_by_wk.get(w21, (0, 0.0))[1],
        s20=sess_by_wk.get(w20, 0),
        s21=sess_by_wk.get(w21, 0),
        o20=ord_by_wk.get(w20, (0, 0.0))[0],
        o21=ord_by_wk.get(w21, (0, 0.0))[0],
    )

    # C. City-level decomposition
    city_raw = conn.execute(
        """
        WITH s AS (
            SELECT city, dataset_week, SUM(sessions)::BIGINT AS sessions
            FROM clean.sessions
            WHERE dataset_week IN (?, ?)
            GROUP BY city, dataset_week
        ),
        o AS (
            SELECT
                city,
                dataset_week,
                SUM(CASE WHEN is_delivered THEN 1 ELSE 0 END)::BIGINT AS delivered_orders,
                ROUND(SUM(CASE WHEN is_delivered THEN items_value_inr ELSE 0 END), 2) AS delivered_gmv_inr,
                SUM(CASE WHEN is_payment_failed THEN 1 ELSE 0 END)::BIGINT AS payment_failed_orders,
                COUNT(*)::BIGINT AS total_attempts
            FROM clean.orders
            WHERE dataset_week IN (?, ?)
            GROUP BY city, dataset_week
        )
        SELECT
            s.city,
            s.dataset_week,
            s.sessions,
            o.delivered_orders,
            o.delivered_gmv_inr,
            o.payment_failed_orders,
            o.total_attempts
        FROM s
        JOIN o USING (city, dataset_week)
        ORDER BY s.city, s.dataset_week
        """,
        [w20, w21, w20, w21],
    ).fetchall()

    city_map: Dict[str, Dict[int, Dict[str, Any]]] = {}
    for city, wk, sess, ords, gmv, failed, att in city_raw:
        city_map.setdefault(str(city), {})[int(wk)] = {
            "sessions": int(sess),
            "orders": int(ords),
            "gmv": float(gmv),
            "failed": int(failed),
            "attempts": int(att),
        }

    cities_list: List[Dict[str, Any]] = []
    for city, wk_data in sorted(city_map.items()):
        d20 = wk_data.get(w20, {"sessions": 0, "orders": 0, "gmv": 0.0, "failed": 0, "attempts": 0})
        d21 = wk_data.get(w21, {"sessions": 0, "orders": 0, "gmv": 0.0, "failed": 0, "attempts": 0})
        metrics = compute_lmdi_metrics(
            gmv20=d20["gmv"],
            gmv21=d21["gmv"],
            s20=d20["sessions"],
            s21=d21["sessions"],
            o20=d20["orders"],
            o21=d21["orders"],
        )
        pf20 = round(100.0 * d20["failed"] / d20["attempts"], 2) if d20["attempts"] > 0 else None
        pf21 = round(100.0 * d21["failed"] / d21["attempts"], 2) if d21["attempts"] > 0 else None
        cities_list.append(
            {
                "city": city,
                "payment_failure_rate_w20_pct": pf20,
                "payment_failure_rate_w21_pct": pf21,
                **metrics,
            }
        )

    cities_list.sort(key=lambda x: x["changes"]["delivered_gmv_delta_inr"])
    largest_neg = cities_list[0]["city"] if cities_list else None
    largest_pos = cities_list[-1]["city"] if cities_list else None

    # D. Kolkata drill-down (platform & Android versions × payment methods)
    kol_plat_rows = conn.execute(
        """
        WITH s AS (
            SELECT platform, dataset_week, SUM(sessions)::BIGINT AS sessions
            FROM clean.sessions
            WHERE city = 'Kolkata' AND dataset_week IN (?, ?)
            GROUP BY platform, dataset_week
        ),
        o AS (
            SELECT
                platform,
                dataset_week,
                SUM(CASE WHEN is_delivered THEN 1 ELSE 0 END)::BIGINT AS delivered_orders,
                ROUND(SUM(CASE WHEN is_delivered THEN items_value_inr ELSE 0 END), 2) AS delivered_gmv_inr,
                SUM(CASE WHEN is_payment_failed THEN 1 ELSE 0 END)::BIGINT AS payment_failed_orders,
                COUNT(*)::BIGINT AS total_attempts
            FROM clean.orders
            WHERE city = 'Kolkata' AND dataset_week IN (?, ?)
            GROUP BY platform, dataset_week
        )
        SELECT
            s.platform,
            s.dataset_week,
            s.sessions,
            o.delivered_orders,
            o.delivered_gmv_inr,
            o.payment_failed_orders,
            o.total_attempts
        FROM s
        JOIN o USING (platform, dataset_week)
        ORDER BY s.platform, s.dataset_week
        """,
        [w20, w21, w20, w21],
    ).fetchall()

    plat_map: Dict[str, Dict[int, Dict[str, Any]]] = {}
    for plat, wk, sess, ords, gmv, failed, att in kol_plat_rows:
        plat_map.setdefault(str(plat), {})[int(wk)] = {
            "sessions": int(sess),
            "orders": int(ords),
            "gmv": float(gmv),
            "failed": int(failed),
            "attempts": int(att),
        }

    kolkata_platforms: List[Dict[str, Any]] = []
    for plat, wk_data in sorted(plat_map.items()):
        p20 = wk_data.get(w20, {"sessions": 0, "orders": 0, "gmv": 0.0, "failed": 0, "attempts": 0})
        p21 = wk_data.get(w21, {"sessions": 0, "orders": 0, "gmv": 0.0, "failed": 0, "attempts": 0})
        kolkata_platforms.append(
            {
                "platform": plat,
                "w20_sessions": p20["sessions"],
                "w21_sessions": p21["sessions"],
                "w20_delivered_orders": p20["orders"],
                "w21_delivered_orders": p21["orders"],
                "w20_delivered_gmv_inr": round(p20["gmv"], 2),
                "w21_delivered_gmv_inr": round(p21["gmv"], 2),
                "gmv_delta_inr": round(p21["gmv"] - p20["gmv"], 2),
                "w20_payment_failed": p20["failed"],
                "w21_payment_failed": p21["failed"],
                "w20_payment_fail_pct": round(100.0 * p20["failed"] / p20["attempts"], 2) if p20["attempts"] > 0 else None,
                "w21_payment_fail_pct": round(100.0 * p21["failed"] / p21["attempts"], 2) if p21["attempts"] > 0 else None,
            }
        )

    android_ver_rows = conn.execute(
        """
        SELECT
            app_version,
            payment_method,
            COUNT(*)::BIGINT AS attempts,
            SUM(CASE WHEN is_payment_failed THEN 1 ELSE 0 END)::BIGINT AS payment_failed,
            ROUND(100.0 * SUM(CASE WHEN is_payment_failed THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS fail_pct,
            SUM(CASE WHEN is_delivered THEN 1 ELSE 0 END)::BIGINT AS delivered_orders,
            ROUND(SUM(CASE WHEN is_delivered THEN items_value_inr ELSE 0 END), 2) AS delivered_gmv_inr
        FROM clean.orders
        WHERE city = 'Kolkata' AND dataset_week = ? AND platform = 'android'
        GROUP BY app_version, payment_method
        ORDER BY app_version, payment_method
        """,
        [w21],
    ).fetchall()

    android_version_payment = [
        {
            "app_version": str(r[0]),
            "payment_method": str(r[1]),
            "attempts": int(r[2]),
            "payment_failed": int(r[3]),
            "failure_rate_pct": float(r[4]) if r[4] is not None else None,
            "delivered_orders": int(r[5]),
            "delivered_gmv_inr": float(r[6]),
        }
        for r in android_ver_rows
    ]

    # E. Raw vs Clean reconciliation for Kolkata Week 20 and Week 21
    raw_kol_rows = conn.execute(
        """
        SELECT
            CAST(FLOOR(DATEDIFF('day', DATE '2026-04-06', CAST(order_ts AS DATE)) / 7.0) AS INTEGER) + 1 AS dataset_week,
            COUNT(*)::BIGINT AS raw_attempts,
            SUM(CASE WHEN status = 'delivered' THEN 1 ELSE 0 END)::BIGINT AS raw_delivered_orders,
            ROUND(SUM(CASE WHEN status = 'delivered' THEN items_value_inr ELSE 0 END), 2) AS raw_delivered_gmv_inr
        FROM raw.orders
        WHERE city IN ('Kolkata', 'Calcutta')
          AND CAST(order_ts AS DATE) BETWEEN DATE '2026-08-17' AND DATE '2026-08-30'
        GROUP BY 1
        ORDER BY 1
        """,
    ).fetchall()
    raw_kol = {int(r[0]): {"attempts": int(r[1]), "delivered_orders": int(r[2]), "gmv": float(r[3])} for r in raw_kol_rows}

    rej_rows = conn.execute(
        """
        SELECT
            dataset_week,
            COUNT(*)::BIGINT AS rejected_rows,
            SUM(CASE WHEN is_delivered THEN 1 ELSE 0 END)::BIGINT AS rejected_delivered_orders,
            ROUND(SUM(CASE WHEN is_delivered THEN items_value_inr ELSE 0 END), 2) AS rejected_delivered_gmv_inr
        FROM clean.orders_rejected_duplicates
        WHERE city = 'Kolkata' AND dataset_week IN (?, ?)
        GROUP BY dataset_week
        ORDER BY dataset_week
        """,
        [w20, w21],
    ).fetchall()
    rej_kol = {int(r[0]): {"rows": int(r[1]), "delivered_orders": int(r[2]), "gmv": float(r[3])} for r in rej_rows}

    kol_city_entry = next((c for c in cities_list if c["city"] == "Kolkata"), None)
    clean_kol_w20_gmv = kol_city_entry["week20"]["delivered_gmv_inr"] if kol_city_entry else 0.0
    clean_kol_w21_gmv = kol_city_entry["week21"]["delivered_gmv_inr"] if kol_city_entry else 0.0
    clean_kol_delta = round(clean_kol_w21_gmv - clean_kol_w20_gmv, 2)

    raw_kol_w20_gmv = raw_kol.get(w20, {}).get("gmv", 0.0)
    raw_kol_w21_gmv = raw_kol.get(w21, {}).get("gmv", 0.0)
    raw_kol_delta = round(raw_kol_w21_gmv - raw_kol_w20_gmv, 2)

    return {
        "methodology": (
            "Logarithmic Mean Divisia Index (LMDI) decomposition of GMV = Sessions × "
            "(Delivered Orders / Sessions) × (Delivered GMV / Delivered Orders) comparing "
            "dataset week 20 (2026-08-17..23) vs week 21 (2026-08-24..30). "
            "Source tables: clean.sessions, clean.orders, raw.orders, clean.orders_rejected_duplicates."
        ),
        "all_india": all_india,
        "largest_negative_contributor_city": largest_neg,
        "largest_positive_contributor_city": largest_pos,
        "cities": cities_list,
        "kolkata_drilldown": {
            "by_platform": kolkata_platforms,
            "week21_android_version_by_payment": android_version_payment,
            "correlation_vs_causation": (
                "Observed checkout telemetry links Kolkata Week 21 conversion loss directly to "
                "Android 7.4.0 UPI payment failures (recovered on hotfix 7.4.1 and absent on 7.3.5 "
                "and non-UPI methods), while Android sessions did not fall. This operational outage "
                "is separate from Boost ad-spend causal inference."
            ),
        },
        "raw_vs_clean_reconciliation": {
            "kolkata_week20": {
                "raw_delivered_orders": raw_kol.get(w20, {}).get("delivered_orders"),
                "raw_delivered_gmv_inr": raw_kol_w20_gmv,
                "clean_delivered_orders": kol_city_entry["week20"]["delivered_orders"] if kol_city_entry else None,
                "clean_delivered_gmv_inr": clean_kol_w20_gmv,
                "rejected_duplicate_delivered_orders": rej_kol.get(w20, {}).get("delivered_orders", 0),
                "rejected_duplicate_delivered_gmv_inr": rej_kol.get(w20, {}).get("gmv", 0.0),
            },
            "kolkata_week21": {
                "raw_delivered_orders": raw_kol.get(w21, {}).get("delivered_orders"),
                "raw_delivered_gmv_inr": raw_kol_w21_gmv,
                "clean_delivered_orders": kol_city_entry["week21"]["delivered_orders"] if kol_city_entry else None,
                "clean_delivered_gmv_inr": clean_kol_w21_gmv,
                "rejected_duplicate_delivered_orders": rej_kol.get(w21, {}).get("delivered_orders", 0),
                "rejected_duplicate_delivered_gmv_inr": rej_kol.get(w21, {}).get("gmv", 0.0),
            },
            "raw_gmv_change_inr": raw_kol_delta,
            "clean_gmv_change_inr": clean_kol_delta,
            "reconciliation_difference_inr": round(abs(clean_kol_delta - raw_kol_delta), 2),
        },
    }
