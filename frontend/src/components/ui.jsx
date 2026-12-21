import React from "react";
import { AlertCircle, Loader2, Inbox } from "lucide-react";

export function KpiCard({ label, value, sub, badge, badgeTone = "neutral", icon: Icon }) {
  const toneClasses = {
    neutral: "bg-slate-100 text-slate-700",
    teal: "bg-teal-50 text-teal-700 border border-teal-200",
    blue: "bg-blue-50 text-blue-700 border border-blue-200",
    amber: "bg-amber-50 text-amber-800 border border-amber-200",
    rose: "bg-rose-50 text-rose-700 border border-rose-200",
  };
  return (
    <div className="card-surface p-5 flex flex-col justify-between gap-2 transition hover:border-slate-300">
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          {label}
        </span>
        {Icon && (
          <span className="p-1.5 rounded-lg bg-slate-50 text-slate-500 border border-slate-100">
            <Icon className="w-4 h-4" />
          </span>
        )}
      </div>
      <div className="text-2xl font-bold tracking-tight text-slate-900">{value}</div>
      <div className="flex items-center justify-between gap-2 flex-wrap">
        {sub && <span className="text-xs text-slate-500">{sub}</span>}
        {badge && (
          <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${toneClasses[badgeTone]}`}>
            {badge}
          </span>
        )}
      </div>
    </div>
  );
}

export function ChartCard({ title, subtitle, badge, right, children, className = "" }) {
  return (
    <div className={`card-surface p-5 ${className}`}>
      <div className="flex items-start justify-between gap-3 mb-4 flex-wrap">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
            {badge && (
              <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
                {badge}
              </span>
            )}
          </div>
          {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
        </div>
        {right}
      </div>
      {children}
    </div>
  );
}

export function LoadingState({ label = "Loading verified analytics..." }) {
  return (
    <div className="card-surface p-10 flex flex-col items-center justify-center gap-3 text-slate-500">
      <Loader2 className="w-6 h-6 animate-spin text-brand-blue" />
      <p className="text-sm font-medium">{label}</p>
    </div>
  );
}

export function ErrorState({ message, onRetry }) {
  return (
    <div className="bg-rose-50 border border-rose-200 rounded-xl p-6 flex items-start gap-3">
      <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
      <div className="flex-1">
        <h4 className="text-sm font-semibold text-rose-900">Unable to load analytics data</h4>
        <p className="text-xs text-rose-700 mt-1">{message}</p>
        {onRetry && (
          <button
            onClick={onRetry}
            className="mt-3 text-xs font-semibold px-3 py-1.5 rounded-lg bg-rose-600 text-white hover:bg-rose-700 transition"
          >
            Retry request
          </button>
        )}
      </div>
    </div>
  );
}

export function EmptyState({ title = "No matching records", description = "Try adjusting your active filters." }) {
  return (
    <div className="card-surface p-10 flex flex-col items-center justify-center gap-2 text-center">
      <Inbox className="w-6 h-6 text-slate-400" />
      <p className="text-sm font-semibold text-slate-700">{title}</p>
      <p className="text-xs text-slate-500">{description}</p>
    </div>
  );
}

export function CaveatBanner({ items = [], title = "Methodology & Caveats" }) {
  if (!items || items.length === 0) return null;
  return (
    <div className="bg-slate-100/80 border border-slate-200 rounded-xl p-4">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
        {title}
      </div>
      <ul className="space-y-1 text-xs text-slate-600 list-disc pl-4">
        {items.map((item, idx) => (
          <li key={idx}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

export function SectionHeader({ title, description, right }) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-6">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-900">{title}</h1>
        {description && <p className="text-sm text-slate-500 mt-0.5">{description}</p>}
      </div>
      {right}
    </div>
  );
}
