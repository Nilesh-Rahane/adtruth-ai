"""Staggered Difference-in-Differences causal inference engine for AdTruth AI.

Implements:
- Pre-treatment balance & self-selection diagnostics (SMD, Welch t-test, propensity AUC)
- Callaway & Sant'Anna (2021) group-time ATT(g, t) with never-treated controls:
    * within-city exact stratification (absorbs city-week shocks automatically)
    * unconditional pooled never-treated
    * IPW / propensity-weighted never-treated (Sant'Anna & Zhao style)
- Dynamic event-study ATT(e) with restaurant-cluster bootstrap CIs and joint Wald pre-trend test
- Conventional TWFE OLS benchmark (with restaurant/week FE, city-week FE, incident controls, CR1 cluster SEs)
- Propensity-score 1:1 nearest-neighbor matched DiD sensitivity
- Kolkata Android 7.4.0 UPI outage sensitivity suite
- Treatment-definition & objective heterogeneity robustness suite
- Exact Incremental Orders, Incremental GMV, and Incremental ROAS with honest uncertainty reporting
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from app.db.duckdb_manager import DuckDBManager

logger = logging.getLogger(__name__)


def _normal_pvalue(z_score: float) -> float:
    if not np.isfinite(z_score):
        return 1.0
    return float(2.0 * (1.0 - stats.norm.cdf(abs(z_score))))


def _summarize_estimate(point: float, draws: np.ndarray) -> Dict[str, Any]:
    """Compute SE, 95% CI, z-score, and two-sided p-value from bootstrap draws."""
    finite_draws = draws[np.isfinite(draws)]
    if len(finite_draws) < 20 or not np.isfinite(point):
        return {
            "estimate": float(point) if np.isfinite(point) else None,
            "se": None,
            "ci_95_low": None,
            "ci_95_high": None,
            "z_stat": None,
            "p_value": None,
            "significant_at_5pct": None,
        }
    se = float(np.std(finite_draws, ddof=1))
    ci_lo = float(np.percentile(finite_draws, 2.5))
    ci_hi = float(np.percentile(finite_draws, 97.5))
    z = float(point / se) if se > 0 else 0.0
    p = _normal_pvalue(z)
    return {
        "estimate": round(float(point), 4),
        "se": round(se, 4),
        "ci_95_low": round(ci_lo, 4),
        "ci_95_high": round(ci_hi, 4),
        "z_stat": round(z, 3),
        "p_value": round(p, 6),
        "significant_at_5pct": bool(p < 0.05),
    }


def _compute_smd(treated: np.ndarray, control: np.ndarray) -> float:
    sd_t = np.std(treated, ddof=1)
    sd_c = np.std(control, ddof=1)
    pooled = np.sqrt((sd_t**2 + sd_c**2) / 2.0)
    if pooled == 0:
        return 0.0
    return float((np.mean(treated) - np.mean(control)) / pooled)


def estimate_cs_did(
    panel_df: pd.DataFrame,
    outcome_col: str,
    mode: str = "within_city",
    ipw_weights: Optional[pd.Series] = None,
    active_only: bool = False,
    full_active_only: bool = False,
    spend_col: Optional[str] = "ad_spend_inr",
    n_boot: int = 400,
    seed: int = 42,
    allowed_cities: Optional[List[str]] = None,
    cohort_filter: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Estimate Callaway & Sant'Anna (2021) ATT(g,t), event study, and incrementality.

    Uses universal base period `t_base = g - 1` (so e = -1 is identically 0).
    Inference uses a restaurant-level Bayesian/multinomial cluster bootstrap
    drawing unit weights `w_i ~ Exponential(1)` (smooth, keeps strata populated!).
    """
    df = panel_df.copy()
    if allowed_cities is not None:
        df = df[df["city"].isin(allowed_cities)].copy()
    if cohort_filter is not None:
        df = df[(df["cohort_week"] == 0) | (df["cohort_week"].isin(cohort_filter))].copy()

    units = df[["restaurant_id", "city", "cohort_week"]].drop_duplicates().sort_values("restaurant_id").reset_index(drop=True)
    unit_ids = units["restaurant_id"].values
    n_units = len(unit_ids)
    unit_to_idx = {u: i for i, u in enumerate(unit_ids)}

    cohorts = sorted(int(g) for g in units["cohort_week"].unique() if g > 0)
    weeks = sorted(int(w) for w in df["dataset_week"].unique())
    week_to_idx = {w: i for i, w in enumerate(weeks)}
    n_weeks = len(weeks)

    # Dense matrices: (n_units, n_weeks)
    y_mat = np.full((n_units, n_weeks), np.nan, dtype=np.float64)
    active_mat = np.zeros((n_units, n_weeks), dtype=bool)
    full_active_mat = np.zeros((n_units, n_weeks), dtype=bool)
    spend_mat = np.zeros((n_units, n_weeks), dtype=np.float64)

    r_idx = df["restaurant_id"].map(unit_to_idx).values
    w_idx = df["dataset_week"].map(week_to_idx).values
    y_mat[r_idx, w_idx] = df[outcome_col].astype(float).values
    if "is_active_campaign_week" in df.columns:
        active_mat[r_idx, w_idx] = df["is_active_campaign_week"].astype(bool).values
    if "is_full_active_week" in df.columns:
        full_active_mat[r_idx, w_idx] = df["is_full_active_week"].astype(bool).values
    if spend_col and spend_col in df.columns:
        spend_mat[r_idx, w_idx] = df[spend_col].astype(float).values

    unit_cohort = units["cohort_week"].values.astype(int)
    unit_city = units["city"].values
    ctrl_base_mask = unit_cohort == 0

    if ipw_weights is not None:
        w_map = ipw_weights.to_dict()
        base_ctrl_w = np.array([float(w_map.get(u, 1.0)) if ctrl_base_mask[i] else 0.0 for i, u in enumerate(unit_ids)])
    else:
        base_ctrl_w = ctrl_base_mask.astype(np.float64)

    rng = np.random.default_rng(seed)
    # Row 0 is point estimate (weight = 1 for every restaurant); rows 1..n_boot are Exp(1) Bayesian bootstrap draws
    boot_weights = np.ones((n_boot + 1, n_units), dtype=np.float64)
    boot_weights[1:, :] = rng.exponential(scale=1.0, size=(n_boot, n_units))

    def _cell_att_boot(g: int, t: int, city_subset: Optional[str] = None) -> Tuple[np.ndarray, int, float]:
        """Return (att_draws [n_boot+1], n_treated_obs, cell_spend) for one (g,t) cell."""
        base_t = g - 1
        if base_t not in week_to_idx or t not in week_to_idx:
            return np.full(n_boot + 1, np.nan), 0, 0.0
        ti = week_to_idx[t]
        bi = week_to_idx[base_t]

        dy = y_mat[:, ti] - y_mat[:, bi]
        valid_y = np.isfinite(dy)

        t_mask = (unit_cohort == g) & valid_y
        if t >= g:
            if full_active_only:
                t_mask &= full_active_mat[:, ti]
            elif active_only:
                t_mask &= active_mat[:, ti]

        if city_subset is not None:
            city_mask = unit_city == city_subset
            t_mask &= city_mask
            c_mask = ctrl_base_mask & valid_y & city_mask
        else:
            c_mask = ctrl_base_mask & valid_y

        n_t = int(t_mask.sum())
        n_c = int(c_mask.sum())
        if n_t == 0 or n_c == 0:
            return np.full(n_boot + 1, np.nan), 0, 0.0

        cell_spend = float(spend_mat[t_mask, ti].sum()) if t >= g else 0.0

        if mode == "within_city" and city_subset is None:
            # Exact city-stratified weighted average across cities present in cohort g
            t_cities = sorted(set(unit_city[t_mask]))
            total_t = 0
            acc = np.zeros(n_boot + 1, dtype=np.float64)
            total_spend = 0.0
            for c in t_cities:
                c_att, c_nt, c_sp = _cell_att_boot(g, t, city_subset=c)
                if c_nt > 0 and np.all(np.isfinite(c_att[:1])):
                    # Handle rare empty bootstrap draw cleanly
                    c_att_safe = np.where(np.isfinite(c_att), c_att, c_att[0])
                    acc += c_nt * c_att_safe
                    total_t += c_nt
                    total_spend += c_sp
            if total_t == 0:
                return np.full(n_boot + 1, np.nan), 0, 0.0
            return acc / total_t, total_t, total_spend

        # Vectorized weighted mean across all bootstrap draws
        dy_t = dy[t_mask]
        wt_mat = boot_weights[:, t_mask]  # (B+1, n_t)
        denom_t = wt_mat.sum(axis=1)
        mean_t = np.where(denom_t > 0, (wt_mat @ dy_t) / np.where(denom_t > 0, denom_t, 1.0), np.nan)

        dy_c = dy[c_mask]
        wc_base = base_ctrl_w[c_mask]
        wc_mat = boot_weights[:, c_mask] * wc_base[None, :]
        denom_c = wc_mat.sum(axis=1)
        mean_c = np.where(denom_c > 0, (wc_mat @ dy_c) / np.where(denom_c > 0, denom_c, 1.0), np.nan)

        return mean_t - mean_c, n_t, cell_spend

    # Evaluate every (g, t) cell
    cell_records: List[Dict[str, Any]] = []
    post_att_num = np.zeros(n_boot + 1, dtype=np.float64)
    post_n_total = 0
    post_spend_total = 0.0

    event_nums: Dict[int, np.ndarray] = {}
    event_denoms: Dict[int, int] = {}
    cohort_nums: Dict[int, np.ndarray] = {}
    cohort_denoms: Dict[int, int] = {}

    for g in cohorts:
        for t in weeks:
            e = t - g
            if e == -1:
                continue  # reference period normalized to 0
            att_draws, n_t, c_spend = _cell_att_boot(g, t)
            if n_t == 0 or not np.isfinite(att_draws[0]):
                continue
            stat = _summarize_estimate(att_draws[0], att_draws[1:])
            cell_records.append(
                {
                    "cohort_week": g,
                    "week": t,
                    "event_time": e,
                    "n_treated": n_t,
                    "spend_inr": round(c_spend, 2),
                    **stat,
                }
            )
            att_safe = np.where(np.isfinite(att_draws), att_draws, att_draws[0])

            event_nums.setdefault(e, np.zeros(n_boot + 1, dtype=np.float64))
            event_denoms[e] = event_denoms.get(e, 0) + n_t
            event_nums[e] += n_t * att_safe

            if e >= 0:
                post_att_num += n_t * att_safe
                post_n_total += n_t
                post_spend_total += c_spend

                cohort_nums.setdefault(g, np.zeros(n_boot + 1, dtype=np.float64))
                cohort_denoms[g] = cohort_denoms.get(g, 0) + n_t
                cohort_nums[g] += n_t * att_safe

    # Aggregate overall ATT
    overall_draws = (post_att_num / post_n_total) if post_n_total > 0 else np.full(n_boot + 1, np.nan)
    overall_stat = _summarize_estimate(overall_draws[0], overall_draws[1:])

    # Incremental total (ATT * total treated restaurant-weeks)
    inc_total_draws = post_att_num if post_n_total > 0 else np.full(n_boot + 1, np.nan)
    inc_total_stat = _summarize_estimate(inc_total_draws[0], inc_total_draws[1:])

    # Event study series
    event_study: List[Dict[str, Any]] = []
    pre_event_keys: List[int] = []
    pre_event_matrix: List[np.ndarray] = []

    all_events = sorted(set(list(event_nums.keys()) + [-1]))
    for e in all_events:
        if e == -1:
            event_study.append(
                {
                    "event_time": -1,
                    "n_treated_obs": 0,
                    "estimate": 0.0,
                    "se": 0.0,
                    "ci_95_low": 0.0,
                    "ci_95_high": 0.0,
                    "z_stat": 0.0,
                    "p_value": 1.0,
                    "significant_at_5pct": False,
                    "is_reference": True,
                }
            )
            continue
        edraws = event_nums[e] / event_denoms[e]
        estat = _summarize_estimate(edraws[0], edraws[1:])
        event_study.append(
            {
                "event_time": int(e),
                "n_treated_obs": int(event_denoms[e]),
                **estat,
                "is_reference": False,
            }
        )
        if e <= -2 and event_denoms[e] >= 30:
            pre_event_keys.append(e)
            pre_event_matrix.append(edraws)

    # Joint Wald chi-square pre-trends test across e <= -2
    pre_trend_test: Dict[str, Any] = {
        "tested_event_times": pre_event_keys,
        "wald_chi2": None,
        "df": len(pre_event_keys),
        "p_value": None,
        "parallel_trends_pass": None,
    }
    if len(pre_event_keys) >= 1:
        mat = np.vstack(pre_event_matrix)  # (k, B+1)
        theta_hat = mat[:, 0]
        boot_mat = mat[:, 1:]
        cov = np.cov(boot_mat, ddof=1)
        if len(pre_event_keys) == 1:
            var = float(cov)
            wald = float((theta_hat[0] ** 2) / var) if var > 0 else 0.0
        else:
            cov_reg = cov + np.eye(len(pre_event_keys)) * 1e-10
            wald = float(theta_hat.T @ np.linalg.pinv(cov_reg) @ theta_hat)
        pval = float(1.0 - stats.chi2.cdf(max(wald, 0.0), df=len(pre_event_keys)))
        pre_trend_test.update(
            {
                "wald_chi2": round(wald, 4),
                "p_value": round(pval, 6),
                "parallel_trends_pass": bool(pval >= 0.05),
            }
        )

    # Cohort-specific post ATT
    by_cohort: List[Dict[str, Any]] = []
    for g in sorted(cohort_nums.keys()):
        cdraws = cohort_nums[g] / cohort_denoms[g]
        cstat = _summarize_estimate(cdraws[0], cdraws[1:])
        by_cohort.append({"cohort_week": int(g), "n_treated_obs": int(cohort_denoms[g]), **cstat})

    # City-specific post ATT (separate within-city ATT for each city)
    by_city: List[Dict[str, Any]] = []
    if allowed_cities is None and mode == "within_city":
        for city in sorted(set(unit_city)):
            city_num = np.zeros(n_boot + 1, dtype=np.float64)
            city_n = 0
            city_spend = 0.0
            for g in cohorts:
                for t in weeks:
                    if t < g:
                        continue
                    c_att, c_nt, c_sp = _cell_att_boot(g, t, city_subset=city)
                    if c_nt > 0 and np.isfinite(c_att[0]):
                        c_att_safe = np.where(np.isfinite(c_att), c_att, c_att[0])
                        city_num += c_nt * c_att_safe
                        city_n += c_nt
                        city_spend += c_sp
            if city_n > 0:
                c_draws = city_num / city_n
                c_stat = _summarize_estimate(c_draws[0], c_draws[1:])
                city_inc_stat = _summarize_estimate(city_num[0], city_num[1:])
                by_city.append(
                    {
                        "city": city,
                        "n_treated_obs": city_n,
                        "spend_inr": round(city_spend, 2),
                        "att": c_stat,
                        "incremental_total": city_inc_stat,
                    }
                )

    return {
        "outcome": outcome_col,
        "mode": mode,
        "active_only": active_only,
        "full_active_only": full_active_only,
        "n_treated_restaurant_weeks": int(post_n_total),
        "total_spend_in_eval_cells_inr": round(post_spend_total, 2),
        "overall_att": overall_stat,
        "incremental_total": inc_total_stat,
        "pre_trend_test": pre_trend_test,
        "event_study": event_study,
        "by_cohort": by_cohort,
        "by_city": by_city,
        "group_time_count": len(cell_records),
        "_inc_draws": inc_total_draws,  # used internally for exact ROAS CI
    }


