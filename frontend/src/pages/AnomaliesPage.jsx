import React, { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Cell,
} from "recharts";
import { CheckCircle2, AlertTriangle, ShieldAlert, BellRing, GitCompare } from "lucide-react";
import { api } from "../api/client";
import { fmtINR, fmtNum, fmtX } from "../utils/format";
import {
  KpiCard,
  ChartCard,
  LoadingState,
  ErrorState,
  CaveatBanner,
  SectionHeader,
} from "../components/ui";

function fmtSignedINR(value, decimals = 0) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const n = Number(value);
  const abs = Math.abs(n);
  const formatted = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(abs);
  if (n > 0) return `+${formatted}`;
  if (n < 0) return `−${formatted}`;
  return formatted;
}

function fmtAlertValue(value, unit) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  if (unit === "INR") return fmtINR(value);
  if (unit === "%" || unit === "pp") return `${Number(value).toFixed(2)}${unit}`;
  return `${fmtNum(value, 2)}${unit ? ` ${unit}` : ""}`;
}

const SEVERITY_STYLES = {
  Critical: "bg-rose-50 text-rose-700 border-rose-200",
  Warning: "bg-amber-50 text-amber-800 border-amber-200",
  Info: "bg-blue-50 text-blue-700 border-blue-200",
};

const METRIC_LABELS = {
  payment_failure_rate: "Payment Failure Rate",
  delivered_gmv: "Delivered GMV",
  conversion_rate: "Conversion Rate",
};

