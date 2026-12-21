import React, { useEffect, useState, useCallback } from "react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from "recharts";
import { Filter, AlertTriangle } from "lucide-react";
import { api } from "../api/client";
import { fmtINR, fmtNum, fmtPct, CANONICAL_CITIES } from "../utils/format";
import {
  KpiCard,
  ChartCard,
  LoadingState,
  ErrorState,
  EmptyState,
  CaveatBanner,
  SectionHeader,
} from "../components/ui";

export default function CampaignsPage() {
  const [city, setCity] = useState("");
  const [objective, setObjective] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(
        await api.campaigns({
          city: city || undefined,
          objective: objective || undefined,
          limit: 100,
        })
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [city, objective]);

  useEffect(() => {
    load();
  }, [load]);

  const topSpend = (data?.campaigns || []).slice(0, 12).map((c) => ({
    campaign: c.campaign_id,
    spend: c.spend_inr,
    ctrPct: Number(((c.ctr_viewable || 0) * 100).toFixed(2)),
  }));

  return (
    <div className="space-y-6">
      <SectionHeader
        title="Campaign Analytics"
        description="Performance, bid budgets, and pre-start schedule anomaly flags across all 411 Boost campaigns."
        right={
          <div className="flex items-center gap-2 bg-white border border-slate-200 rounded-xl px-3 py-2 shadow-sm">
            <Filter className="w-3.5 h-3.5 text-slate-400" />
            <select
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="text-xs font-medium text-slate-700 bg-transparent focus:outline-none"
            >
              <option value="">All Cities</option>
              {CANONICAL_CITIES.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
            <span className="text-slate-200">|</span>
            <select
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
              className="text-xs font-medium text-slate-700 bg-transparent focus:outline-none"
            >
              <option value="">All Objectives</option>
              <option value="orders">Orders</option>
              <option value="visibility">Visibility</option>
            </select>
          </div>
        }
      />

      {loading && <LoadingState />}
      {error && <ErrorState message={error} onRetry={load} />}

      {!loading && !error && data && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <KpiCard label="Campaigns in Scope" value={fmtNum(data.summary.campaign_count)} sub={`${data.summary.orders_objective_count} orders · ${data.summary.visibility_objective_count} visibility`} />
            <KpiCard label="Ended Early" value={fmtNum(data.summary.ended_early_count)} sub="Before Oct 4, 2026" badge="Post-end tracked" badgeTone="amber" />
            <KpiCard label="Avg Duration" value={`${data.summary.avg_duration_days} days`} sub="Min 21 · Max 126 days" />
            <KpiCard label="Avg CPC Bid" value={`₹${data.summary.avg_cpc_bid_inr}`} sub={`Avg daily budget ₹${data.summary.avg_daily_budget_inr}`} />
          </div>

          {topSpend.length === 0 ? (
            <EmptyState />
          ) : (
            <>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <ChartCard title="Top Campaigns by Ad Spend (INR)" subtitle="Highest-spending campaigns in active filter">
                  <div className="h-64">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={topSpend}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                        <XAxis dataKey="campaign" tick={{ fontSize: 10 }} />
                        <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${(v / 1000).toFixed(0)}K`} />
                        <Tooltip formatter={(val) => [fmtINR(val), "Spend"]} />
                        <Bar dataKey="spend" fill="#2563eb" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </ChartCard>
                <ChartCard title="Viewable CTR Across Top Spenders (%)" subtitle="Clicks divided by viewable impressions">
                  <div className="h-64">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={topSpend}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                        <XAxis dataKey="campaign" tick={{ fontSize: 10 }} />
                        <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}%`} />
                        <Tooltip formatter={(val) => [`${val}%`, "Viewable CTR"]} />
                        <Bar dataKey="ctrPct" fill="#0d9488" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </ChartCard>
              </div>

              <div className="card-surface overflow-hidden">
                <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Campaign Ledger ({data.returned_count} shown, sorted by spend)
                  </h3>
                </div>
                <div className="overflow-x-auto">
                  <table className="min-w-full text-xs divide-y divide-slate-200">
                    <thead className="bg-slate-50">
                      <tr>
                        <th className="px-3 py-2.5 text-left font-semibold text-slate-600">Campaign</th>
                        <th className="px-3 py-2.5 text-left font-semibold text-slate-600">City</th>
                        <th className="px-3 py-2.5 text-left font-semibold text-slate-600">Cuisine</th>
                        <th className="px-3 py-2.5 text-left font-semibold text-slate-600">Objective</th>
                        <th className="px-3 py-2.5 text-right font-semibold text-slate-600">Spend</th>
                        <th className="px-3 py-2.5 text-right font-semibold text-slate-600">Clicks</th>
                        <th className="px-3 py-2.5 text-right font-semibold text-slate-600">Viewable CTR</th>
                        <th className="px-3 py-2.5 text-right font-semibold text-slate-600">Days</th>
                        <th className="px-3 py-2.5 text-left font-semibold text-slate-600">Audit Flag</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {data.campaigns.map((c) => (
                        <tr key={c.campaign_id} className="hover:bg-slate-50">
                          <td className="px-3 py-2 font-mono font-medium text-slate-900">{c.campaign_id}</td>
                          <td className="px-3 py-2 text-slate-700">{c.city}</td>
                          <td className="px-3 py-2 text-slate-600">{c.cuisine}</td>
                          <td className="px-3 py-2">
                            <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${c.objective === "orders" ? "bg-blue-50 text-blue-700" : "bg-slate-100 text-slate-700"}`}>
                              {c.objective}
                            </span>
                          </td>
                          <td className="px-3 py-2 text-right font-medium">{fmtINR(c.spend_inr)}</td>
                          <td className="px-3 py-2 text-right">{fmtNum(c.clicks)}</td>
                          <td className="px-3 py-2 text-right">{fmtPct(c.ctr_viewable)}</td>
                          <td className="px-3 py-2 text-right">{c.campaign_duration_days}</td>
                          <td className="px-3 py-2">
                            {c.pre_start_clicks > 0 ? (
                              <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-amber-800 bg-amber-50 px-2 py-0.5 rounded-full">
                                <AlertTriangle className="w-3 h-3" />
                                {c.pre_start_clicks} pre-start
                              </span>
                            ) : (
                              <span className="text-[10px] text-teal-700 font-medium">Clean</span>
                            )}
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
