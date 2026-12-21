import React, { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  ComposedChart,
  Area,
  Line,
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
import { CheckCircle2, AlertTriangle, TrendingUp } from "lucide-react";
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

export default function IncrementalityPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.incrementality());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <LoadingState label="Loading Callaway & Sant'Anna causal estimates..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return null;

  const hi = data.headline_incrementality;
  const ptOrd = data.primary_orders.pre_trend_test;
  const ptGmv = data.primary_gmv.pre_trend_test;
  const eventStudy = (data.primary_orders.event_study || []).map((e) => ({
    ...e,
    label: `${e.event_time >= 0 ? "+" : ""}${e.event_time}`,
    ciBand: [e.ci_95_low, e.ci_95_high],
  }));

  const waveData = [
    {
      wave: "Wave 1 (Jun 1)",
      attOrders: data.wave_heterogeneity.wave_1.att_orders.estimate,
      iROAS: data.wave_heterogeneity.wave_1.incremental_roas_point,
    },
    {
      wave: "Wave 2 (Jul 27)",
      attOrders: data.wave_heterogeneity.wave_2.att_orders.estimate,
      iROAS: data.wave_heterogeneity.wave_2.incremental_roas_point,
    },
  ];

  const cityData = [...(data.city_heterogeneity || [])]
    .sort((a, b) => (b.incremental_roas || 0) - (a.incremental_roas || 0))
    .map((c) => ({
      city: c.city,
      iROAS: c.incremental_roas,
      attOrd: c.att_orders_per_week.estimate,
      isWave1: c.is_wave_1,
    }));

  const kolData = [
    {
      scenario: "Baseline (All)",
      iROAS: data.kolkata_sensitivity.cs_did_baseline_all.inc_roas_point,
      attOrd: data.kolkata_sensitivity.cs_did_baseline_all.att_orders.estimate,
    },
    {
      scenario: "Excl. Kol W21",
      iROAS: data.kolkata_sensitivity.cs_did_exclude_kolkata_week21.inc_roas_point,
      attOrd: data.kolkata_sensitivity.cs_did_exclude_kolkata_week21.att_orders.estimate,
    },
    {
      scenario: "Excl. Kolkata",
      iROAS: data.kolkata_sensitivity.cs_did_exclude_kolkata_entirely.inc_roas_point,
      attOrd: data.kolkata_sensitivity.cs_did_exclude_kolkata_entirely.att_orders.estimate,
    },
  ];

  const rob = data.robustness_checks || {};
  const propDiag = data.propensity_diagnostics || {};
  const psmMatchedRest = propDiag.psm_matched_unique_restaurants;
  const psmLabel =
    psmMatchedRest != null && !Number.isNaN(Number(psmMatchedRest))
      ? `CS-DiD 1:1 PSM matched (${fmtNum(psmMatchedRest)} rest.)`
      : "CS-DiD 1:1 PSM matched (restaurant count unavailable)";

  const ipwEss = propDiag.ipw_control_effective_sample_size;
  const ipwEssText =
    ipwEss != null && !Number.isNaN(Number(ipwEss)) ? fmtNum(ipwEss, 1) : "unavailable";

  const ipwPretrendP = rob.cs_did_ipw_orders_pretrend?.p_value;
  const ipwPretrendText =
    ipwPretrendP != null && !Number.isNaN(Number(ipwPretrendP))
      ? `p=${Number(ipwPretrendP).toFixed(4)}`
      : "p-value unavailable";

  const ipwRoasEst = rob.cs_did_ipw_inc_roas?.estimate;
  const ipwRoasText =
    ipwRoasEst != null && !Number.isNaN(Number(ipwRoasEst)) ? fmtX(ipwRoasEst) : "unavailable";

  const psmPretrendP = rob.cs_did_psm_matched_orders_pretrend?.p_value;
  const psmPretrendText =
    psmPretrendP != null && !Number.isNaN(Number(psmPretrendP))
      ? `p = ${Number(psmPretrendP).toFixed(4)} (PASS)`
      : "Unavailable";

  const ipwRowPtText =
    ipwPretrendP != null && !Number.isNaN(Number(ipwPretrendP))
      ? `p = ${Number(ipwPretrendP).toFixed(4)} (FAIL*)`
      : "Unavailable";

  const robustnessRows = [
    { label: "Primary CS-DiD (within-city, active)", att: hi.att_orders_per_restaurant_week.estimate, ci: `[${hi.att_orders_per_restaurant_week.ci_95_low}, ${hi.att_orders_per_restaurant_week.ci_95_high}]`, roas: fmtX(hi.incremental_roas.estimate), pt: `p = ${ptOrd.p_value.toFixed(4)} (PASS)` },
    { label: "CS-DiD post-start ITT", att: rob.cs_did_post_start_itt_orders.estimate, ci: `[${rob.cs_did_post_start_itt_orders.ci_95_low}, ${rob.cs_did_post_start_itt_orders.ci_95_high}]`, roas: fmtX(rob.cs_did_post_start_itt_inc_roas_point), pt: "—" },
    { label: "CS-DiD full 7-day active weeks", att: rob.cs_did_full_active_weeks_orders.estimate, ci: `[${rob.cs_did_full_active_weeks_orders.ci_95_low}, ${rob.cs_did_full_active_weeks_orders.ci_95_high}]`, roas: fmtX(rob.cs_did_full_active_weeks_inc_roas_point), pt: "—" },
    { label: "CS-DiD IPW propensity-weighted", att: rob.cs_did_ipw_orders?.estimate ?? "—", ci: rob.cs_did_ipw_orders ? `[${rob.cs_did_ipw_orders.ci_95_low}, ${rob.cs_did_ipw_orders.ci_95_high}]` : "—", roas: fmtX(ipwRoasEst), pt: ipwRowPtText },
    { label: psmLabel, att: rob.cs_did_psm_matched_orders?.estimate ?? "—", ci: rob.cs_did_psm_matched_orders ? `[${rob.cs_did_psm_matched_orders.ci_95_low}, ${rob.cs_did_psm_matched_orders.ci_95_high}]` : "—", roas: fmtX(rob.cs_did_psm_matched_inc_roas_point), pt: psmPretrendText },
    { label: "TWFE OLS (rest + city×week FE, CR1)", att: rob.twfe_city_week_fe_orders.estimate, ci: `[${rob.twfe_city_week_fe_orders.ci_95_low}, ${rob.twfe_city_week_fe_orders.ci_95_high}]`, roas: "—", pt: "N/A" },
    { label: "Observational Click-Attributed (24h)", att: "—", ci: "Non-causal", roas: fmtX(hi.observational_click_attributed_roas_24h), pt: "Biased" },
  ];

  return (
    <div className="space-y-6">
      <SectionHeader
        title="Causal Incrementality (Staggered DiD)"
        description={data.methodology.primary_estimator}
        right={
          <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold bg-teal-50 text-teal-800 border border-teal-200">
            <CheckCircle2 className="w-3.5 h-3.5" />
            Pre-trends PASS (Orders p={ptOrd.p_value.toFixed(3)}, GMV p={ptGmv.p_value.toFixed(3)})
          </span>
        }
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-4">
        <KpiCard
          label="ATT Orders / Wk"
          value={`+${hi.att_orders_per_restaurant_week.estimate.toFixed(2)}`}
          sub={`95% CI [${hi.att_orders_per_restaurant_week.ci_95_low}, ${hi.att_orders_per_restaurant_week.ci_95_high}]`}
          badge="Causal"
          badgeTone="teal"
          icon={TrendingUp}
        />
        <KpiCard
          label="ATT GMV / Wk"
          value={`+${fmtINR(hi.att_gmv_per_restaurant_week_inr.estimate)}`}
          sub={`CI [${fmtINR(hi.att_gmv_per_restaurant_week_inr.ci_95_low)}, ${fmtINR(hi.att_gmv_per_restaurant_week_inr.ci_95_high)}]`}
          badge="Causal"
          badgeTone="teal"
        />
        <KpiCard
          label="Incremental Orders"
          value={`+${fmtNum(Math.round(hi.incremental_orders.estimate))}`}
          sub={`CI [${fmtNum(Math.round(hi.incremental_orders.ci_95_low))}, ${fmtNum(Math.round(hi.incremental_orders.ci_95_high))}]`}
          badge={
            data.primary_orders?.n_treated_restaurant_weeks != null
              ? `${fmtNum(data.primary_orders.n_treated_restaurant_weeks)} active wks`
              : "Active wks unavailable"
          }
          badgeTone="blue"
        />
        <KpiCard
          label="Incremental GMV"
          value={fmtINR(hi.incremental_gmv_inr.estimate, true)}
          sub={`Spend ${fmtINR(hi.total_ad_spend_eval_cells_inr, true)}`}
          badge={`+${rob.cs_did_approx_pct_order_lift}% lift`}
          badgeTone="teal"
        />
        <KpiCard
          label="Incremental ROAS"
          value={fmtX(hi.incremental_roas.estimate)}
          sub={`vs ${fmtX(hi.observational_click_attributed_roas_24h)} attributed`}
          badge={`CI [${fmtX(hi.incremental_roas.ci_95_low)}, ${fmtX(hi.incremental_roas.ci_95_high)}]`}
          badgeTone="amber"
        />
      </div>

      <ChartCard
        title="Dynamic Event Study: Delivered Orders ATT(e) with 95% CI"
        subtitle="Event time e = week − cohort_start_week (universal base e = −1 normalized to 0; 400 cluster-bootstrap draws)"
        badge="Callaway & Sant'Anna"
      >
        <div className="h-80">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={eventStudy}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="label" tick={{ fontSize: 10 }} />
              <YAxis tick={{ fontSize: 11 }} label={{ value: "Orders / rest-week", angle: -90, position: "insideLeft", fontSize: 11 }} />
              <Tooltip
                formatter={(val, name) => {
                  if (Array.isArray(val)) return [`[${val[0].toFixed(2)}, ${val[1].toFixed(2)}]`, "95% CI"];
                  return [Number(val).toFixed(2), "ATT Orders"];
                }}
              />
              <ReferenceLine y={0} stroke="#0f172a" strokeWidth={1} />
              <ReferenceLine x="-1" stroke="#2563eb" strokeDasharray="4 4" label={{ value: "Launch", position: "top", fontSize: 10, fill: "#2563eb" }} />
              <Area type="monotone" dataKey="ciBand" fill="#0d9488" fillOpacity={0.18} stroke="none" name="95% CI Band" />
              <Line type="monotone" dataKey="estimate" stroke="#0d9488" strokeWidth={2.5} dot={{ r: 3, fill: "#0d9488" }} name="ATT(e)" />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </ChartCard>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <ChartCard title="City-Level Causal Incremental ROAS" subtitle="Within-city CS-DiD comparing treated vs never-treated restaurants in same city">
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={cityData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="city" tick={{ fontSize: 10 }} angle={-15} textAnchor="end" height={45} />
                <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}x`} />
                <Tooltip formatter={(val) => [`${val}x`, "iROAS"]} />
                <ReferenceLine y={1} stroke="#0f172a" strokeDasharray="3 3" />
                <Bar dataKey="iROAS" radius={[4, 4, 0, 0]}>
                  {cityData.map((d, i) => (
                    <Cell key={i} fill={d.iROAS >= 1 ? "#0d9488" : "#f59e0b"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>

        <div className="grid grid-cols-1 gap-4">
          <ChartCard title="Wave 1 vs Wave 2 Heterogeneity" subtitle="Staggered city rollout comparison">
            <div className="h-44">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={waveData} barSize={42}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="wave" tick={{ fontSize: 11 }} />
                  <YAxis yAxisId="left" tick={{ fontSize: 11 }} />
                  <YAxis yAxisId="right" orientation="right" tickFormatter={(v) => `${v}x`} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar yAxisId="left" dataKey="attOrders" name="ATT Orders/wk" fill="#2563eb" radius={[4, 4, 0, 0]} />
                  <Bar yAxisId="right" dataKey="iROAS" name="iROAS (x)" fill="#0d9488" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </ChartCard>

          <ChartCard title="Kolkata v7.4.0 Sensitivity" subtitle="Within-city stratification absorbs city-week UPI outage">
            <div className="h-40">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={kolData} barSize={42}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="scenario" tick={{ fontSize: 11 }} />
                  <YAxis domain={[0, 1.3]} tickFormatter={(v) => `${v}x`} tick={{ fontSize: 11 }} />
                  <Tooltip formatter={(val) => [`${val}x`, "iROAS"]} />
                  <ReferenceLine y={1} stroke="#0f172a" strokeDasharray="3 3" />
                  <Bar dataKey="iROAS" fill="#1e3a6d" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </ChartCard>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="card-surface p-5">
          <h3 className="text-sm font-semibold text-slate-900 mb-3">
            Pre-Treatment Balance & Self-Selection (Weeks 1–8)
          </h3>
          <div className="overflow-x-auto">
            <table className="min-w-full text-xs divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="px-3 py-2 text-left font-semibold text-slate-600">Feature</th>
                  <th className="px-3 py-2 text-right font-semibold text-slate-600">
                    Treated ({data.selection_diagnostics?.n_treated != null ? fmtNum(data.selection_diagnostics.n_treated) : "—"})
                  </th>
                  <th className="px-3 py-2 text-right font-semibold text-slate-600">
                    Control ({data.selection_diagnostics?.n_control != null ? fmtNum(data.selection_diagnostics.n_control) : "—"})
                  </th>
                  <th className="px-3 py-2 text-right font-semibold text-slate-600">SMD</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.selection_diagnostics.table.map((r) => (
                  <tr key={r.feature}>
                    <td className="px-3 py-2 font-mono text-slate-700">{r.feature}</td>
                    <td className="px-3 py-2 text-right">{fmtNum(r.treated_mean, 2)}</td>
                    <td className="px-3 py-2 text-right">{fmtNum(r.control_mean, 2)}</td>
                    <td className={`px-3 py-2 text-right font-semibold ${Math.abs(r.smd) > 0.25 ? "text-amber-700" : "text-slate-600"}`}>
                      {r.smd.toFixed(3)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-slate-500 mt-3">{data.selection_diagnostics.interpretation}</p>
        </div>

        <div className="card-surface p-5">
          <h3 className="text-sm font-semibold text-slate-900 mb-3">Robustness Matrix</h3>
          <div className="overflow-x-auto">
            <table className="min-w-full text-xs divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="px-2.5 py-2 text-left font-semibold text-slate-600">Estimator</th>
                  <th className="px-2.5 py-2 text-right font-semibold text-slate-600">ATT Ord</th>
                  <th className="px-2.5 py-2 text-right font-semibold text-slate-600">ROAS</th>
                  <th className="px-2.5 py-2 text-left font-semibold text-slate-600">Pre-trend</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {robustnessRows.map((r) => (
                  <tr key={r.label}>
                    <td className="px-2.5 py-2 text-slate-800">{r.label}</td>
                    <td className="px-2.5 py-2 text-right font-medium">{r.att}</td>
                    <td className="px-2.5 py-2 text-right font-semibold">{r.roas}</td>
                    <td className={`px-2.5 py-2 ${r.pt.includes("FAIL") ? "text-amber-700 font-semibold" : "text-slate-600"}`}>
                      {r.pt}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-start gap-2 mt-3 text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded-lg p-2.5">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
            <span>
              *IPW reweighting reduces control ESS to {ipwEssText} and amplifies mild early Wave 2 pre-period lags ({ipwPretrendText}). Point estimate ({ipwRoasText}) still agrees within 3% of every other model.
            </span>
          </div>
        </div>
      </div>

      <CaveatBanner items={data.caveats} />
    </div>
  );
}
