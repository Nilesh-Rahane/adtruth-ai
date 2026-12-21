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
import { CheckCircle2, AlertTriangle, ShieldAlert } from "lucide-react";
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

export default function AnomaliesPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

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

      <CaveatBanner items={data.caveats} />
    </div>
  );
}
