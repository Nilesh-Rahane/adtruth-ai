import React, { useCallback, useEffect, useState } from "react";
import {
  ResponsiveContainer,
  ComposedChart,
  Bar,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  Cell,
} from "recharts";
import {
  Store,
  Lock,
  LogOut,
  IndianRupee,
  ShoppingBag,
  Megaphone,
  MousePointerClick,
  Target,
  TrendingUp,
  Info,
  Lightbulb,
  ShieldAlert,
  Calendar,
} from "lucide-react";
import { api } from "../api/client";
import { fmtINR, fmtNum, fmtX, fmtPct } from "../utils/format";
import {
  KpiCard,
  ChartCard,
  LoadingState,
  ErrorState,
  CaveatBanner,
  SectionHeader,
} from "../components/ui";

function CampaignStatusBadge({ campaign }) {
  if (!campaign) {
    return (
      <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 border border-slate-200">
        Not on Boost
      </span>
    );
  }
  if (campaign.status === "completed_early") {
    return (
      <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-amber-50 text-amber-800 border border-amber-200">
        Completed Early
      </span>
    );
  }
  return (
    <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-teal-50 text-teal-700 border border-teal-200">
      Active Through Period End
    </span>
  );
}

function buildRecommendations(portal) {
  const { summary, campaign, weekly_performance: weekly = [] } = portal;
  const recs = [];

  if (!campaign) {
    recs.push({
      title: "No Boost campaign recorded",
      body: "Your restaurant has not run a Tomato Boost ad campaign in this 26-week period. All recorded sales come from organic orders.",
    });
    return recs;
  }

  if (campaign.status === "completed_early") {
    recs.push({
      title: "Campaign ended before October 4, 2026",
      body: `Your campaign ran from ${campaign.start_date} to ${campaign.end_date} (${campaign.duration_days} days). Performance after ${campaign.end_date} reflects organic demand without active ad spend.`,
    });
  }

  if (Number(summary.ad_spend_inr || 0) <= 0) {
    recs.push({
      title: "No advertising spend recorded",
      body: "No billed ad clicks or spend were recorded for this restaurant, so click-attributed ROAS is not applicable.",
    });
  } else if (Number(summary.attributed_orders_24h || 0) === 0) {
    recs.push({
      title: "No 24-hour click-attributed orders recorded",
      body: "Ad clicks were recorded, but none matched a delivered order within 24 hours. Review campaign targeting, menu pricing, and checkout availability.",
    });
  } else {
    const clickToOrder = summary.ad_clicks > 0 ? summary.attributed_orders_24h / summary.ad_clicks : null;
    recs.push({
      title: "Review repeat vs. new customer lift",
      body: `Your ads recorded ${fmtNum(summary.attributed_orders_24h)} orders within 24 hours of a click${
        clickToOrder !== null ? ` (${fmtPct(clickToOrder)} click-to-order rate)` : ""
      }. Remember that click-attributed sales include loyal customers who may have ordered without an ad.`,
    });
  }

  const preStartSpend = weekly
    .filter((w) => !w.is_active_campaign_week && Number(w.ad_spend_inr || 0) > 0)
    .reduce((acc, w) => acc + Number(w.ad_spend_inr || 0), 0);

  if (preStartSpend > 0) {
    recs.push({
      title: "Spend recorded outside active campaign weeks",
      body: `${fmtINR(preStartSpend)} in ad spend appeared outside your scheduled active campaign weeks. Confirm campaign start/end schedule alignment with your account manager.`,
    });
  }

  if (weekly.length < 4) {
    recs.push({
      title: "Limited weekly history available",
      body: "More campaign weeks are needed to evaluate week-over-week stability.",
    });
  }

  return recs;
}

