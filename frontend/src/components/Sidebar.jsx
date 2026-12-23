import React from "react";
import {
  LayoutDashboard,
  TrendingUp,
  Megaphone,
  MapPin,
  ShieldAlert,
  Bot,
  HelpCircle,
  FileText,
  CheckCircle2,
  X,
  Store,
  SlidersHorizontal,
} from "lucide-react";

export const NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "incrementality", label: "Incrementality", icon: TrendingUp },
  { id: "campaigns", label: "Campaign Analytics", icon: Megaphone },
  { id: "cities", label: "City Performance", icon: MapPin },
  { id: "anomalies", label: "Anomaly Detective", icon: ShieldAlert },
  { id: "optimizer", label: "Budget Optimizer", icon: SlidersHorizontal },
  { id: "analyst", label: "AI Analyst", icon: Bot },
  { id: "questions", label: "Business Questions", icon: HelpCircle },
  { id: "reports", label: "Reports", icon: FileText },
  { id: "restaurant", label: "Restaurant Portal", icon: Store },
];

export default function Sidebar({ activePage, onSelect, apiStatus, mobileOpen, onClose }) {
  const navContent = (
    <div className="flex flex-col h-full bg-navy-950 text-slate-200 w-64 border-r border-navy-800">
      <div className="px-5 py-5 flex items-center justify-between border-b border-navy-800/80">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-brand-blue to-brand-teal flex items-center justify-center text-white font-bold text-sm shadow">
            A
          </div>
          <div>
            <div className="text-sm font-bold text-white tracking-tight">AdTruth AI</div>
            <div className="text-[10px] text-slate-400">Incrementality Platform</div>
          </div>
        </div>
        <button
          onClick={onClose}
          className="lg:hidden p-1 rounded text-slate-400 hover:text-white"
          aria-label="Close navigation"
        >
          <X className="w-5 h-5" />
        </button>
      </div>

      <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
        {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
          const active = activePage === id;
          return (
            <button
              key={id}
              onClick={() => {
                onSelect(id);
                onClose?.();
              }}
              className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                active
                  ? "bg-brand-blue text-white shadow-sm"
                  : "text-slate-300 hover:bg-navy-800 hover:text-white"
              }`}
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span>{label}</span>
            </button>
          );
        })}
      </nav>

      <div className="p-4 border-t border-navy-800/80 text-[11px] text-slate-400 space-y-1.5">
        <div className="flex items-center gap-2">
          <CheckCircle2
            className={`w-3.5 h-3.5 ${
              apiStatus === "ok" ? "text-teal-400" : "text-amber-400"
            }`}
          />
          <span className="text-slate-300 font-medium">
            {apiStatus === "ok" ? "DuckDB Connected" : "Checking backend..."}
          </span>
        </div>
        <div>Dataset: Apr 6 – Oct 4, 2026</div>
        <div>9 Cities · 1,080 Restaurants</div>
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden lg:block shrink-0">{navContent}</aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-slate-900/50" onClick={onClose} />
          <div className="relative z-10 h-full">{navContent}</div>
        </div>
      )}
    </>
  );
}
