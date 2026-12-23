import React, { useEffect, useState, useCallback } from "react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from "recharts";
import { AlertTriangle, Filter, SlidersHorizontal } from "lucide-react";
import { api } from "../api/client";
import { fmtINR, fmtNum, fmtX, CANONICAL_CITIES } from "../utils/format";
import {
  KpiCard,
  ChartCard,
  LoadingState,
  ErrorState,
  EmptyState,
  CaveatBanner,
  SectionHeader,
} from "../components/ui";

const ACTION_BADGE = {
  Increase: "bg-teal-50 text-teal-800 border-teal-200",
  Decrease: "bg-rose-50 text-rose-700 border-rose-200",
  Hold: "bg-slate-100 text-slate-700 border-slate-200",
  "Insufficient evidence": "bg-amber-50 text-amber-800 border-amber-200",
};

const CONFIDENCE_BADGE = {
  High: "bg-blue-50 text-blue-700 border-blue-200",
  Moderate: "bg-slate-100 text-slate-700 border-slate-200",
  "Insufficient evidence": "bg-amber-50 text-amber-800 border-amber-200",
};

export default function BudgetOptimizerPage() {
  const [groupBy, setGroupBy] = useState("city");
  const [city, setCity] = useState("");
  const [objective, setObjective] = useState("");
  const [maxShiftPct, setMaxShiftPct] = useState(0.25);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(
        await api.budgetOptimizer({
          group_by: groupBy,
          city: city || undefined,
          objective: objective || undefined,
          max_shift_pct: maxShiftPct,
        })
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [groupBy, city, objective, maxShiftPct]);

  useEffect(() => {
    load();
  }, [load]);

  const recs = data?.recommendations || [];
  const summary = data?.summary || {};
  const pcc = data?.platform_causal_context || {};
  const ci = Array.isArray(pcc.platform_causal_iroas_ci_95)
    ? pcc.platform_causal_iroas_ci_95
    : [null, null];
  const chartData = recs.slice(0, 12).map((r) => ({
    name: r.id,
    current: r.current_spend_inr,
    recommended: r.recommended_spend_inr,
  }));

  return (
    <div className="space-y-6">
      <SectionHeader
        title="Budget Optimizer"
        description="Budget-conserving ad spend reallocation ranked by observational 24h attributed ROAS with sample-size, cap, and Kolkata outage guardrails."
        right={
          <div className="flex flex-wrap items-center gap-2 bg-white border border-slate-200 rounded-xl px-3 py-2 shadow-sm text-xs">
            <SlidersHorizontal className="w-3.5 h-3.5 text-slate-400" />
            <select
              aria-label="Group by"
              value={groupBy}
              onChange={(e) => setGroupBy(e.target.value)}
              className="font-medium text-slate-700 bg-transparent focus:outline-none"
            >
              <option value="city">Group: City</option>
              <option value="campaign">Group: Campaign</option>
              <option value="cuisine">Group: Cuisine</option>
            </select>
            <span className="text-slate-200">|</span>
            <Filter className="w-3.5 h-3.5 text-slate-400" />
            <select
              aria-label="Filter by city"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="font-medium text-slate-700 bg-transparent focus:outline-none"
            >
              <option value="">All Cities</option>
              {CANONICAL_CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <span className="text-slate-200">|</span>
            <select
              aria-label="Filter by objective"
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
              className="font-medium text-slate-700 bg-transparent focus:outline-none"
            >
              <option value="">All Objectives</option>
              <option value="orders">Orders</option>
              <option value="visibility">Visibility</option>
            </select>
            <span className="text-slate-200">|</span>
            <select
              aria-label="Maximum budget shift"
              value={maxShiftPct}
              onChange={(e) => setMaxShiftPct(Number(e.target.value))}
              className="font-medium text-slate-700 bg-transparent focus:outline-none"
            >
              <option value={0.1}>Max Shift: ±10%</option>
              <option value={0.2}>Max Shift: ±20%</option>
              <option value={0.25}>Max Shift: ±25%</option>
              <option value={0.35}>Max Shift: ±35%</option>
              <option value={0.5}>Max Shift: ±50%</option>
            </select>
          </div>
        }
      />

      <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex items-start gap-3 text-xs text-amber-950">
        <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
        <div className="space-y-1.5">
          <div>
            Historical click-attributed ROAS is observational and must not be interpreted as
            incremental causal return. Budget recommendations are directional and do not guarantee
            incremental revenue.
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] font-medium text-amber-900">
            <span>
              Platform-wide attributed ROAS:{" "}
              <strong className="font-mono">
                {pcc.platform_attributed_roas_24h != null
                  ? fmtX(pcc.platform_attributed_roas_24h, 4)
                  : "—"}
              </strong>
            </span>
            <span>
              Platform-wide causal iROAS:{" "}
              <strong className="font-mono">
                {pcc.platform_causal_iroas != null ? fmtX(pcc.platform_causal_iroas, 4) : "—"}
              </strong>
            </span>
            <span>
              95% confidence interval:{" "}
              <strong className="font-mono">
                {ci[0] != null && ci[1] != null
                  ? `[${fmtX(ci[0], 4)}, ${fmtX(ci[1], 4)}]`
                  : "—"}
              </strong>
            </span>
          </div>
        </div>
      </div>

      {loading && <LoadingState label="Computing budget-conserving reallocation..." />}
      {error && <ErrorState message={error} onRetry={load} />}

      {!loading && !error && data && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <KpiCard
              label="Current Spend"
              value={fmtINR(summary.total_current_spend_inr, true)}
              sub={`Recommended: ${fmtINR(summary.total_recommended_spend_inr, true)} (Net Δ ${fmtINR(summary.net_budget_delta_inr)})`}
              badge="Budget Conserved"
              badgeTone="teal"
            />
            <KpiCard
              label="Reallocatable Pool"
              value={fmtINR(summary.total_reallocated_inr, true)}
              sub={`Max shift ±${Math.round((data.filters?.max_shift_pct || 0.25) * 100)}% · cap-bounded`}
              badge="Observational"
              badgeTone="blue"
            />
            <KpiCard
              label="Increase / Decrease / Hold"
              value={`${fmtNum(summary.increase_count)} / ${fmtNum(summary.decrease_count)} / ${fmtNum(summary.hold_count)}`}
              sub={`Across ${fmtNum(summary.unit_count)} ${groupBy} units`}
            />
            <KpiCard
              label="Insufficient Evidence"
              value={fmtNum(summary.insufficient_evidence_count)}
              sub={`Requires ≥${data.constraints?.min_clicks || 100} clicks & ≥${data.constraints?.min_attributed_orders_24h || 20} orders`}
              badge="0% Change"
              badgeTone="amber"
            />
          </div>

          {recs.length === 0 ? (
            <EmptyState message="No campaigns or segments match the active filter." />
          ) : (
            <>
              <ChartCard
                title={`Current vs. Recommended Budget (${groupBy.toUpperCase()})`}
                subtitle={
                  recs.length > 12
                    ? `Showing top 12 of ${recs.length} units by current spend`
                    : "Total spend is conserved across units"
                }
              >
                <div className="h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="name" tick={{ fontSize: 10 }} />
                      <YAxis
                        tick={{ fontSize: 11 }}
                        tickFormatter={(v) => fmtINR(v, true)}
                      />
                      <Tooltip formatter={(val) => fmtINR(val)} />
                      <Legend />
                      <Bar
                        dataKey="current"
                        name="Current Spend"
                        fill="#64748b"
                        radius={[4, 4, 0, 0]}
                      />
                      <Bar
                        dataKey="recommended"
                        name="Recommended Spend"
                        fill="#0d9488"
                        radius={[4, 4, 0, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>

              <div className="card-surface overflow-hidden">
                <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Reallocation Recommendations ({fmtNum(recs.length)})
                  </h3>
                  <span className="text-xs text-slate-500">
                    Observational 24h attributed ROAS · City causal iROAS shown separately
                  </span>
                </div>
                <div className="overflow-x-auto max-h-[34rem]">
                  <table className="min-w-full divide-y divide-slate-200 text-xs">
                    <thead className="bg-slate-50 sticky top-0 z-10 text-slate-600">
                      <tr>
                        <th className="px-3 py-2.5 text-left font-semibold">Name</th>
                        <th className="px-3 py-2.5 text-left font-semibold">City</th>
                        <th className="px-3 py-2.5 text-right font-semibold">Current Spend</th>
                        <th className="px-3 py-2.5 text-right font-semibold">Recommended Spend</th>
                        <th className="px-3 py-2.5 text-right font-semibold">Change %</th>
                        <th className="px-3 py-2.5 text-right font-semibold">Attributed ROAS</th>
                        <th className="px-3 py-2.5 text-right font-semibold">Causal iROAS Context</th>
                        <th className="px-3 py-2.5 text-left font-semibold">Action & Evidence</th>
                        <th className="px-3 py-2.5 text-left font-semibold">Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {recs.map((r) => (
                        <tr key={r.id} className="hover:bg-slate-50 align-top">
                          <td className="px-3 py-2 font-medium text-slate-900 whitespace-nowrap">
                            {r.label}
                          </td>
                          <td className="px-3 py-2 text-slate-700 whitespace-nowrap">
                            {r.city}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-700 whitespace-nowrap">
                            {fmtINR(r.current_spend_inr)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono font-semibold text-slate-900 whitespace-nowrap">
                            {fmtINR(r.recommended_spend_inr)}
                          </td>
                          <td
                            className={`px-3 py-2 text-right font-mono whitespace-nowrap ${
                              r.delta_pct > 0
                                ? "text-teal-700 font-semibold"
                                : r.delta_pct < 0
                                ? "text-rose-700 font-semibold"
                                : "text-slate-500"
                            }`}
                          >
                            {r.delta_pct > 0 ? "+" : ""}
                            {Number(r.delta_pct).toFixed(2)}%
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-800 whitespace-nowrap">
                            {fmtX(r.attributed_roas_24h)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-slate-600 whitespace-nowrap">
                            {r.city_causal_iroas_point != null
                              ? fmtX(r.city_causal_iroas_point)
                              : "Platform ~1.00x"}
                          </td>
                          <td className="px-3 py-2 whitespace-nowrap space-y-1">
                            <div>
                              <span
                                className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                                  ACTION_BADGE[r.action] || ACTION_BADGE.Hold
                                }`}
                              >
                                {r.action}
                              </span>
                            </div>
                            <div>
                              <span
                                className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                                  CONFIDENCE_BADGE[r.confidence_label] ||
                                  CONFIDENCE_BADGE.Moderate
                                }`}
                              >
                                {r.confidence_label}
                              </span>
                            </div>
                          </td>
                          <td className="px-3 py-2 text-slate-600 min-w-[16rem] leading-relaxed">
                            {r.reason}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}

          <CaveatBanner items={data.caveats} />
        </>
      )}
    </div>
  );
}