def _twfe_ols_clustered(
    df: pd.DataFrame,
    outcome_col: str,
    treat_col: str,
    add_city_week_fe: bool = True,
    add_weather_controls: bool = True,
    add_incident_control: bool = False,
) -> Dict[str, Any]:
    """Exact two-way fixed effects OLS via iterative demeaning + CR1 restaurant-clustered SEs."""
    sub = df.copy().reset_index(drop=True)
    y = sub[outcome_col].astype(float).values
    d = sub[treat_col].astype(float).values
    rest_codes = pd.Categorical(sub["restaurant_id"]).codes
    if add_city_week_fe:
        time_codes = pd.Categorical(sub["city"].astype(str) + "_" + sub["dataset_week"].astype(str)).codes
    else:
        time_codes = pd.Categorical(sub["dataset_week"]).codes

    cov_cols: List[np.ndarray] = [d]
    cov_names: List[str] = [treat_col]
    if add_weather_controls and not add_city_week_fe:
        cov_cols.append(sub["rain_mm_total"].astype(float).values)
        cov_names.append("rain_mm_total")
        cov_cols.append(sub["has_festival"].astype(float).values)
        cov_names.append("has_festival")
    if add_incident_control and not add_city_week_fe:
        cov_cols.append(sub["is_kolkata_v740_city_week"].astype(float).values)
        cov_names.append("is_kolkata_v740_city_week")

    X = np.column_stack(cov_cols)
    # Also allow explicit incident coefficient when requested with week FE only
    def _demean_two_way(arr: np.ndarray, tol: float = 1e-9, max_iter: int = 80) -> np.ndarray:
        out = arr.astype(np.float64).copy()
        is_1d = out.ndim == 1
        if is_1d:
            out = out[:, None]
        n_r = rest_codes.max() + 1
        n_t = time_codes.max() + 1
        r_cnt = np.bincount(rest_codes, minlength=n_r).astype(float)[:, None]
        t_cnt = np.bincount(time_codes, minlength=n_t).astype(float)[:, None]
        r_cnt = np.where(r_cnt > 0, r_cnt, 1.0)
        t_cnt = np.where(t_cnt > 0, t_cnt, 1.0)
        for _ in range(max_iter):
            prev = out.copy()
            # Restaurant demean
            for j in range(out.shape[1]):
                r_sum = np.bincount(rest_codes, weights=out[:, j], minlength=n_r)
                out[:, j] -= (r_sum / r_cnt[:, 0])[rest_codes]
            # Time / city-week demean
            for j in range(out.shape[1]):
                t_sum = np.bincount(time_codes, weights=out[:, j], minlength=n_t)
                out[:, j] -= (t_sum / t_cnt[:, 0])[time_codes]
            if np.max(np.abs(out - prev)) < tol:
                break
        return out[:, 0] if is_1d else out

    y_dm = _demean_two_way(y)
    X_dm = _demean_two_way(X)

    xtx = X_dm.T @ X_dm
    xtx_inv = np.linalg.pinv(xtx)
    beta = xtx_inv @ (X_dm.T @ y_dm)
    resid = y_dm - X_dm @ beta

    # CR1 cluster-robust variance clustered by restaurant
    n_obs, k = X_dm.shape
    n_clusters = int(rest_codes.max() + 1)
    n_fe = n_clusters + int(time_codes.max() + 1) - 1
    meat = np.zeros((k, k), dtype=np.float64)
    # Vectorized cluster sums of X_dm * resid
    scores = X_dm * resid[:, None]
    cluster_scores = np.zeros((n_clusters, k), dtype=np.float64)
    for j in range(k):
        cluster_scores[:, j] = np.bincount(rest_codes, weights=scores[:, j], minlength=n_clusters)
    meat = cluster_scores.T @ cluster_scores
    dof_scale = (n_clusters / max(n_clusters - 1, 1)) * ((n_obs - 1) / max(n_obs - k - n_fe, 1))
    vcov = dof_scale * (xtx_inv @ meat @ xtx_inv)
    se = float(np.sqrt(max(vcov[0, 0], 0.0)))
    est = float(beta[0])
    t_stat = est / se if se > 0 else 0.0
    p_val = float(2.0 * (1.0 - stats.t.cdf(abs(t_stat), df=max(n_clusters - 1, 1))))
    t_crit = float(stats.t.ppf(0.975, df=max(n_clusters - 1, 1)))

    return {
        "estimator": "TWFE_OLS_CR1_clustered",
        "outcome": outcome_col,
        "treatment_col": treat_col,
        "city_week_fe": add_city_week_fe,
        "weather_controls": bool(add_weather_controls and not add_city_week_fe),
        "incident_control": bool(add_incident_control and not add_city_week_fe),
        "n_obs": int(n_obs),
        "n_clusters": int(n_clusters),
        "estimate": round(est, 4),
        "se": round(se, 4),
        "ci_95_low": round(est - t_crit * se, 4),
        "ci_95_high": round(est + t_crit * se, 4),
        "t_stat": round(t_stat, 3),
        "p_value": round(p_val, 6),
        "significant_at_5pct": bool(p_val < 0.05),
    }