export default function RestaurantPortalPage() {
  const [portal, setPortal] = useState(null);
  const [loading, setLoading] = useState(true);
  const [authRequired, setAuthRequired] = useState(false);
  const [accessDenied, setAccessDenied] = useState(null);
  const [error, setError] = useState(null);

  const [restaurantId, setRestaurantId] = useState("");
  const [accessCode, setAccessCode] = useState("");
  const [loginError, setLoginError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [demoSubmitting, setDemoSubmitting] = useState(false);

  const loadPortal = useCallback(async () => {
    setLoading(true);
    setError(null);
    setAccessDenied(null);
    try {
      const data = await api.restaurantPortal();
      setPortal(data);
      setAuthRequired(false);
    } catch (err) {
      if (err?.status === 401) {
        setPortal(null);
        setAuthRequired(true);
      } else if (err?.status === 403) {
        setPortal(null);
        setAccessDenied(err.message || "Access denied for the requested restaurant.");
      } else {
        setError(err.message || "Unable to load Restaurant Portal.");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadPortal();
  }, [loadPortal]);

  const handleLogin = async (e) => {
    e.preventDefault();
    const cleanId = restaurantId.trim();
    const cleanCode = accessCode.trim();
    if (!cleanId) {
      setLoginError("Please enter your Restaurant ID (for example, RAHM001).");
      return;
    }
    if (!cleanCode) {
      setLoginError("Please enter the Demo Access Code.");
      return;
    }
    setSubmitting(true);
    setLoginError(null);
    try {
      await api.createRestaurantSession(cleanId, cleanCode);
      setAccessCode("");
      await loadPortal();
    } catch (err) {
      if (err?.status === 429) {
        setLoginError("Too many sign-in attempts. Please wait a moment and try again.");
      } else {
        setLoginError(err.message || "Sign-in failed. Check your Restaurant ID and access code.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoLogin = async () => {
    setDemoSubmitting(true);
    setLoginError(null);
    try {
      await api.createRestaurantDemoSession();
      setAccessCode("");
      await loadPortal();
    } catch (err) {
      if (err?.status === 429) {
        setLoginError("Too many demo session requests. Please wait a moment and try again.");
      } else {
        setLoginError(err.message || "Unable to start demo session.");
      }
    } finally {
      setDemoSubmitting(false);
    }
  };

  const handleLogout = async () => {
    try {
      await api.logoutRestaurantSession();
    } catch {
      // Clear local state regardless so user returns to login
    } finally {
      setPortal(null);
      setAuthRequired(true);
      setAccessDenied(null);
      setError(null);
    }
  };

  if (loading) {
    return <LoadingState label="Checking your Restaurant Portal session..." />;
  }

  if (accessDenied) {
    return (
      <div className="max-w-lg mx-auto mt-10 bg-rose-50 border border-rose-200 rounded-xl p-6 space-y-3">
        <div className="flex items-center gap-2 text-rose-900 font-semibold text-sm">
          <ShieldAlert className="w-5 h-5 text-rose-600" />
          <span>Access Denied</span>
        </div>
        <p className="text-xs text-rose-800 leading-relaxed">{accessDenied}</p>
        <button
          onClick={handleLogout}
          className="text-xs font-semibold px-3 py-1.5 rounded-lg bg-rose-600 text-white hover:bg-rose-700 transition"
        >
          Sign in with another restaurant
        </button>
      </div>
    );
  }

  if (error) {
    return <ErrorState message={error} onRetry={loadPortal} />;
  }

  if (authRequired || !portal) {
    return (
      <div className="max-w-md mx-auto mt-6">
        <div className="card-surface p-6 sm:p-8 space-y-5">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-blue-50 border border-blue-200 flex items-center justify-center text-brand-blue">
              <Store className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">Restaurant Partner Portal</h1>
              <p className="text-xs text-slate-500">
                Sign in to view your restaurant&apos;s isolated campaign &amp; sales performance
              </p>
            </div>
          </div>

          <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs text-slate-600 flex items-start gap-2">
            <Lock className="w-4 h-4 text-slate-500 shrink-0 mt-0.5" />
            <span>
              <strong>Demo Authentication:</strong> Uses a server-verified demo access code and an
              HttpOnly session cookie scoped strictly to your Restaurant ID.
            </span>
          </div>

          <form onSubmit={handleLogin} className="space-y-4">
            <div>
              <label htmlFor="restaurant-id-input" className="block text-xs font-semibold text-slate-700 mb-1">
                Restaurant ID
              </label>
              <input
                id="restaurant-id-input"
                type="text"
                value={restaurantId}
                onChange={(e) => setRestaurantId(e.target.value)}
                placeholder="e.g. RAHM001"
                autoComplete="off"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-brand-blue"
              />
            </div>

            <div>
              <label htmlFor="restaurant-code-input" className="block text-xs font-semibold text-slate-700 mb-1">
                Demo Access Code
              </label>
              <input
                id="restaurant-code-input"
                type="password"
                value={accessCode}
                onChange={(e) => setAccessCode(e.target.value)}
                placeholder="Enter demo access code"
                autoComplete="current-password"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-brand-blue"
              />
            </div>

            {loginError && (
              <div className="rounded-lg bg-rose-50 border border-rose-200 px-3 py-2 text-xs text-rose-700">
                {loginError}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting || demoSubmitting}
              className="w-full py-2.5 px-4 rounded-lg bg-brand-blue text-white text-sm font-semibold hover:bg-blue-700 disabled:opacity-60 transition"
            >
              {submitting ? "Verifying session..." : "Open My Restaurant Portal"}
            </button>
          </form>

          <div className="pt-4 border-t border-slate-200 space-y-2.5">
            <div className="text-[11px] text-slate-500">
              <strong>Judge Demo Access:</strong> Explore a read-only synthetic sample restaurant
              without manual credentials.
            </div>
            <button
              type="button"
              onClick={handleDemoLogin}
              disabled={submitting || demoSubmitting}
              className="w-full py-2 px-4 rounded-lg border border-teal-300 bg-teal-50 text-teal-800 text-sm font-semibold hover:bg-teal-100 disabled:opacity-60 transition"
            >
              {demoSubmitting ? "Starting Demo Session..." : "Explore Demo Dashboard"}
            </button>
          </div>
        </div>
      </div>
    );
  }

  const { restaurant, summary, campaign, weekly_performance: weekly = [], platform_causal_context: pcc = {} } = portal;
  const recommendations = buildRecommendations(portal);

  const chartData = weekly.map((w) => ({
    label: `W${w.dataset_week}`,
    isoWeek: w.iso_week,
    weekStart: w.week_start_date,
    deliveredGmv: Number(w.delivered_gmv_inr || 0),
    attributedGmv: Number(w.attributed_gmv_24h_inr || 0),
    adSpend: Number(w.ad_spend_inr || 0),
    isActive: Boolean(w.is_active_campaign_week),
  }));

  const ciLow = pcc?.platform_causal_iroas_ci_95?.[0];
  const ciHigh = pcc?.platform_causal_iroas_ci_95?.[1];

  return (
    <div className="space-y-6">
      <SectionHeader
        title={restaurant.name}
        description={`${restaurant.city} · ${restaurant.cuisine}${
          restaurant.rating != null ? ` · ★ ${restaurant.rating.toFixed(1)}` : ""
        } · ID ${restaurant.restaurant_id}`}
        right={
          <div className="flex items-center gap-2.5 flex-wrap">
            <CampaignStatusBadge campaign={campaign} />
            <button
              onClick={handleLogout}
              className="inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 transition"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span>Logout</span>
            </button>
          </div>
        }
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <KpiCard
          label="Total Sales (Delivered GMV)"
          value={fmtINR(summary.delivered_gmv_inr)}
          sub="26-week delivered items value"
          icon={IndianRupee}
        />
        <KpiCard
          label="Delivered Orders"
          value={fmtNum(summary.delivered_orders)}
          sub="Completed customer orders"
          icon={ShoppingBag}
        />
        <KpiCard
          label="Your Advertising Spend"
          value={fmtINR(summary.ad_spend_inr)}
          sub="Total billed click cost"
          icon={Megaphone}
        />
        <KpiCard
          label="Ad Clicks"
          value={fmtNum(summary.ad_clicks)}
          sub={
            summary.viewable_ctr != null
              ? `Viewable CTR ${fmtPct(summary.viewable_ctr)}`
              : "No viewable impressions"
          }
          icon={MousePointerClick}
        />
        <KpiCard
          label="Attributed Orders (24h Last Click)"
          value={fmtNum(summary.attributed_orders_24h)}
          sub="Delivered within 24h of ad click"
          badge="Observational"
          badgeTone="amber"
          icon={Target}
        />
        <KpiCard
          label="Attributed GMV (24h Last Click)"
          value={fmtINR(summary.attributed_gmv_24h_inr)}
          sub="Sales linked to recent ad clicks"
          badge="Observational"
          badgeTone="amber"
          icon={IndianRupee}
        />
        <KpiCard
          label="Click-Attributed ROAS (24h Last Click)"
          value={summary.click_attributed_roas != null ? fmtX(summary.click_attributed_roas) : "—"}
          sub="This measures sales credited to ad clicks. It does not prove that every credited order was caused by advertising."
          badge="Not causal iROAS"
          badgeTone="amber"
          icon={TrendingUp}
        />
      </div>

      <ChartCard
        title="Weekly Sales, Ad-Attributed Sales & Ad Spend"
        subtitle="Bars highlight active Boost campaign weeks (green) vs. non-campaign weeks (slate)"
        badge="W1–W26"
      >
        {chartData.length === 0 ? (
          <p className="text-xs text-slate-500 py-8 text-center">No weekly records available.</p>
        ) : (
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${Math.round(v / 1000)}k`} />
                <Tooltip
                  formatter={(val, name) => [fmtINR(val), name]}
                  labelFormatter={(lbl, p) =>
                    p?.[0]?.payload
                      ? `${lbl} (${p[0].payload.isoWeek} · ${p[0].payload.weekStart})${
                          p[0].payload.isActive ? " · Active Campaign" : ""
                        }`
                      : lbl
                  }
                />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="deliveredGmv" name="Delivered GMV" radius={[4, 4, 0, 0]}>
                  {chartData.map((entry, idx) => (
                    <Cell key={idx} fill={entry.isActive ? "#0d9488" : "#cbd5e1"} />
                  ))}
                </Bar>
                <Line
                  type="monotone"
                  dataKey="attributedGmv"
                  name="Attributed GMV (24h)"
                  stroke="#2563eb"
                  strokeWidth={2}
                  dot={false}
                />
                <Line
                  type="monotone"
                  dataKey="adSpend"
                  name="Ad Spend"
                  stroke="#d97706"
                  strokeWidth={2}
                  dot={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </ChartCard>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <ChartCard title="Your Boost Campaign Summary" subtitle="Schedule, bidding, and budget configuration">
          {!campaign ? (
            <div className="rounded-lg bg-slate-50 border border-slate-200 p-4 text-xs text-slate-600 flex items-start gap-2.5">
              <Calendar className="w-4 h-4 text-slate-400 shrink-0 mt-0.5" />
              <span>
                No Tomato Boost campaign was run for this restaurant during April–October 2026.
              </span>
            </div>
          ) : (
            <dl className="grid grid-cols-2 gap-3 text-xs">
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <dt className="text-slate-500">Campaign Objective</dt>
                <dd className="font-semibold text-slate-900 mt-0.5 capitalize">{campaign.objective}</dd>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <dt className="text-slate-500">Daily Budget</dt>
                <dd className="font-semibold text-slate-900 mt-0.5">{fmtINR(campaign.daily_budget_inr)}</dd>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <dt className="text-slate-500">CPC Bid</dt>
                <dd className="font-semibold text-slate-900 mt-0.5">{fmtINR(campaign.cpc_bid_inr)}</dd>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <dt className="text-slate-500">Duration</dt>
                <dd className="font-semibold text-slate-900 mt-0.5">{campaign.duration_days} days</dd>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <dt className="text-slate-500">Start Date</dt>
                <dd className="font-semibold text-slate-900 mt-0.5">{campaign.start_date}</dd>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <dt className="text-slate-500">End Date</dt>
                <dd className="font-semibold text-slate-900 mt-0.5">{campaign.end_date}</dd>
              </div>
            </dl>
          )}
        </ChartCard>

        <div className="card-surface p-5 border-teal-200 bg-teal-50/40 space-y-3">
          <div className="flex items-start justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2">
              <Info className="w-4 h-4 text-teal-700 shrink-0" />
              <h3 className="text-sm font-semibold text-slate-900">Platform Causal Reality Check</h3>
            </div>
            <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-teal-100 text-teal-800 border border-teal-200">
              Platform-wide evidence — not your restaurant&apos;s individual causal result
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="p-3 rounded-lg bg-white border border-teal-100">
              <div className="text-slate-500">Platform-wide causal iROAS</div>
              <div className="text-base font-bold text-slate-900 mt-0.5">
                {pcc?.platform_causal_iroas != null ? fmtX(pcc.platform_causal_iroas, 4) : "0.9973x"}
              </div>
            </div>
            <div className="p-3 rounded-lg bg-white border border-teal-100">
              <div className="text-slate-500">95% Confidence Interval</div>
              <div className="text-base font-bold text-slate-900 mt-0.5">
                {ciLow != null && ciHigh != null
                  ? `${fmtX(ciLow, 4)}–${fmtX(ciHigh, 4)}`
                  : "0.7559x–1.2745x"}
              </div>
            </div>
            <div className="p-3 rounded-lg bg-white border border-teal-100">
              <div className="text-slate-500">Platform incremental orders</div>
              <div className="font-semibold text-slate-900 mt-0.5">
                approximately {fmtNum(pcc?.platform_incremental_orders ?? 13501)}
              </div>
            </div>
            <div className="p-3 rounded-lg bg-white border border-teal-100">
              <div className="text-slate-500">Platform incremental GMV</div>
              <div className="font-semibold text-slate-900 mt-0.5">
                approximately {fmtINR(pcc?.platform_incremental_gmv_inr ?? 7752444)}
              </div>
            </div>
          </div>

          <p className="text-xs text-slate-700 leading-relaxed">
            Your restaurant&apos;s click-attributed sales are not the same as additional sales caused
            by advertising. Across the full platform, the estimated causal return is approximately
            ₹1.00 per ₹1 spent, with uncertainty shown by the confidence interval. This is a
            platform-wide estimate, not an individual restaurant result.
          </p>
        </div>
      </div>

      <ChartCard title="Actionable Recommendations" subtitle="Based strictly on your restaurant's recorded data">
        <div className="space-y-3">
          {recommendations.map((rec, i) => (
            <div
              key={i}
              className="flex items-start gap-2.5 p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs"
            >
              <Lightbulb className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold text-slate-900">{rec.title}</div>
                <p className="text-slate-600 mt-0.5 leading-relaxed">{rec.body}</p>
              </div>
            </div>
          ))}
        </div>
      </ChartCard>

      <CaveatBanner
        title="Data & Privacy Scope"
        items={[
          "This portal displays only data for your authenticated Restaurant ID using a server-verified HttpOnly session.",
          "Restaurant-level session counts and session conversion rates are not tracked in the underlying dataset and are not estimated.",
        ]}
      />
    </div>
  );
}
