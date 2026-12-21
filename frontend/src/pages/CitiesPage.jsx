import React, { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
  Legend,
  Cell,
} from "recharts";
import { api } from "../api/client";
import { fmtINR, fmtNum, fmtPct, fmtX } from "../utils/format";
import {
  ChartCard,
  LoadingState,
  ErrorState,
  CaveatBanner,
  SectionHeader,
} from "../components/ui";

export default function CitiesPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.cities());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <LoadingState label="Loading 9-city performance metrics..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return null;

  const chartData = data.cities.map((c) => ({
    city: c.city,
    ctrView: Number((c.ctr_viewable * 100).toFixed(2)),
    ctrServ: Number((c.ctr_served * 100).toFixed(2)),
    iROAS: c.causal_did?.incremental_roas ?? 0,
    payFail: Number((c.payment_failure_rate * 100).toFixed(2)),
  }));

  return (
    <div className="space-y-6">
      <SectionHeader
        title="City Performance"
        description="Canonicalized 9-city breakdown comparing GMV, CTR, payment health, and within-city causal DiD returns."
      />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <ChartCard title="Viewable vs Served CTR by City (%)" subtitle="Canonical viewable CTR vs raw served impressions CTR">
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="city" tick={{ fontSize: 10 }} angle={-15} textAnchor="end" height={45} />
                <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}%`} />
                <Tooltip formatter={(val) => [`${val}%`, "CTR"]} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="ctrView" name="Viewable CTR" fill="#2563eb" radius={[4, 4, 0, 0]} />
                <Bar dataKey="ctrServ" name="Served CTR" fill="#94a3b8" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>

        <ChartCard title="Payment Failure Rate by City (%)" subtitle="Kolkata spike reflects Android 7.4.0 UPI regression in Week 21">
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="city" tick={{ fontSize: 10 }} angle={-15} textAnchor="end" height={45} />
                <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}%`} />
                <Tooltip formatter={(val) => [`${val}%`, "Payment Fail %"]} />
                <ReferenceLine y={1.5} stroke="#0d9488" strokeDasharray="3 3" />
                <Bar dataKey="payFail" radius={[4, 4, 0, 0]}>
                  {chartData.map((d, i) => (
                    <Cell key={i} fill={d.city === "Kolkata" ? "#e11d48" : "#64748b"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>
      </div>

      <div className="card-surface overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200">
          <h3 className="text-sm font-semibold text-slate-900">City Comparison Table</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-xs divide-y divide-slate-200">
            <thead className="bg-slate-50">
              <tr>
                <th className="px-3 py-2.5 text-left font-semibold text-slate-600">City</th>
                <th className="px-3 py-2.5 text-left font-semibold text-slate-600">Wave</th>
                <th className="px-3 py-2.5 text-right font-semibold text-slate-600">Delivered GMV</th>
                <th className="px-3 py-2.5 text-right font-semibold text-slate-600">Orders</th>
                <th className="px-3 py-2.5 text-right font-semibold text-slate-600">AOV</th>
                <th className="px-3 py-2.5 text-right font-semibold text-slate-600">Ad Spend</th>
                <th className="px-3 py-2.5 text-right font-semibold text-slate-600">View. CTR</th>
                <th className="px-3 py-2.5 text-right font-semibold text-slate-600">Pay Fail %</th>
                <th className="px-3 py-2.5 text-right font-semibold text-slate-600">ATT Ord/wk</th>
                <th className="px-3 py-2.5 text-right font-semibold text-slate-600">iROAS</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.cities.map((c) => {
                const iroas = c.causal_did?.incremental_roas;
                return (
                  <tr key={c.city} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-semibold text-slate-900">{c.city}</td>
                    <td className="px-3 py-2">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${c.is_wave_1_city ? "bg-blue-50 text-blue-700" : "bg-teal-50 text-teal-700"}`}>
                        {c.is_wave_1_city ? "W1" : "W2"}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right font-medium">{fmtINR(c.delivered_gmv_inr, true)}</td>
                    <td className="px-3 py-2 text-right">{fmtNum(c.delivered_orders)}</td>
                    <td className="px-3 py-2 text-right">{fmtINR(c.aov_inr)}</td>
                    <td className="px-3 py-2 text-right">{fmtINR(c.ad_spend_inr, true)}</td>
                    <td className="px-3 py-2 text-right">{fmtPct(c.ctr_viewable)}</td>
                    <td className={`px-3 py-2 text-right ${c.city === "Kolkata" ? "text-rose-600 font-semibold" : ""}`}>
                      {fmtPct(c.payment_failure_rate)}
                    </td>
                    <td className="px-3 py-2 text-right font-medium">
                      +{c.causal_did?.att_orders_per_week?.estimate?.toFixed(2)}
                    </td>
                    <td className={`px-3 py-2 text-right font-bold ${iroas >= 1 ? "text-teal-700" : "text-amber-700"}`}>
                      {fmtX(iroas)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      <CaveatBanner items={data.caveats} />
    </div>
  );
}
