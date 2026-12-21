import React, { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Search, Code2 } from "lucide-react";
import { api } from "../api/client";
import { LoadingState, ErrorState, EmptyState, SectionHeader } from "../components/ui";

export default function QuestionsPage() {
  const [data, setData] = useState(null);
  const [search, setSearch] = useState("");
  const [openSql, setOpenSql] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.questions());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <LoadingState label="Loading all 15 business questions..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return null;

  const filtered = data.questions.filter(
    (q) =>
      q.question.toLowerCase().includes(search.toLowerCase()) ||
      q.answer.toLowerCase().includes(search.toLowerCase()) ||
      q.metric_key.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="space-y-6">
      <SectionHeader
        title="15 Business Questions"
        description={`Independently verified against DuckDB clean.* tables (${data.period}).`}
        right={
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search questions or metrics..."
              className="pl-9 pr-3 py-2 text-xs bg-white border border-slate-200 rounded-xl focus:outline-none focus:border-brand-blue w-64 shadow-sm"
            />
          </div>
        }
      />

      {filtered.length === 0 ? (
        <EmptyState />
      ) : (
        <div className="space-y-3">
          {filtered.map((q) => {
            const expanded = Boolean(openSql[q.id]);
            return (
              <div key={q.id} className="card-surface p-5">
                <div className="flex items-start justify-between gap-4 flex-wrap">
                  <div className="flex-1 min-w-[240px]">
                    <div className="flex items-center gap-2 mb-1">
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-navy-900 text-white">
                        Q{q.id}
                      </span>
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-600">
                        {q.metric_key}
                      </span>
                    </div>
                    <h3 className="text-sm font-semibold text-slate-900">{q.question}</h3>
                    <div className="text-base font-bold text-brand-teal mt-1.5">
                      {q.answer.replaceAll("T00:00:00.000", "")}
                    </div>
                  </div>

                  <button
                    onClick={() => setOpenSql((s) => ({ ...s, [q.id]: !s[q.id] }))}
                    className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 transition"
                  >
                    <Code2 className="w-3.5 h-3.5" />
                    SQL Evidence
                    {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                  </button>
                </div>

                <div className="mt-3 pt-3 border-t border-slate-100 grid grid-cols-1 md:grid-cols-2 gap-2 text-xs text-slate-600">
                  <div>
                    <span className="font-semibold text-slate-700">Filters: </span>
                    {q.filters}
                  </div>
                  <div>
                    <span className="font-semibold text-slate-700">Caveat: </span>
                    {q.caveat}
                  </div>
                </div>

                {expanded && (
                  <pre className="mt-3 bg-navy-950 text-slate-100 rounded-lg p-3 overflow-x-auto text-[11px] font-mono">
                    {q.sql}
                  </pre>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