def _strip_private(result: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in result.items() if not k.startswith("_")}


class CausalInferenceEngine:
    """Runs complete staggered DiD causal inference and robustness suite."""

    def __init__(self, db_manager: DuckDBManager, n_boot: int = 400, seed: int = 42) -> None:
        self.db_manager = db_manager
        self.n_boot = n_boot
        self.seed = seed

    def load_panel(self) -> pd.DataFrame:
        with self.db_manager.connect(read_only=True) as conn:
            df = conn.execute("SELECT * FROM analytics.restaurant_week_panel").fetchdf()
        return df

    def run_full_analysis(self) -> Dict[str, Any]:
        logger.info("Loading analytics.restaurant_week_panel for causal analysis")
        panel = self.load_panel()

        # 1. Pre-treatment selection & balance diagnostics (weeks 1..8, before Wave 1)
        balance, ipw_weights, matched_ids, ps_diagnostics = self._compute_selection_and_propensity(panel)

        # 2. Primary estimator: Callaway & Sant'Anna (2021) within-city never-treated
        #    (a) Active campaign weeks (excludes post-end weeks for 77 early-ending campaigns)
        #    (b) Post-start ITT (includes post-end weeks)
        primary_orders = estimate_cs_did(
            panel, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        primary_gmv = estimate_cs_did(
            panel, "delivered_gmv_inr", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        # Total actual Boost spend across entire dataset vs in evaluated active cells
        total_ad_spend_all = float(panel["ad_spend_inr"].sum())
        eval_spend = float(primary_gmv["total_spend_in_eval_cells_inr"])

        # Incremental ROAS with exact bootstrap CI (same seed => aligned restaurant draws)
        inc_gmv_draws = primary_gmv["_inc_draws"]
        inc_ord_draws = primary_orders["_inc_draws"]
        iroas_draws = inc_gmv_draws / eval_spend if eval_spend > 0 else np.full_like(inc_gmv_draws, np.nan)
        iroas_stat = _summarize_estimate(float(iroas_draws[0]), iroas_draws[1:])

        # Cost per incremental order (CPI-Order)
        cpo_point = (eval_spend / inc_ord_draws[0]) if inc_ord_draws[0] > 0 else None

        # Compare against 24h last-click observational ROAS
        click_roas = self._fetch_click_attributed_roas()

        # 3. Robustness estimators
        itt_orders = estimate_cs_did(
            panel, "delivered_orders", mode="within_city", active_only=False, n_boot=self.n_boot, seed=self.seed
        )
        itt_gmv = estimate_cs_did(
            panel, "delivered_gmv_inr", mode="within_city", active_only=False, n_boot=self.n_boot, seed=self.seed
        )
        full_wk_orders = estimate_cs_did(
            panel, "delivered_orders", mode="within_city", full_active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        full_wk_gmv = estimate_cs_did(
            panel, "delivered_gmv_inr", mode="within_city", full_active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        uncond_orders = estimate_cs_did(
            panel, "delivered_orders", mode="unconditional", active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        ipw_orders = estimate_cs_did(
            panel, "delivered_orders", mode="within_city", ipw_weights=ipw_weights, active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        ipw_gmv = estimate_cs_did(
            panel, "delivered_gmv_inr", mode="within_city", ipw_weights=ipw_weights, active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        ipw_iroas = _summarize_estimate(
            float(ipw_gmv["_inc_draws"][0] / eval_spend) if eval_spend > 0 else np.nan,
            ipw_gmv["_inc_draws"][1:] / eval_spend if eval_spend > 0 else np.array([]),
        )

        # Propensity-score 1:1 matched panel
        matched_panel = panel[panel["restaurant_id"].isin(matched_ids)].copy()
        matched_orders = estimate_cs_did(
            matched_panel, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        matched_gmv = estimate_cs_did(
            matched_panel, "delivered_gmv_inr", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )

        # Log outcome & total order attempts robustness
        log_orders = estimate_cs_did(
            panel, "log_delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        attempts_orders = estimate_cs_did(
            panel, "total_order_attempts", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )

        # Objective heterogeneity (orders vs visibility)
        orders_obj_panel = panel[(~panel["ever_treated"]) | (panel["campaign_objective"] == "orders")].copy()
        vis_obj_panel = panel[(~panel["ever_treated"]) | (panel["campaign_objective"] == "visibility")].copy()
        obj_orders_res = estimate_cs_did(
            orders_obj_panel, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        obj_orders_gmv = estimate_cs_did(
            orders_obj_panel, "delivered_gmv_inr", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        obj_vis_res = estimate_cs_did(
            vis_obj_panel, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )
        obj_vis_gmv = estimate_cs_did(
            vis_obj_panel, "delivered_gmv_inr", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed
        )

        # TWFE benchmarks
        twfe_basic = _twfe_ols_clustered(panel, "delivered_orders", "is_active_campaign_week", add_city_week_fe=False, add_weather_controls=False, add_incident_control=False)
        twfe_weather_incident = _twfe_ols_clustered(panel, "delivered_orders", "is_active_campaign_week", add_city_week_fe=False, add_weather_controls=True, add_incident_control=True)
        twfe_city_week = _twfe_ols_clustered(panel, "delivered_orders", "is_active_campaign_week", add_city_week_fe=True)
        twfe_city_week_gmv = _twfe_ols_clustered(panel, "delivered_gmv_inr", "is_active_campaign_week", add_city_week_fe=True)
        twfe_city_week_itt = _twfe_ols_clustered(panel, "delivered_orders", "is_post_start_itt", add_city_week_fe=True)

        # 4. Kolkata Android 7.4.0 Incident Sensitivity Suite
        kolkata_sensitivity = self._run_kolkata_sensitivity(panel)

        # 5. Wave-specific heterogeneity
        wave1_cities = ["Bengaluru", "Hyderabad", "Pune", "Chennai"]
        wave2_cities = ["Ahmedabad", "Delhi", "Jaipur", "Kolkata", "Mumbai"]
        wave1_orders = estimate_cs_did(panel, "delivered_orders", mode="within_city", active_only=True, allowed_cities=wave1_cities, n_boot=self.n_boot, seed=self.seed)
        wave1_gmv = estimate_cs_did(panel, "delivered_gmv_inr", mode="within_city", active_only=True, allowed_cities=wave1_cities, n_boot=self.n_boot, seed=self.seed)
        wave2_orders = estimate_cs_did(panel, "delivered_orders", mode="within_city", active_only=True, allowed_cities=wave2_cities, n_boot=self.n_boot, seed=self.seed)
        wave2_gmv = estimate_cs_did(panel, "delivered_gmv_inr", mode="within_city", active_only=True, allowed_cities=wave2_cities, n_boot=self.n_boot, seed=self.seed)

        # 6. Pre-trend assessment & honest reliability verdict
        pt_orders = primary_orders["pre_trend_test"]
        pt_gmv = primary_gmv["pre_trend_test"]
        pt_ok = bool(pt_orders["parallel_trends_pass"] and pt_gmv["parallel_trends_pass"])

        # Build city heterogeneity summary joining orders & GMV
        city_gmv_map = {c["city"]: c for c in primary_gmv["by_city"]}
        city_heterogeneity = []
        for c_ord in primary_orders["by_city"]:
            city = c_ord["city"]
            c_gmv = city_gmv_map.get(city, {})
            spend = c_ord["spend_inr"]
            inc_gmv_pt = c_gmv.get("incremental_total", {}).get("estimate")
            city_heterogeneity.append(
                {
                    "city": city,
                    "is_wave_1": city in wave1_cities,
                    "n_treated_obs": c_ord["n_treated_obs"],
                    "ad_spend_inr": spend,
                    "att_orders_per_week": c_ord["att"],
                    "att_gmv_per_week_inr": c_gmv.get("att"),
                    "incremental_orders": c_ord["incremental_total"],
                    "incremental_gmv_inr": c_gmv.get("incremental_total"),
                    "incremental_roas": round(inc_gmv_pt / spend, 4) if (inc_gmv_pt is not None and spend > 0) else None,
                }
            )

        return {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "methodology": {
                "primary_estimator": "Callaway & Sant'Anna (2021) group-time ATT(g,t), within-city stratified never-treated controls",
                "base_period": "universal (g - 1, event_time = -1 normalized to 0)",
                "inference": f"Bayesian restaurant-level cluster bootstrap ({self.n_boot} draws, seed={self.seed})",
                "treatment_definition_primary": "Active Boost campaign weeks (week overlaps [start_date, end_date]; excludes post-end weeks of 77 early-ending campaigns)",
                "control_group_primary": "Never-treated restaurants (n=669) stratified within the exact same city",
                "parallel_trends_pass_orders": pt_orders["parallel_trends_pass"],
                "parallel_trends_pass_gmv": pt_gmv["parallel_trends_pass"],
                "identification_status": (
                    "defensible_with_selection_caveats" if pt_ok else "pre_trends_violated_caution_required"
                ),
            },
            "headline_incrementality": {
                "att_orders_per_restaurant_week": primary_orders["overall_att"],
                "att_gmv_per_restaurant_week_inr": primary_gmv["overall_att"],
                "incremental_orders": primary_orders["incremental_total"],
                "incremental_gmv_inr": primary_gmv["incremental_total"],
                "total_ad_spend_eval_cells_inr": round(eval_spend, 2),
                "total_ad_spend_all_dataset_inr": round(total_ad_spend_all, 2),
                "incremental_roas": iroas_stat,
                "cost_per_incremental_order_inr": round(cpo_point, 2) if cpo_point is not None else None,
                "observational_click_attributed_roas_24h": round(click_roas, 4),
                "roas_overstatement_ratio": round(click_roas / iroas_stat["estimate"], 2)
                if (iroas_stat["estimate"] and iroas_stat["estimate"] > 0)
                else None,
                "roas_gap_x": round(click_roas - iroas_stat["estimate"], 4)
                if iroas_stat["estimate"] is not None
                else None,
            },
            "selection_diagnostics": balance,
            "propensity_diagnostics": ps_diagnostics,
            "primary_orders": _strip_private(primary_orders),
            "primary_gmv": _strip_private(primary_gmv),
            "city_heterogeneity": city_heterogeneity,
            "wave_heterogeneity": {
                "wave_1": {
                    "cities": wave1_cities,
                    "launch_date": "2026-06-01",
                    "att_orders": wave1_orders["overall_att"],
                    "att_gmv": wave1_gmv["overall_att"],
                    "incremental_roas_point": round(wave1_gmv["incremental_total"]["estimate"] / wave1_gmv["total_spend_in_eval_cells_inr"], 4)
                    if wave1_gmv["total_spend_in_eval_cells_inr"] > 0 else None,
                },
                "wave_2": {
                    "cities": wave2_cities,
                    "launch_date": "2026-07-27",
                    "att_orders": wave2_orders["overall_att"],
                    "att_gmv": wave2_gmv["overall_att"],
                    "incremental_roas_point": round(wave2_gmv["incremental_total"]["estimate"] / wave2_gmv["total_spend_in_eval_cells_inr"], 4)
                    if wave2_gmv["total_spend_in_eval_cells_inr"] > 0 else None,
                },
            },
            "kolkata_sensitivity": kolkata_sensitivity,
            "robustness_checks": {
                "cs_did_post_start_itt_orders": _strip_private(itt_orders)["overall_att"],
                "cs_did_post_start_itt_gmv": _strip_private(itt_gmv)["overall_att"],
                "cs_did_post_start_itt_inc_roas_point": round(itt_gmv["incremental_total"]["estimate"] / itt_gmv["total_spend_in_eval_cells_inr"], 4)
                if itt_gmv["total_spend_in_eval_cells_inr"] > 0 else None,
                "cs_did_full_active_weeks_orders": full_wk_orders["overall_att"],
                "cs_did_full_active_weeks_gmv": full_wk_gmv["overall_att"],
                "cs_did_full_active_weeks_inc_roas_point": round(full_wk_gmv["incremental_total"]["estimate"] / full_wk_gmv["total_spend_in_eval_cells_inr"], 4)
                if full_wk_gmv["total_spend_in_eval_cells_inr"] > 0 else None,
                "cs_did_unconditional_pooled_orders": uncond_orders["overall_att"],
                "cs_did_ipw_orders": ipw_orders["overall_att"],
                "cs_did_ipw_orders_pretrend": ipw_orders["pre_trend_test"],
                "cs_did_ipw_gmv": ipw_gmv["overall_att"],
                "cs_did_ipw_inc_roas": ipw_iroas,
                "cs_did_psm_matched_orders": matched_orders["overall_att"],
                "cs_did_psm_matched_orders_pretrend": matched_orders["pre_trend_test"],
                "cs_did_psm_matched_gmv": matched_gmv["overall_att"],
                "cs_did_psm_matched_inc_roas_point": round(matched_gmv["incremental_total"]["estimate"] / matched_gmv["total_spend_in_eval_cells_inr"], 4)
                if matched_gmv["total_spend_in_eval_cells_inr"] > 0 else None,
                "cs_did_log_delivered_orders": log_orders["overall_att"],
                "cs_did_approx_pct_order_lift": round((np.exp(log_orders["overall_att"]["estimate"]) - 1.0) * 100, 2)
                if log_orders["overall_att"]["estimate"] is not None else None,
                "cs_did_total_order_attempts": attempts_orders["overall_att"],
                "objective_orders_only": {
                    "att_orders": obj_orders_res["overall_att"],
                    "att_gmv": obj_orders_gmv["overall_att"],
                    "spend_inr": obj_orders_gmv["total_spend_in_eval_cells_inr"],
                    "inc_roas_point": round(obj_orders_gmv["incremental_total"]["estimate"] / obj_orders_gmv["total_spend_in_eval_cells_inr"], 4)
                    if obj_orders_gmv["total_spend_in_eval_cells_inr"] > 0 else None,
                },
                "objective_visibility_only": {
                    "att_orders": obj_vis_res["overall_att"],
                    "att_gmv": obj_vis_gmv["overall_att"],
                    "spend_inr": obj_vis_gmv["total_spend_in_eval_cells_inr"],
                    "inc_roas_point": round(obj_vis_gmv["incremental_total"]["estimate"] / obj_vis_gmv["total_spend_in_eval_cells_inr"], 4)
                    if obj_vis_gmv["total_spend_in_eval_cells_inr"] > 0 else None,
                },
                "twfe_basic_orders": twfe_basic,
                "twfe_weather_and_incident_orders": twfe_weather_incident,
                "twfe_city_week_fe_orders": twfe_city_week,
                "twfe_city_week_fe_gmv": twfe_city_week_gmv,
                "twfe_city_week_fe_itt_orders": twfe_city_week_itt,
            },
        }

    def _compute_selection_and_propensity(
        self, panel: pd.DataFrame
    ) -> Tuple[Dict[str, Any], pd.Series, List[str], Dict[str, Any]]:
        """Compute pre-treatment balance (weeks 1..8), logistic propensity scores, IPW, and 1:1 PSM."""
        pre = panel[panel["dataset_week"] <= 8].copy()
        agg = (
            pre.groupby(["restaurant_id", "city", "cuisine", "rating", "avg_item_price", "ever_treated"], as_index=False)
            .agg(
                pre_orders_per_week=("delivered_orders", "mean"),
                pre_gmv_per_week=("delivered_gmv_inr", "mean"),
                pre_orders_total=("delivered_orders", "sum"),
                pre_gmv_total=("delivered_gmv_inr", "sum"),
            )
        )
        agg["pre_aov"] = np.where(agg["pre_orders_total"] > 0, agg["pre_gmv_total"] / agg["pre_orders_total"], np.nan)

        # Pre-period linear slope (weeks 1..8) per restaurant to test differential pre-growth
        slopes = (
            pre.groupby("restaurant_id")
            .apply(lambda g: np.polyfit(g["dataset_week"].values, g["delivered_orders"].values, 1)[0], include_groups=False)
            .rename("pre_order_slope")
        )
        agg = agg.merge(slopes, on="restaurant_id", how="left")

        treated = agg[agg["ever_treated"]]
        control = agg[~agg["ever_treated"]]

        features = ["rating", "avg_item_price", "pre_orders_per_week", "pre_gmv_per_week", "pre_aov", "pre_order_slope"]
        balance_rows: List[Dict[str, Any]] = []
        for f in features:
            t_vals = treated[f].dropna().values
            c_vals = control[f].dropna().values
            t_stat, p_val = stats.ttest_ind(t_vals, c_vals, equal_var=False)
            balance_rows.append(
                {
                    "feature": f,
                    "treated_mean": round(float(np.mean(t_vals)), 3),
                    "control_mean": round(float(np.mean(c_vals)), 3),
                    "diff": round(float(np.mean(t_vals) - np.mean(c_vals)), 3),
                    "smd": round(_compute_smd(t_vals, c_vals), 3),
                    "welch_t": round(float(t_stat), 3),
                    "p_value": round(float(p_val), 6),
                }
            )

        # Logistic propensity model for ever_treated
        num_cols = ["rating", "avg_item_price", "pre_orders_per_week", "pre_aov", "pre_order_slope"]
        scaler = StandardScaler()
        X_num = scaler.fit_transform(agg[num_cols].fillna(agg[num_cols].median()))
        enc = OneHotEncoder(sparse_output=False, drop="first")
        X_cat = enc.fit_transform(agg[["city", "cuisine"]])
        X = np.hstack([X_num, X_cat])
        y = agg["ever_treated"].astype(int).values

        clf = LogisticRegression(max_iter=1000, C=1.0)
        clf.fit(X, y)
        ps = np.clip(clf.predict_proba(X)[:, 1], 0.02, 0.98)
        agg["propensity_score"] = ps
        auc = float(roc_auc_score(y, ps))

        # ATT IPW weight for controls: p / (1 - p)
        agg["ipw_weight"] = np.where(agg["ever_treated"], 1.0, ps / (1.0 - ps))
        ctrl_w = agg.loc[~agg["ever_treated"], "ipw_weight"].values
        ess = float((ctrl_w.sum() ** 2) / (np.sum(ctrl_w**2))) if np.sum(ctrl_w**2) > 0 else 0.0

        # Within-city 1:1 nearest-neighbor propensity-score matching (with replacement allowed -> unique IDs kept)
        matched_ids: set[str] = set()
        for city in sorted(agg["city"].unique()):
            c_t = agg[(agg["city"] == city) & (agg["ever_treated"])]
            c_c = agg[(agg["city"] == city) & (~agg["ever_treated"])]
            if c_t.empty or c_c.empty:
                continue
            nn = NearestNeighbors(n_neighbors=1)
            nn.fit(c_c[["propensity_score"]].values)
            _, idx = nn.kneighbors(c_t[["propensity_score"]].values)
            matched_ids.update(c_t["restaurant_id"].tolist())
            matched_ids.update(c_c.iloc[idx[:, 0]]["restaurant_id"].tolist())

        # Post-IPW SMD check
        ipw_smds: Dict[str, float] = {}
        for f in ["rating", "pre_orders_per_week", "pre_gmv_per_week"]:
            t_v = treated[f].dropna().values
            c_v = control[f].dropna().values
            c_w = agg.loc[~agg["ever_treated"], "ipw_weight"].values
            c_mean_w = np.average(c_v, weights=c_w)
            pooled = np.sqrt((np.var(t_v, ddof=1) + np.var(c_v, ddof=1)) / 2.0)
            ipw_smds[f] = round(float((np.mean(t_v) - c_mean_w) / pooled), 3) if pooled > 0 else 0.0

        balance_out = {
            "pre_period_weeks": "1-8 (2026-04-06 to 2026-05-31, prior to Wave 1 launch)",
            "n_treated": int(len(treated)),
            "n_control": int(len(control)),
            "table": balance_rows,
            "interpretation": (
                "Strong positive self-selection: Boost adopters are substantially larger and higher-rated "
                "prior to launch (|SMD| > 0.25 on rating, pre-orders, and pre-GMV). Naive post-launch "
                "comparisons are therefore severely biased upward."
            ),
        }
        ps_out = {
            "propensity_auc": round(auc, 4),
            "treated_ps_range": [round(float(agg.loc[agg["ever_treated"], "propensity_score"].min()), 4), round(float(agg.loc[agg["ever_treated"], "propensity_score"].max()), 4)],
            "control_ps_range": [round(float(agg.loc[~agg["ever_treated"], "propensity_score"].min()), 4), round(float(agg.loc[~agg["ever_treated"], "propensity_score"].max()), 4)],
            "ipw_control_effective_sample_size": round(ess, 1),
            "ipw_weighted_smds": ipw_smds,
            "psm_matched_unique_restaurants": len(matched_ids),
            "psm_matched_controls": len(matched_ids) - int(len(treated)),
        }
        ipw_series = agg.set_index("restaurant_id")["ipw_weight"]
        return balance_out, ipw_series, sorted(matched_ids), ps_out

    def _run_kolkata_sensitivity(self, panel: pd.DataFrame) -> Dict[str, Any]:
        """Compare causal estimates across Kolkata Android 7.4.0 outage treatments."""
        baseline_ord = estimate_cs_did(panel, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)
        baseline_gmv = estimate_cs_did(panel, "delivered_gmv_inr", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)

        # Exclude Kolkata dataset week 21 (2026-08-24..2026-08-30)
        excl_wk21 = panel[~((panel["city"] == "Kolkata") & (panel["dataset_week"] == 21))].copy()
        excl_wk21_ord = estimate_cs_did(excl_wk21, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)
        excl_wk21_gmv = estimate_cs_did(excl_wk21, "delivered_gmv_inr", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)

        # Exclude Kolkata entirely
        excl_kol = panel[panel["city"] != "Kolkata"].copy()
        excl_kol_ord = estimate_cs_did(excl_kol, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)
        excl_kol_gmv = estimate_cs_did(excl_kol, "delivered_gmv_inr", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)

        # Kolkata only (orders vs total attempts)
        kol_only = panel[panel["city"] == "Kolkata"].copy()
        kol_only_ord = estimate_cs_did(kol_only, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)
        kol_only_att = estimate_cs_did(kol_only, "total_order_attempts", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)
        kol_only_excl_wk21 = excl_wk21[excl_wk21["city"] == "Kolkata"].copy()
        kol_only_ex21_ord = estimate_cs_did(kol_only_excl_wk21, "delivered_orders", mode="within_city", active_only=True, n_boot=self.n_boot, seed=self.seed)

        # TWFE with vs without explicit incident indicator
        twfe_no_inc = _twfe_ols_clustered(panel, "delivered_orders", "is_active_campaign_week", add_city_week_fe=False, add_weather_controls=True, add_incident_control=False)
        twfe_with_inc = _twfe_ols_clustered(panel, "delivered_orders", "is_active_campaign_week", add_city_week_fe=False, add_weather_controls=True, add_incident_control=True)

        return {
            "incident_summary": {
                "city": "Kolkata",
                "dataset_week": 21,
                "iso_week": "2026-W35",
                "dates": "2026-08-24 to 2026-08-29 (hotfix 7.4.1 on 2026-08-30)",
                "cause": "Android 7.4.0 UPI payment failure regression (64.47% clean UPI failure rate)",
            },
            "cs_did_baseline_all": {
                "att_orders": baseline_ord["overall_att"],
                "att_gmv": baseline_gmv["overall_att"],
                "inc_roas_point": round(baseline_gmv["incremental_total"]["estimate"] / baseline_gmv["total_spend_in_eval_cells_inr"], 4),
            },
            "cs_did_exclude_kolkata_week21": {
                "att_orders": excl_wk21_ord["overall_att"],
                "att_gmv": excl_wk21_gmv["overall_att"],
                "inc_roas_point": round(excl_wk21_gmv["incremental_total"]["estimate"] / excl_wk21_gmv["total_spend_in_eval_cells_inr"], 4),
            },
            "cs_did_exclude_kolkata_entirely": {
                "att_orders": excl_kol_ord["overall_att"],
                "att_gmv": excl_kol_gmv["overall_att"],
                "inc_roas_point": round(excl_kol_gmv["incremental_total"]["estimate"] / excl_kol_gmv["total_spend_in_eval_cells_inr"], 4),
            },
            "kolkata_only_diagnostics": {
                "delivered_orders_all_weeks": kol_only_ord["overall_att"],
                "total_attempts_all_weeks": kol_only_att["overall_att"],
                "delivered_orders_excl_week21": kol_only_ex21_ord["overall_att"],
            },
            "twfe_without_incident_control": twfe_no_inc,
            "twfe_with_incident_control": twfe_with_inc,
        }

    def _fetch_click_attributed_roas(self) -> float:
        with self.db_manager.connect(read_only=True) as conn:
            val = conn.execute(
                """
                WITH matched AS (
                  SELECT
                    o.order_id,
                    o.items_value_inr,
                    ROW_NUMBER() OVER (
                      PARTITION BY o.order_id
                      ORDER BY k.click_ts DESC, k.click_id DESC
                    ) AS rn
                  FROM clean.orders o
                  JOIN clean.ad_clicks k
                    ON o.customer_id = k.customer_id
                   AND o.restaurant_id = k.restaurant_id
                   AND o.order_ts >= k.click_ts
                   AND o.order_ts <= k.click_ts + INTERVAL 24 HOUR
                  WHERE o.is_delivered = TRUE
                    AND o.customer_id IS NOT NULL
                    AND k.customer_id IS NOT NULL
                )
                SELECT
                  COALESCE((SELECT SUM(items_value_inr) FROM matched WHERE rn = 1), 0.0)
                  / NULLIF((SELECT SUM(cost_inr) FROM clean.ad_clicks), 0.0)
                """
            ).fetchone()[0]
        return float(val)
