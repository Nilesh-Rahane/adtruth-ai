import React, { useEffect, useState, useCallback } from "react";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  BarChart,
  Bar,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  Cell,
  ReferenceLine,
} from "recharts";
import {
  IndianRupee,
  Megaphone,
  TrendingUp,
  Target,
  ShoppingBag,
  Store,
  Filter,
} from "lucide-react";
import { api } from "../api/client";
import { fmtINR, fmtNum, fmtX, CANONICAL_CITIES } from "../utils/format";
import {
  KpiCard,
  ChartCard,
  LoadingState,
  ErrorState,
  CaveatBanner,
  SectionHeader,
} from "../components/ui";

function ScopeBadge({ filtered = false }) {
  return (
    <span
      className={`normal-case tracking-normal text-[10px] font-medium px-1.5 py-0.5 rounded border whitespace-nowrap ${
        filtered
          ? "bg-blue-50 text-blue-700 border-blue-200"
          : "bg-slate-100 text-slate-600 border-slate-200"
      }`}
    >
      {filtered ? "Filtered View" : "Full Panel"}
    </span>
  );
}

export default function OverviewPage() {
  const [filters, setFilters] = useState({
    city: "",
    objective: "",
    startWeek: 1,
    endWeek: 26,
  });
  const [overview, setOverview] = useState(null);
  const [cities, setCities] = useState(null);
  const [campaigns, setCampaigns] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, ct, cmp] = await Promise.all([
        api.overview(filters),
        api.cities(),
        api.campaigns({
          city: filters.city || undefined,
          objective: filters.objective || undefined,
          limit: 12,
        }),
      ]);
      setOverview(ov);
      setCities(ct);
      setCampaigns(cmp);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const hi = overview?.causal_incrementality;
  const sm = overview?.summary;
  const isFiltered = Boolean(overview?.applied_filters?.is_filtered);
  const isCampaignFiltered = Boolean(filters.city || filters.objective);

  const gmvDisplayed = isFiltered
    ? sm?.filtered_delivered_gmv_inr
    : overview?.semantic_metrics?.gmv?.value;
  const spendDisplayed = isFiltered
    ? sm?.filtered_ad_spend_inr
    : overview?.semantic_metrics?.ad_spend?.value;

  const roasComparisonData = hi
    ? [
        {
          label: "Click-Attributed (24h)",
          value: Number(hi.observational_click_attributed_roas_24h.toFixed(2)),
          fill: "#f59e0b",
        },
        {
          label: "Incremental ROAS (DiD)",
          value: Number(hi.incremental_roas.estimate.toFixed(2)),
          fill: "#0d9488",
        },
      ]
    : [];

  const spendVsIncData = hi
    ? [
        {
          label: "Ad Spend",
          value: Number((hi.total_ad_spend_eval_cells_inr / 1e6).toFixed(2)),
          fill: "#64748b",
        },
        {
          label: "Incremental GMV (DiD)",
          value: Number((hi.incremental_gmv_inr.estimate / 1e6).toFixed(2)),
          fill: "#0d9488",
        },
        {
          label: "Attributed GMV (24h)",
          value: Number(
            (
              (hi.observational_click_attributed_roas_24h *
                hi.total_ad_spend_eval_cells_inr) /
              1e6
            ).toFixed(2)
          ),
          fill: "#f59e0b",
        },
      ]
    : [];

  const trendData = (overview?.weekly_trend || []).map((w) => ({
    ...w,
    label: `W${w.dataset_week}`,
    gmvM: Number((w.delivered_gmv_inr / 1e6).toFixed(2)),
  }));

  const cityData = (cities?.cities || []).map((c) => ({
    city: c.city,
    gmvM: Number((c.delivered_gmv_inr / 1e6).toFixed(2)),
    iROAS: c.causal_did?.incremental_roas ?? 0,
  }));

  const topCampaignsData = (campaigns?.campaigns || []).slice(0, 10).map((c) => ({
    name: c.campaign_id,
    spendK: Number((c.spend_inr / 1e3).toFixed(1)),
    ctrPct: Number(((c.ctr_viewable || 0) * 100).toFixed(2)),
  }));

  return (
    <div className="space-y-6">
      <SectionHeader
        title="Executive Overview"
        description="Real-time metrics from DuckDB clean tables vs Callaway & Sant'Anna (2021) causal incrementality."
        right={
          <div className="flex items-center gap-2 flex-wrap bg-white border border-slate-200 rounded-xl px-3 py-2 shadow-sm">
            <Filter className="w-3.5 h-3.5 text-slate-400" />
            <select
              value={filters.city}
              onChange={(e) => setFilters((f) => ({ ...f, city: e.target.value }))}
              className="text-xs font-medium text-slate-700 bg-transparent focus:outline-none"
              aria-label="Filter by city"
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
              value={filters.objective}
              onChange={(e) => setFilters((f) => ({ ...f, objective: e.target.value }))}
              className="text-xs font-medium text-slate-700 bg-transparent focus:outline-none"
              aria-label="Filter by objective"
            >
              <option value="">All Objectives</option>
              <option value="orders">Orders</option>
              <option value="visibility">Visibility</option>
            </select>
            <span className="text-slate-200">|</span>
            <select
              value={filters.startWeek}
              onChange={(e) =>
                setFilters((f) => ({
                  ...f,
                  startWeek: Math.min(Number(e.target.value), f.endWeek),
                }))
              }
              className="text-xs font-medium text-slate-700 bg-transparent focus:outline-none"
              aria-label="Start week"
            >
              {Array.from({ length: 26 }, (_, i) => i + 1).map((w) => (
                <option key={w} value={w}>
                  From W{w}
                </option>
              ))}
            </select>
            <span className="text-slate-400 text-xs">–</span>
            <select
              value={filters.endWeek}
              onChange={(e) =>
                setFilters((f) => ({
                  ...f,
                  endWeek: Math.max(Number(e.target.value), f.startWeek),
                }))
              }
              className="text-xs font-medium text-slate-700 bg-transparent focus:outline-none"
              aria-label="End week"
            >
              {Array.from({ length: 26 }, (_, i) => i + 1).map((w) => (
                <option key={w} value={w}>
                  To W{w}
                </option>
              ))}
            </select>
            {isFiltered && (
              <button
                onClick={() =>
                  setFilters({ city: "", objective: "", startWeek: 1, endWeek: 26 })
                }
                className="text-[11px] font-semibold text-brand-blue hover:underline ml-1"
              >
                Reset
              </button>
            )}
          </div>
        }
      />

      {loading && <LoadingState />}
      {error && <ErrorState message={error} onRetry={loadData} />}

      {!loading && !error && overview && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
            <KpiCard
              label={
                <span className="inline-flex items-center gap-1.5 flex-wrap">
                  <span>Delivered GMV</span>
                  <ScopeBadge filtered={isFiltered} />
                </span>
              }
              value={fmtINR(gmvDisplayed, true)}
              sub={`${fmtNum(sm?.delivered_orders)} delivered orders`}
              badge={isFiltered ? "Filtered slice" : "Exact clean"}
              badgeTone="blue"
              icon={IndianRupee}
            />
            <KpiCard
              label={
                <span className="inline-flex items-center gap-1.5 flex-wrap">
                  <span>Total Ad Spend</span>
                  <ScopeBadge filtered={isFiltered} />
                </span>
              }
              value={fmtINR(spendDisplayed, true)}
              sub={`${fmtNum(sm?.total_clicks)} clicks billed`}
              badge={isFiltered ? "Filtered slice" : "CPC total"}
              icon={Megaphone}
            />
            <KpiCard
              label={
                <span className="inline-flex items-center gap-1.5 flex-wrap">
                  <span>Click-Attributed ROAS</span>
                  <ScopeBadge filtered={false} />
                </span>
              }
              value={fmtX(hi?.observational_click_attributed_roas_24h)}
              sub="24h last-click · includes organic buyers"
              badge="Observational"
              badgeTone="amber"
              icon={Target}
            />
            <KpiCard
              label={
                <span className="inline-flex items-center gap-1.5 flex-wrap">
                  <span>Incremental ROAS</span>
                  <ScopeBadge filtered={false} />
                </span>
              }
              value={fmtX(hi?.incremental_roas?.estimate)}
              sub={`95% CI [${fmtX(hi?.incremental_roas?.ci_95_low)}, ${fmtX(hi?.incremental_roas?.ci_95_high)}]`}
              badge="Causal DiD"
              badgeTone="teal"
              icon={TrendingUp}
            />
            <KpiCard
              label={
                <span className="inline-flex items-center gap-1.5 flex-wrap">
                  <span>Incremental Orders</span>
                  <ScopeBadge filtered={false} />
                </span>
              }
              value={`+${fmtNum(Math.round(hi?.incremental_orders?.estimate || 0))}`}
              sub={`CPO ₹${hi?.cost_per_incremental_order_inr?.toFixed(2)} vs AOV ₹${overview.semantic_metrics.average_order_value.value}`}
              badge="p < 0.0001"
              badgeTone="teal"
              icon={ShoppingBag}
            />
            <KpiCard
              label={
                <span className="inline-flex items-center gap-1.5 flex-wrap">
                  <span>Boost Restaurants</span>
                  <ScopeBadge filtered={isFiltered} />
                </span>
              }
              value={fmtNum(sm?.boost_restaurants)}
              sub={`of ${fmtNum(sm?.total_restaurants)} restaurants in view`}
              badge="Staggered Waves"
              badgeTone="blue"
              icon={Store}
            />
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            <ChartCard
              title="Weekly Delivered GMV Trend"
              subtitle="Dataset weeks W1–W26 (ISO 2026-W15 to 2026-W40), pre-discount items value"
              badge={filters.city || "All India"}
              right={<ScopeBadge filtered={isFiltered} />}
            >
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={trendData}>
                    <defs>
                      <linearGradient id="gmvGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#2563eb" stopOpacity={0.22} />
                        <stop offset="95%" stopColor="#2563eb" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${v}M`} />
                    <Tooltip
                      formatter={(val, name, props) => [
                        fmtINR(props.payload.delivered_gmv_inr),
                        "Delivered GMV",
                      ]}
                      labelFormatter={(lbl, p) =>
                        p?.[0]?.payload
                          ? `${lbl} (${p[0].payload.iso_week}: ${p[0].payload.week_start})`
                          : lbl
                      }
                    />
                    <ReferenceLine
                      x="W9"
                      stroke="#0d9488"
                      strokeDasharray="4 4"
                      label={{ value: "W1 Launch", position: "insideTopLeft", fontSize: 10, fill: "#0d9488" }}
                    />
                    <ReferenceLine
                      x="W17"
                      stroke="#0284c7"
                      strokeDasharray="4 4"
                      label={{ value: "W2 Launch", position: "insideTopLeft", fontSize: 10, fill: "#0284c7" }}
                    />
                    <Area
                      type="monotone"
                      dataKey="gmvM"
                      stroke="#2563eb"
                      strokeWidth={2}
                      fill="url(#gmvGrad)"
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>

            <ChartCard
              title="Ad Spend vs Incremental GMV"
              subtitle="Full-panel comparison in INR millions (observational vs causal DiD)"
              badge="Causal Check"
              right={<ScopeBadge filtered={false} />}
            >
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={spendVsIncData} barSize={56}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${v}M`} />
                    <Tooltip formatter={(val) => [`₹${val}M`, "Amount"]} />
                    <Bar dataKey="value" radius={[6, 6, 0, 0]}>
                      {spendVsIncData.map((d, i) => (
                        <Cell key={i} fill={d.fill} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>

            <ChartCard
              title="Click-Attributed vs Incremental ROAS"
              subtitle={`Attribution overstates causal return by ${hi?.roas_overstatement_ratio}x (+${hi?.roas_gap_x?.toFixed(2)}x gap)`}
              badge="The AdTruth Gap"
              right={<ScopeBadge filtered={false} />}
            >
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={roasComparisonData} layout="vertical" barSize={36}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis type="number" domain={[0, 3.6]} tickFormatter={(v) => `${v}x`} tick={{ fontSize: 11 }} />
                    <YAxis type="category" dataKey="label" width={150} tick={{ fontSize: 11 }} />
                    <Tooltip formatter={(val) => [`${val}x`, "ROAS"]} />
                    <ReferenceLine x={1} stroke="#0f172a" strokeDasharray="3 3" label={{ value: "1x Break-even", position: "top", fontSize: 10 }} />
                    <Bar dataKey="value" radius={[0, 6, 6, 0]}>
                      {roasComparisonData.map((d, i) => (
                        <Cell key={i} fill={d.fill} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>

            <ChartCard
              title="City-Wise Delivered GMV & Causal iROAS"
              subtitle="All 9 canonical cities (full 6-month baseline)"
              right={<ScopeBadge filtered={false} />}
            >
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={cityData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="city" tick={{ fontSize: 10 }} angle={-15} textAnchor="end" height={45} />
                    <YAxis yAxisId="left" tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${v}M`} />
                    <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}x`} />
                    <Tooltip />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar yAxisId="left" dataKey="gmvM" name="GMV (₹M)" fill="#2563eb" radius={[4, 4, 0, 0]} />
                    <Bar yAxisId="right" dataKey="iROAS" name="iROAS (x)" fill="#0d9488" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>

            <ChartCard
              title="Top Campaigns by Ad Spend"
              subtitle={`Top 10 campaigns${filters.city ? ` in ${filters.city}` : ""}${filters.objective ? ` (${filters.objective})` : ""}${!isCampaignFiltered && isFiltered ? " · ignores week filter" : ""}`}
              right={<ScopeBadge filtered={isCampaignFiltered} />}
            >
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={topCampaignsData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="name" tick={{ fontSize: 10 }} />
                    <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${v}K`} />
                    <Tooltip formatter={(val, name) => [name === "spendK" ? `₹${val}K` : `${val}%`, name === "spendK" ? "Ad Spend" : "Viewable CTR"]} />
                    <Bar dataKey="spendK" name="Spend (₹K)" fill="#1e3a6d" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>

            <ChartCard
              title="Weekly Delivered Orders Trend"
              subtitle="Notice Week 21 dip reflects Kolkata Android 7.4.0 UPI regression"
              badge={filters.city || "All India"}
              right={<ScopeBadge filtered={isFiltered} />}
            >
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={trendData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} />
                    <Tooltip formatter={(val) => [fmtNum(val), "Delivered Orders"]} />
                    <ReferenceLine
                      x="W21"
                      stroke="#e11d48"
                      strokeDasharray="3 3"
                      label={{ value: "Kol v7.4.0", position: "insideTopLeft", fontSize: 10, fill: "#e11d48" }}
                    />
                    <Line type="monotone" dataKey="delivered_orders" stroke="#0d9488" strokeWidth={2} dot={{ r: 2 }} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>
          </div>

          <CaveatBanner items={overview.caveats} />
        </>
      )}
    </div>
  );
}