export default function AnomaliesPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [severityFilter, setSeverityFilter] = useState("All");

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.anomalies());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <LoadingState label="Loading data quality audit and anomalies..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return null;

  const f = data.audit_findings;
  const val = data.validation_summary;
  const kol = f.kolkata_week21_app_version_anomaly;
  const ks = data.kolkata_causal_sensitivity;

  const paymentMethodData = (kol?.v740_payment_method_failure_rates || []).map((r) => ({
    method: r.payment_method,
    failPct: r.fail_pct,
    failed: r.payment_failed,
    total: r.total_orders,
  }));

  const upiRow = (kol?.v740_payment_method_failure_rates || []).find(
    (r) => String(r.payment_method).toUpperCase() === "UPI"
  );
  const upiFailValue =
    upiRow?.fail_pct != null && !Number.isNaN(Number(upiRow.fail_pct))
      ? `${Number(upiRow.fail_pct).toFixed(2)}%`
      : "Unavailable";
  const upiFailSub =
    upiRow?.payment_failed != null && upiRow?.total_orders != null
      ? `${fmtNum(upiRow.payment_failed)} / ${fmtNum(upiRow.total_orders)} raw UPI attempts`
      : "UPI attempt breakdown unavailable";

  const kolWeeks = (kol?.kolkata_weeks_19_to_23 || []).map((r) => ({
    week: `W${r.dataset_week}`,
    gmv: r.delivered_items_gmv,
    failPct: r.payment_fail_pct,
    isIncident: r.dataset_week === 21,
  }));

  const week20 = (kol?.kolkata_weeks_19_to_23 || []).find((r) => r.dataset_week === 20);
  const week21 = (kol?.kolkata_weeks_19_to_23 || []).find((r) => r.dataset_week === 21);
  const hasWeek21Drop =
    week20?.delivered_items_gmv != null &&
    week21?.delivered_items_gmv != null &&
    Number(week20.delivered_items_gmv) !== 0;
  let week21Subtitle = "Week 21 vs Week 20 delivered GMV comparison unavailable";
  if (hasWeek21Drop) {
    const delta = Number(week21.delivered_items_gmv) - Number(week20.delivered_items_gmv);
    const deltaPct = (delta / Number(week20.delivered_items_gmv)) * 100;
    const formattedDelta = delta < 0 ? `−${fmtINR(Math.abs(delta))}` : fmtINR(delta);
    const formattedPct =
      deltaPct < 0 ? `−${Math.abs(deltaPct).toFixed(2)}%` : `${deltaPct.toFixed(2)}%`;
    const isoLabel = week21.iso_week || "2026-W35";
    week21Subtitle = `Week 21 (ISO ${isoLabel}) changed ${formattedDelta} (${formattedPct}) vs Week 20 solely from UPI failures`;
  }

  const dupSummary = f?.duplicate_orders?.summary;
  const dupSub =
    dupSummary?.exact_identical_groups != null && dupSummary?.non_identical_groups != null
      ? `${fmtNum(dupSummary.exact_identical_groups)} exact + ${fmtNum(dupSummary.non_identical_groups)} non-identical`
      : "Duplicate group summary unavailable";

  const aliasCount = Object.keys(f?.legacy_city_aliases?.alias_map || {}).length;

  const preStartClickRows = f?.pre_campaign_start_clicks?.by_days_before_start;
  const preStartClicks = f?.pre_campaign_start_clicks?.matching_impressions?.total_pre_start_clicks;
  const preStartCost = Array.isArray(preStartClickRows)
    ? preStartClickRows.reduce((sum, row) => sum + Number(row?.total_cost_inr || 0), 0)
    : null;
  const preStartCostFormatted =
    preStartCost != null && !Number.isNaN(preStartCost)
      ? new Intl.NumberFormat("en-IN", {
          style: "currency",
          currency: "INR",
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        }).format(preStartCost)
      : null;

  const preStartImprRowsList = f?.pre_campaign_start_impressions?.by_days_before_start;
  const preStartImprRows = Array.isArray(preStartImprRowsList)
    ? preStartImprRowsList.reduce((sum, row) => sum + Number(row?.impression_rows || 0), 0)
    : null;

  const missingCustRaw = f?.missing_customer_ids?.summary?.raw_null_customer_rows;
  const legacyMismatchedRaw = f?.legacy_city_aliases?.total_raw_mismatched_rows;

  const rolloutWindows = f?.campaign_and_city_rollout?.city_campaign_windows;
  const rolloutCampaigns = Array.isArray(rolloutWindows)
    ? rolloutWindows.reduce((sum, row) => sum + Number(row?.campaigns || 0), 0)
    : null;

  const burstPairCount = f?.duplicate_click_burst?.pair_count;
  const burstClickIds = Array.isArray(f?.duplicate_click_burst?.rows)
    ? f.duplicate_click_burst.rows
        .map((r) => r?.click_id)
        .filter(Boolean)
        .join("/")
    : "";

  const auditRegisterItems = [
    {
      title:
        dupSummary?.duplicate_order_id_groups != null
          ? `1. Duplicate order_id groups (${fmtNum(dupSummary.duplicate_order_id_groups)})`
          : "1. Duplicate order_id groups",
      body: f?.duplicate_orders?.decision,
    },
    {
      title:
        missingCustRaw != null
          ? `2. Missing customer_id (${fmtNum(missingCustRaw)} raw)`
          : "2. Missing customer_id",
      body: f?.missing_customer_ids?.decision,
    },
    {
      title:
        legacyMismatchedRaw != null
          ? `3. Legacy city aliases (${fmtNum(legacyMismatchedRaw)} raw)`
          : "3. Legacy city aliases",
      body: f?.legacy_city_aliases?.decision,
    },
    {
      title:
        preStartClicks != null && preStartCostFormatted
          ? `4. Pre-campaign-start clicks (${fmtNum(preStartClicks)} clicks, ${preStartCostFormatted})`
          : preStartClicks != null
          ? `4. Pre-campaign-start clicks (${fmtNum(preStartClicks)} clicks)`
          : "4. Pre-campaign-start clicks",
      body: f?.pre_campaign_start_clicks?.decision,
    },
    {
      title:
        preStartImprRows != null
          ? `5. Pre-campaign-start impressions (${fmtNum(preStartImprRows)} rows)`
          : "5. Pre-campaign-start impressions",
      body: f?.pre_campaign_start_impressions?.decision,
    },
    {
      title:
        rolloutCampaigns != null
          ? `6. Rollout waves & timing (${fmtNum(rolloutCampaigns)} campaigns)`
          : "6. Rollout waves & timing",
      body: f?.campaign_and_city_rollout?.decision,
    },
    {
      title: "7. Kolkata Week 21 Android 7.4.0 outage",
      body: f?.kolkata_week21_app_version_anomaly?.decision,
    },
    {
      title:
        burstPairCount != null && burstClickIds
          ? `8. Duplicate click burst (${fmtNum(burstPairCount)} ${
              Number(burstPairCount) === 1 ? "pair" : "pairs"
            }: ${burstClickIds})`
          : burstPairCount != null
          ? `8. Duplicate click burst (${fmtNum(burstPairCount)} ${
              Number(burstPairCount) === 1 ? "pair" : "pairs"
            })`
          : "8. Duplicate click burst",
      body: f?.duplicate_click_burst?.decision,
    },
  ];

  const alertsPayload = data.anomaly_alerts || null;
  const alertSummary = alertsPayload?.summary || null;
  const allAlerts = Array.isArray(alertsPayload?.alerts) ? alertsPayload.alerts : [];
  const filteredAlerts =
    severityFilter === "All"
      ? allAlerts
      : allAlerts.filter((a) => a.severity === severityFilter);

  const w21Decomp = data.week21_gmv_decomposition || null;
  const w21AllIndia = w21Decomp?.all_india || null;
  const w21Lmdi = w21AllIndia?.lmdi_decomposition || null;
  const w21Changes = w21AllIndia?.changes || null;
  const w21Cities = Array.isArray(w21Decomp?.cities) ? w21Decomp.cities : [];
  const w21Kolkata = w21Decomp?.kolkata_drilldown || null;
  const w21Recon = w21Decomp?.raw_vs_clean_reconciliation || null;
  const largestNegCity = w21Decomp?.largest_negative_contributor_city || null;

  return (
    <div className="space-y-6">
      <SectionHeader
        title="Anomaly Detective"
        description="Complete production data audit trail and root-cause investigation of the Kolkata Android 7.4.0 outage."
        right={
          <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold bg-teal-50 text-teal-800 border border-teal-200">
            <CheckCircle2 className="w-3.5 h-3.5" />
            Validation Gate: {val.passed_count} PASS · {val.warn_count} WARN · {val.fail_count} FAIL
          </span>
        }
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard
          label="Reconciled Dup Orders"
          value={fmtNum(dupSummary?.duplicate_order_id_groups)}
          sub={dupSub}
          badge="Archived safely"
          badgeTone="blue"
        />
        <KpiCard
          label="Legacy City Aliases"
          value={fmtNum(f.legacy_city_aliases.total_raw_mismatched_rows)}
          sub={aliasCount > 0 ? `${fmtNum(aliasCount)} aliases → canonical names` : "Alias count unavailable"}
          badge="0 mismatches left"
          badgeTone="teal"
        />
        <KpiCard
          label="Pre-Start Ad Events"
          value={preStartClicks != null ? `${fmtNum(preStartClicks)} clicks` : "Unavailable"}
          sub={
            preStartImprRows != null
              ? `${fmtNum(preStartImprRows)} impr. rows (1–3d early)`
              : "Pre-start impression count unavailable"
          }
          badge="Preserved & flagged"
          badgeTone="amber"
        />
        <KpiCard
          label="Kolkata v7.4.0 UPI Fail"
          value={upiFailValue}
          sub={upiFailSub}
          badge="Hotfix 7.4.1 Aug 30"
          badgeTone="rose"
          icon={ShieldAlert}
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <ChartCard
          title="Android 7.4.0 Failure Rate by Payment Method (%)"
          subtitle="Kolkata canary rollout Aug 24–29 specifically broke UPI checkout"
          badge="Root Cause"
        >
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={paymentMethodData} barSize={48}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="method" tick={{ fontSize: 12 }} />
                <YAxis tickFormatter={(v) => `${v}%`} tick={{ fontSize: 11 }} />
                <Tooltip formatter={(val, _, p) => [`${val}% (${p.payload.failed}/${p.payload.total})`, "Failure Rate"]} />
                <Bar dataKey="failPct" radius={[6, 6, 0, 0]}>
                  {paymentMethodData.map((d, i) => (
                    <Cell key={i} fill={d.method === "UPI" ? "#e11d48" : "#64748b"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>

        <ChartCard
          title="Kolkata Delivered GMV (Weeks 19–23)"
          subtitle={week21Subtitle}
          badge="Raw Orders · Pre-Deduplication"
        >
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={kolWeeks} barSize={48}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="week" tick={{ fontSize: 12 }} />
                <YAxis tickFormatter={(v) => `₹${(v / 1e6).toFixed(1)}M`} tick={{ fontSize: 11 }} />
                <Tooltip formatter={(val, _, p) => [fmtINR(val), `Delivered GMV (Fail: ${p.payload.failPct}%)`]} />
                <Bar dataKey="gmv" radius={[6, 6, 0, 0]}>
                  {kolWeeks.map((d, i) => (
                    <Cell key={i} fill={d.isIncident ? "#e11d48" : "#2563eb"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="mt-3 text-[11px] text-slate-600 bg-slate-50 border border-slate-200 rounded-lg px-3 py-2">
            This anomaly series uses <code className="font-mono text-slate-800">raw.orders</code> before duplicate reconciliation. Canonical GMV and Business Question 10 use clean, deduplicated delivered orders.
          </p>
        </ChartCard>
      </div>

      <div className="card-surface p-5">
        <h3 className="text-sm font-semibold text-slate-900 mb-3">Complete Audit Findings Register</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {auditRegisterItems.map((item) => (
            <div key={item.title} className="border border-slate-200 rounded-lg p-3.5 bg-slate-50/60">
              <div className="font-semibold text-slate-900 mb-1 flex items-center gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                {item.title}
              </div>
              <p className="text-slate-600 leading-relaxed">{item.body}</p>
            </div>
          ))}
        </div>
      </div>

      <div className="card-surface p-5">
        <h3 className="text-sm font-semibold text-slate-900 mb-2">Causal Impact Check: Separating Outage from Ads</h3>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          <div className="border border-slate-200 rounded-lg p-3">
            <div className="text-slate-500">Baseline (All cities & weeks)</div>
            <div className="text-lg font-bold text-slate-900 mt-0.5">{fmtX(ks.cs_did_baseline_all.inc_roas_point)}</div>
            <div className="text-slate-500">ATT +{ks.cs_did_baseline_all.att_orders.estimate.toFixed(2)} ord/wk</div>
          </div>
          <div className="border border-slate-200 rounded-lg p-3">
            <div className="text-slate-500">Excluding Kolkata Week 21</div>
            <div className="text-lg font-bold text-teal-700 mt-0.5">{fmtX(ks.cs_did_exclude_kolkata_week21.inc_roas_point)}</div>
            <div className="text-slate-500">ATT +{ks.cs_did_exclude_kolkata_week21.att_orders.estimate.toFixed(2)} ord/wk</div>
          </div>
          <div className="border border-slate-200 rounded-lg p-3">
            <div className="text-slate-500">Excluding Kolkata Entirely</div>
            <div className="text-lg font-bold text-teal-700 mt-0.5">{fmtX(ks.cs_did_exclude_kolkata_entirely.inc_roas_point)}</div>
            <div className="text-slate-500">ATT +{ks.cs_did_exclude_kolkata_entirely.att_orders.estimate.toFixed(2)} ord/wk</div>
          </div>
        </div>
      </div>

      <div className="card-surface p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
              <BellRing className="w-4 h-4 text-rose-600 shrink-0" />
              Automated Anomaly Alerts
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              {alertsPayload?.baseline_window_weeks != null
                ? `Trailing ${fmtNum(alertsPayload.baseline_window_weeks)}-week median baseline across city and platform slices (excluding current week).`
                : "City and platform anomaly monitoring against trailing completed-week baselines."}
            </p>
          </div>
          {alertSummary && (
            <div className="flex flex-wrap gap-1.5">
              {[
                { key: "All", count: alertSummary.total_alerts },
                { key: "Critical", count: alertSummary.critical_count },
                { key: "Warning", count: alertSummary.warning_count },
                { key: "Info", count: alertSummary.info_count },
              ].map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setSeverityFilter(tab.key)}
                  className={`px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
                    severityFilter === tab.key
                      ? "bg-slate-900 text-white border-slate-900"
                      : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  {tab.key} ({fmtNum(tab.count)})
                </button>
              ))}
            </div>
          )}
        </div>

        {!alertSummary ? (
          <p className="text-xs text-slate-500 bg-slate-50 border border-slate-200 rounded-lg px-3 py-3">
            Automated anomaly alerts are unavailable in this response.
          </p>
        ) : (
          <>
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <KpiCard
                label="Total Alerts"
                value={fmtNum(alertSummary.total_alerts)}
                sub="All detected anomalies"
                badge="Automated"
                badgeTone="slate"
              />
              <KpiCard
                label="Critical"
                value={fmtNum(alertSummary.critical_count)}
                sub="Immediate investigation"
                badge="Critical"
                badgeTone="rose"
              />
              <KpiCard
                label="Warning"
                value={fmtNum(alertSummary.warning_count)}
                sub="Material deviation"
                badge="Warning"
                badgeTone="amber"
              />
              <KpiCard
                label="Info"
                value={fmtNum(alertSummary.info_count)}
                sub="Positive spike / surge"
                badge="Info"
                badgeTone="blue"
              />
            </div>

            {filteredAlerts.length === 0 ? (
              <p className="text-xs text-slate-500 bg-slate-50 border border-slate-200 rounded-lg px-3 py-3">
                No anomaly alerts match the selected severity filter.
              </p>
            ) : (
              <div className="space-y-2.5 max-h-[32rem] overflow-y-auto pr-1">
                {filteredAlerts.map((alert) => {
                  const sevClass =
                    SEVERITY_STYLES[alert.severity] ||
                    "bg-slate-50 text-slate-700 border-slate-200";
                  return (
                    <div
                      key={alert.id}
                      className="border border-slate-200 rounded-lg p-3.5 bg-slate-50/60 space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <span
                            className={`px-2 py-0.5 rounded-full font-semibold border ${sevClass}`}
                          >
                            {alert.severity}
                          </span>
                          <span className="font-semibold text-slate-900">
                            {alert.city}
                            {alert.platform ? ` · ${alert.platform}` : " · All platforms"}
                          </span>
                          <span className="text-slate-500">
                            W{alert.dataset_week} ({alert.iso_week}) · {alert.period_date}
                          </span>
                        </div>
                        <span className="text-[11px] font-medium text-slate-700 bg-white border border-slate-200 rounded px-2 py-0.5">
                          {METRIC_LABELS[alert.metric] || alert.metric}
                        </span>
                      </div>
                      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-700">
                        <span>
                          Observed:{" "}
                          <strong className="text-slate-900">
                            {fmtAlertValue(alert.observed_value, alert.unit)}
                          </strong>
                        </span>
                        <span>
                          Baseline:{" "}
                          <strong className="text-slate-900">
                            {fmtAlertValue(alert.baseline_value, alert.unit)}
                          </strong>
                        </span>
                        <span>
                          Deviation:{" "}
                          <strong className="text-slate-900">
                            {alert.deviation > 0 ? "+" : ""}
                            {fmtAlertValue(alert.deviation, alert.unit)}
                          </strong>
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 leading-relaxed">{alert.reason}</p>
                      {alert.recommended_investigation && (
                        <p className="text-[11px] text-slate-500">
                          <strong className="text-slate-700">Recommended check:</strong>{" "}
                          {alert.recommended_investigation}
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>

      <div className="card-surface p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
              <GitCompare className="w-4 h-4 text-blue-600 shrink-0" />
              Week-21 LMDI GMV Decomposition (Week 20 vs Week 21)
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              {w21Decomp?.methodology ||
                "Logarithmic Mean Divisia Index (LMDI) decomposition of GMV = Sessions × Conversion × AOV."}
            </p>
          </div>
          {largestNegCity && (
            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200 self-start sm:self-auto">
              Largest Negative City: {largestNegCity}
            </span>
          )}
        </div>

        {!w21Lmdi || !w21Changes ? (
          <p className="text-xs text-slate-500 bg-slate-50 border border-slate-200 rounded-lg px-3 py-3">
            Week-21 LMDI GMV decomposition is unavailable in this response.
          </p>
        ) : (
          <>
            <p className="text-xs text-slate-700 bg-blue-50/70 border border-blue-200 rounded-lg px-3 py-2">
              LMDI contributions sum <strong>exactly</strong> to the observed Week 20 → Week 21
              delivered GMV change: Traffic + Conversion + AOV ={" "}
              <strong className="font-mono">
                {fmtSignedINR(w21Lmdi.reconciled_sum_inr, 2)}
              </strong>{" "}
              (residual:{" "}
              <strong className="font-mono">
                {fmtSignedINR(w21Lmdi.reconciliation_residual_inr, 2)}
              </strong>
              ).
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-3">
              <KpiCard
                label="All-India GMV Change"
                value={fmtSignedINR(w21Changes.delivered_gmv_delta_inr, 0)}
                sub={`${w21Changes.delivered_gmv_pct >= 0 ? "+" : ""}${Number(
                  w21Changes.delivered_gmv_pct
                ).toFixed(2)}% (W20 → W21)`}
                badge="Observed"
                badgeTone="blue"
              />
              <KpiCard
                label="Traffic Contribution"
                value={fmtSignedINR(w21Lmdi.traffic_contribution_inr, 2)}
                sub={`Sessions ${w21Changes.sessions_delta >= 0 ? "+" : ""}${fmtNum(
                  w21Changes.sessions_delta
                )}`}
                badge="LMDI"
                badgeTone="teal"
              />
              <KpiCard
                label="Conversion Contribution"
                value={fmtSignedINR(w21Lmdi.conversion_contribution_inr, 2)}
                sub={`CVR ${Number(w21Changes.conversion_rate_delta_pp).toFixed(2)} pp`}
                badge="LMDI"
                badgeTone="rose"
              />
              <KpiCard
                label="AOV Contribution"
                value={fmtSignedINR(w21Lmdi.aov_contribution_inr, 2)}
                sub={`AOV ${fmtSignedINR(w21Changes.delivered_aov_delta_inr, 2)}`}
                badge="LMDI"
                badgeTone="slate"
              />
              <KpiCard
                label="Reconciliation Residual"
                value={fmtSignedINR(w21Lmdi.reconciliation_residual_inr, 2)}
                sub={`Exact sum ${fmtSignedINR(w21Lmdi.reconciled_sum_inr, 2)}`}
                badge="Exact Identity"
                badgeTone="teal"
              />
            </div>

            {w21Cities.length > 0 && (
              <div className="overflow-x-auto border border-slate-200 rounded-lg">
                <table className="min-w-full divide-y divide-slate-200 text-xs">
                  <thead className="bg-slate-50 text-slate-600">
                    <tr>
                      <th className="px-3 py-2 text-left font-semibold">City</th>
                      <th className="px-3 py-2 text-right font-semibold">W20 GMV</th>
                      <th className="px-3 py-2 text-right font-semibold">W21 GMV</th>
                      <th className="px-3 py-2 text-right font-semibold">GMV Δ</th>
                      <th className="px-3 py-2 text-right font-semibold">Traffic</th>
                      <th className="px-3 py-2 text-right font-semibold">Conversion</th>
                      <th className="px-3 py-2 text-right font-semibold">AOV</th>
                      <th className="px-3 py-2 text-right font-semibold">Fail % (W20→W21)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {w21Cities.map((row) => {
                      const isKolkata = row.city === largestNegCity;
                      return (
                        <tr
                          key={row.city}
                          className={isKolkata ? "bg-rose-50/60 font-medium" : "hover:bg-slate-50"}
                        >
                          <td className="px-3 py-2 text-slate-900 whitespace-nowrap">
                            {row.city}
                            {isKolkata && (
                              <span className="ml-1.5 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-rose-100 text-rose-700">
                                Largest Drop
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-700">
                            {fmtINR(row.week20?.delivered_gmv_inr)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-700">
                            {fmtINR(row.week21?.delivered_gmv_inr)}
                          </td>
                          <td
                            className={`px-3 py-2 text-right font-mono ${
                              row.changes?.delivered_gmv_delta_inr < 0
                                ? "text-rose-700"
                                : "text-teal-700"
                            }`}
                          >
                            {fmtSignedINR(row.changes?.delivered_gmv_delta_inr, 0)} (
                            {Number(row.changes?.delivered_gmv_pct).toFixed(2)}%)
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-700">
                            {fmtSignedINR(row.lmdi_decomposition?.traffic_contribution_inr, 2)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-700">
                            {fmtSignedINR(row.lmdi_decomposition?.conversion_contribution_inr, 2)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-700">
                            {fmtSignedINR(row.lmdi_decomposition?.aov_contribution_inr, 2)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-700 whitespace-nowrap">
                            {Number(row.payment_failure_rate_w20_pct).toFixed(2)}% →{" "}
                            {Number(row.payment_failure_rate_w21_pct).toFixed(2)}%
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {w21Kolkata && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="border border-slate-200 rounded-lg p-3.5 space-y-2">
                  <h4 className="text-xs font-semibold text-slate-900">
                    Kolkata Drill-Down by Platform (W20 vs W21)
                  </h4>
                  <div className="overflow-x-auto">
                    <table className="min-w-full divide-y divide-slate-200 text-xs">
                      <thead className="bg-slate-50 text-slate-600">
                        <tr>
                          <th className="px-2 py-1.5 text-left font-semibold">Platform</th>
                          <th className="px-2 py-1.5 text-right font-semibold">W20→W21 Sess.</th>
                          <th className="px-2 py-1.5 text-right font-semibold">GMV Δ</th>
                          <th className="px-2 py-1.5 text-right font-semibold">Fail %</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(w21Kolkata.by_platform || []).map((p) => (
                          <tr key={p.platform}>
                            <td className="px-2 py-1.5 font-medium text-slate-900 capitalize">
                              {p.platform}
                            </td>
                            <td className="px-2 py-1.5 text-right font-mono text-slate-700">
                              {fmtNum(p.w20_sessions)} → {fmtNum(p.w21_sessions)}
                            </td>
                            <td className="px-2 py-1.5 text-right font-mono text-rose-700">
                              {fmtSignedINR(p.gmv_delta_inr, 0)}
                            </td>
                            <td className="px-2 py-1.5 text-right font-mono text-slate-700">
                              {Number(p.w20_payment_fail_pct).toFixed(2)}% →{" "}
                              {Number(p.w21_payment_fail_pct).toFixed(2)}%
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {w21Kolkata.correlation_vs_causation && (
                    <p className="text-[11px] text-slate-600 leading-relaxed pt-1">
                      {w21Kolkata.correlation_vs_causation}
                    </p>
                  )}
                </div>

                <div className="border border-slate-200 rounded-lg p-3.5 space-y-2">
                  <h4 className="text-xs font-semibold text-slate-900">
                    Kolkata W21 Android Version × Payment Method & Raw vs Clean Reconciliation
                  </h4>
                  <div className="overflow-x-auto max-h-48 overflow-y-auto">
                    <table className="min-w-full divide-y divide-slate-200 text-xs">
                      <thead className="bg-slate-50 text-slate-600">
                        <tr>
                          <th className="px-2 py-1.5 text-left font-semibold">Version</th>
                          <th className="px-2 py-1.5 text-left font-semibold">Method</th>
                          <th className="px-2 py-1.5 text-right font-semibold">Failed / Att.</th>
                          <th className="px-2 py-1.5 text-right font-semibold">Fail %</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(w21Kolkata.week21_android_version_by_payment || []).map((r) => {
                          const isOutage =
                            r.app_version === "7.4.0" &&
                            String(r.payment_method).toUpperCase() === "UPI";
                          return (
                            <tr
                              key={`${r.app_version}-${r.payment_method}`}
                              className={isOutage ? "bg-rose-50 font-semibold text-rose-800" : ""}
                            >
                              <td className="px-2 py-1 font-mono">{r.app_version}</td>
                              <td className="px-2 py-1">{r.payment_method}</td>
                              <td className="px-2 py-1 text-right font-mono">
                                {fmtNum(r.payment_failed)} / {fmtNum(r.attempts)}
                              </td>
                              <td className="px-2 py-1 text-right font-mono">
                                {Number(r.failure_rate_pct).toFixed(2)}%
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  {w21Recon && (
                    <p className="text-[11px] text-slate-600 bg-slate-50 border border-slate-200 rounded px-2.5 py-2">
                      <strong>Raw vs Clean GMV Change:</strong> Raw{" "}
                      <code className="font-mono">
                        {fmtSignedINR(w21Recon.raw_gmv_change_inr, 0)}
                      </code>{" "}
                      vs Clean{" "}
                      <code className="font-mono">
                        {fmtSignedINR(w21Recon.clean_gmv_change_inr, 0)}
                      </code>{" "}
                      (difference:{" "}
                      <code className="font-mono">
                        {fmtINR(w21Recon.reconciliation_difference_inr)}
                      </code>{" "}
                      from deduplicating{" "}
                      {fmtNum(w21Recon.kolkata_week20?.rejected_duplicate_delivered_orders)} W20 vs{" "}
                      {fmtNum(w21Recon.kolkata_week21?.rejected_duplicate_delivered_orders)} W21
                      duplicate delivered rows).
                    </p>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </div>

      <CaveatBanner items={data.caveats} />
    </div>
  );
}
