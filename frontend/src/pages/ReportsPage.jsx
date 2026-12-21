import React, { useEffect, useState } from "react";
import { FileText } from "lucide-react";
import { api } from "../api/client";
import SimpleMarkdown from "../components/SimpleMarkdown";
import { LoadingState, ErrorState, SectionHeader } from "../components/ui";

export default function ReportsPage() {
  const [data, setData] = useState(null);
  const [activeId, setActiveId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.reports();
      setData(res);
      if (res.reports?.length) setActiveId(res.reports[0].id);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <LoadingState label="Loading analytical reports..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return null;

  const active = data.reports.find((r) => r.id === activeId) || data.reports[0];

  return (
    <div className="space-y-6">
      <SectionHeader
        title="Analytical Reports"
        description="Read-only view of all generated methodology, audit, cleaning, and incrementality reports from docs/."
      />

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        <div className="space-y-2">
          {data.reports.map((r) => (
            <button
              key={r.id}
              onClick={() => setActiveId(r.id)}
              className={`w-full text-left p-3.5 rounded-xl border transition ${
                r.id === active?.id
                  ? "bg-navy-950 text-white border-navy-900 shadow-sm"
                  : "bg-white text-slate-800 border-slate-200 hover:border-slate-300"
              }`}
            >
              <div className="flex items-center gap-2 text-xs font-semibold">
                <FileText className="w-3.5 h-3.5 shrink-0" />
                {r.title}
              </div>
              <p className={`text-[11px] mt-1 ${r.id === active?.id ? "text-slate-300" : "text-slate-500"}`}>
                {r.description}
              </p>
            </button>
          ))}
        </div>

        <div className="lg:col-span-3 card-surface p-6 overflow-x-auto">
          {active && <SimpleMarkdown content={active.content} />}
        </div>
      </div>
    </div>
  );
}
