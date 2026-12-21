import React, { useEffect, useState, useRef } from "react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from "recharts";
import {
  Bot,
  Send,
  Wrench,
  Sparkles,
  Info,
  Loader2,
  ShieldCheck,
  AlertTriangle,
  Cpu,
  Lock,
} from "lucide-react";
import { api } from "../api/client";
import SimpleMarkdown from "../components/SimpleMarkdown";
import { SectionHeader } from "../components/ui";

function formatModeBadge(mode) {
  if (typeof mode !== "string" || !mode.trim()) return null;
  if (mode === "llm_tool_calling") {
    return {
      label: "AI Analyst · Live LLM",
      className: "bg-teal-50 text-teal-800 border-teal-200",
      isLive: true,
    };
  }
  if (mode === "tool_grounded_fallback") {
    return {
      label: "Deterministic Fallback",
      className: "bg-slate-100 text-slate-700 border-slate-200",
      isLive: false,
    };
  }
  const readable = mode.replace(/_/g, " ").trim();
  return {
    label: `Mode: ${readable}`,
    className: "bg-slate-100 text-slate-700 border-slate-200",
    isLive: false,
  };
}

function sanitizeNotice(notice) {
  if (typeof notice !== "string") return null;
  let cleaned = notice.trim();
  if (!cleaned) return null;
  cleaned = cleaned
    .replace(/Bearer\s+[A-Za-z0-9._\-]+/gi, "Bearer [redacted]")
    .replace(/\b(?:gsk|sk)_[A-Za-z0-9_\-]{8,}\b/g, "[redacted_key]")
    .replace(/Authorization\s*:\s*[^\s,;]+/gi, "Authorization: [redacted]");
  const firstLine = cleaned.split(/\r?\n/)[0].trim();
  if (/^Traceback\b/i.test(firstLine)) {
    return "LLM provider unavailable. Returning verified tool-grounded analysis.";
  }
  return firstLine.length > 260 ? `${firstLine.slice(0, 257)}...` : firstLine;
}

function parseGroundingAudit(audit) {
  if (!audit || typeof audit !== "object" || Array.isArray(audit)) return null;
  if (typeof audit.verified !== "boolean") return null;

  const ungroundedClaims = Array.isArray(audit.ungrounded_ci_claims)
    ? audit.ungrounded_ci_claims.filter((c) => typeof c === "string" && c.trim())
    : [];
  const verifiedCiCount =
    typeof audit.verified_ci_count === "number" && Number.isFinite(audit.verified_ci_count)
      ? audit.verified_ci_count
      : null;

  const isVerified = audit.verified === true && ungroundedClaims.length === 0;
  return {
    isVerified,
    verifiedCiCount,
    ungroundedCount: ungroundedClaims.length,
  };
}

function formatProviderModel(metaObj) {
  if (!metaObj || typeof metaObj !== "object") return null;
  const provider =
    typeof metaObj.provider === "string" && metaObj.provider.trim()
      ? metaObj.provider.trim()
      : null;
  const model =
    typeof metaObj.model === "string" && metaObj.model.trim() ? metaObj.model.trim() : null;

  if (model && provider) return `${provider} · ${model}`;
  if (model) return model;
  if (metaObj.mode === "llm_tool_calling" && provider) return provider;
  return null;
}

export default function AnalystPage() {
  const [meta, setMeta] = useState({
    suggestions: [],
    tools: [],
    llm_configured: false,
    provider: null,
    model: null,
  });
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [session, setSession] = useState({
    authenticated: false,
    auth_required: false,
    access_code_required: false,
    public_demo_mode: false,
    checked: false,
  });
  const [accessCode, setAccessCode] = useState("");
  const [authLoading, setAuthLoading] = useState(false);
  const endRef = useRef(null);

  useEffect(() => {
    api
      .analystSuggestions()
      .then((data) => {
        if (data && typeof data === "object") {
          setMeta({
            suggestions: Array.isArray(data.suggestions) ? data.suggestions : [],
            tools: Array.isArray(data.tools) ? data.tools : [],
            llm_configured: Boolean(data.llm_configured),
            provider: typeof data.provider === "string" ? data.provider : null,
            model: typeof data.model === "string" ? data.model : null,
          });
        }
      })
      .catch((err) => setError(err.message));

    api
      .analystSession()
      .then(async (s) => {
        if (s && typeof s === "object") {
          if (s.auth_required && !s.authenticated && !s.access_code_required) {
            try {
              const issued = await api.createAnalystSession("");
              setSession({ ...issued, checked: true });
              return;
            } catch {
              // Fall through to manual session state
            }
          }
          setSession({
            authenticated: Boolean(s.authenticated),
            auth_required: Boolean(s.auth_required),
            access_code_required: Boolean(s.access_code_required),
            public_demo_mode: Boolean(s.public_demo_mode),
            checked: true,
          });
        }
      })
      .catch(() => {
        // Keep existing compatibility if session endpoint is mocked/absent
        setSession((prev) => ({ ...prev, checked: true }));
      });
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  const unlockSession = async (e) => {
    e.preventDefault();
    if (authLoading) return;
    setError(null);
    setAuthLoading(true);
    try {
      const issued = await api.createAnalystSession(accessCode);
      setSession({ ...issued, checked: true });
      setAccessCode("");
    } catch (err) {
      setError(err.message);
    } finally {
      setAuthLoading(false);
    }
  };

  const sendQuestion = async (qText) => {
    const q = (qText ?? input).trim();
    if (!q || loading) return;
    setError(null);
    setInput("");

    if (session.auth_required && !session.authenticated && !session.access_code_required) {
      try {
        const issued = await api.createAnalystSession("");
        setSession({ ...issued, checked: true });
      } catch (err) {
        setError(err.message);
        return;
      }
    }

    const historyPayload = messages
      .filter((m) => (m.role === "user" || m.role === "assistant") && typeof m.content === "string" && m.content.trim())
      .map((m) => ({ role: m.role, content: m.content }));

    setMessages((prev) => [...prev, { role: "user", content: q }]);
    setLoading(true);
    try {
      const res = await api.askAnalyst(q, historyPayload);
      const safeMeta = res && typeof res === "object" ? res : null;
      const safeAnswer =
        safeMeta && typeof safeMeta.answer === "string" ? safeMeta.answer : "";
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: safeAnswer,
          meta: safeMeta,
        },
      ]);
    } catch (err) {
      if (String(err.message || "").toLowerCase().includes("authentication") || String(err.message || "").toLowerCase().includes("session")) {
        setSession((prev) => ({ ...prev, authenticated: false }));
      }
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const latestAssistantMeta = [...messages]
    .reverse()
    .find((m) => m.role === "assistant" && m.meta && typeof m.meta === "object")?.meta;
  const latestModeBadge = formatModeBadge(latestAssistantMeta?.mode);
  const latestGrounding = parseGroundingAudit(latestAssistantMeta?.grounding_audit);
  const latestNotice = sanitizeNotice(latestAssistantMeta?.llm_notice);

  const configuredProviderParts = [
    meta.provider ? meta.provider : null,
    meta.model ? meta.model : null,
  ].filter(Boolean);

  return (
    <div className="space-y-4 flex flex-col min-h-[calc(100vh-8rem)]">
      <SectionHeader
        title="AI Analyst"
        description="Tool-calling analytics agent grounded strictly in verified DuckDB services and semantic metric definitions."
        right={
          <div className="flex items-center gap-2 flex-wrap justify-end">
            <span
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold border ${
                meta.llm_configured
                  ? "bg-teal-50 text-teal-800 border-teal-200"
                  : "bg-blue-50 text-blue-800 border-blue-200"
              }`}
              title={
                meta.llm_configured
                  ? "Configured LLM provider; individual replies may still use deterministic fallback if the provider is unavailable."
                  : "No LLM API key configured; queries use deterministic tool-grounded synthesis."
              }
            >
              <Wrench className="w-3.5 h-3.5" />
              {meta.llm_configured
                ? `LLM Configured${configuredProviderParts.length ? ` (${configuredProviderParts.join(" · ")})` : ""}`
                : "Tool-Grounded Mode (No LLM Key)"}
            </span>

            {session.checked && session.public_demo_mode && session.authenticated && (
              <span
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full text-[11px] font-semibold border bg-emerald-50 text-emerald-800 border-emerald-200"
                title="Public Demo Mode: a restricted, signed HttpOnly session is active automatically with CSRF and rate-limit protections."
              >
                <ShieldCheck className="w-3 h-3" />
                Public Demo · Protected Session
              </span>
            )}

            {latestModeBadge && (
              <span
                className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full text-[11px] font-semibold border ${
                  latestGrounding && !latestGrounding.isVerified
                    ? "bg-rose-50 text-rose-800 border-rose-200"
                    : latestNotice
                    ? "bg-amber-50 text-amber-800 border-amber-200"
                    : latestModeBadge.className
                }`}
              >
                {latestGrounding && !latestGrounding.isVerified ? (
                  <>
                    <AlertTriangle className="w-3 h-3" />
                    Latest Reply: Grounding Warning
                  </>
                ) : latestNotice ? (
                  <>
                    <AlertTriangle className="w-3 h-3" />
                    Latest Reply: Fallback Notice
                  </>
                ) : (
                  <>Latest Reply: {latestModeBadge.label}</>
                )}
              </span>
            )}
          </div>
        }
      />

      {session.checked && session.auth_required && !session.authenticated && session.access_code_required && (
        <form
          onSubmit={unlockSession}
          className="bg-amber-50 border border-amber-200 rounded-xl px-4 py-3 flex items-center justify-between gap-3 flex-wrap text-xs text-amber-900"
        >
          <div className="flex items-start gap-2.5 max-w-2xl">
            <Lock className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
            <div>
              <div className="font-semibold text-amber-950">
                AI Analyst Session Required (Judge &amp; Demo Access)
              </div>
              <p className="text-[11px] text-amber-800 mt-0.5 leading-relaxed">
                All analytics dashboards are open without login. To protect live LLM quota, enter your Judge Demo Access Code (or Analyst Access Code) to start a signed, rate-limited <code className="px-1 py-0.5 rounded bg-amber-100/80 font-mono text-[10px]">HttpOnly</code> session.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="password"
              value={accessCode}
              onChange={(e) => setAccessCode(e.target.value)}
              placeholder="Enter demo or access code"
              aria-label="Analyst access code"
              className="px-2.5 py-1.5 rounded-lg border border-amber-300 bg-white text-slate-800 text-xs focus:outline-none focus:border-brand-blue"
            />
            <button
              type="submit"
              disabled={authLoading || !accessCode.trim()}
              className="px-3 py-1.5 rounded-lg bg-amber-700 text-white font-semibold hover:bg-amber-800 transition disabled:opacity-50"
            >
              {authLoading ? "Unlocking..." : "Unlock"}
            </button>
          </div>
        </form>
      )}

      {!meta.llm_configured && (
        <div className="bg-blue-50 border border-blue-200 rounded-xl px-4 py-3 flex items-start gap-2.5 text-xs text-blue-900">
          <Info className="w-4 h-4 shrink-0 mt-0.5 text-blue-600" />
          <span>
            No external LLM API key is configured (
            <code className="px-1 py-0.5 rounded bg-blue-100/80 text-blue-950 font-mono text-[11px]">
              ADTRUTH_LLM_API_KEY
            </code>
            ). Queries run directly through the exact same 7 validated read-only analytics tools with zero fabricated numbers. Set{" "}
            <code className="px-1 py-0.5 rounded bg-blue-100/80 text-blue-950 font-mono text-[11px]">
              ADTRUTH_LLM_API_KEY
            </code>{" "}
            in{" "}
            <code className="px-1 py-0.5 rounded bg-blue-100/80 text-blue-950 font-mono text-[11px]">
              backend/.env
            </code>{" "}
            to enable open-ended LLM synthesis.
          </span>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {(meta.suggestions || []).map((s) => (
          <button
            key={s}
            onClick={() => sendQuestion(s)}
            disabled={loading}
            className="text-xs font-medium px-3 py-1.5 rounded-full bg-white border border-slate-200 text-slate-700 hover:border-brand-blue hover:text-brand-blue transition shadow-sm disabled:opacity-50"
          >
            <Sparkles className="w-3 h-3 inline mr-1.5 text-brand-teal" />
            {s}
          </button>
        ))}
      </div>

      <div className="card-surface flex-1 flex flex-col overflow-hidden min-h-[420px]">
        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {messages.length === 0 && (
            <div className="h-full flex flex-col items-center justify-center text-center py-12 text-slate-500">
              <div className="w-12 h-12 rounded-2xl bg-slate-100 flex items-center justify-center mb-3">
                <Bot className="w-6 h-6 text-brand-blue" />
              </div>
              <p className="text-sm font-semibold text-slate-800">
                Ask AdTruth AI about your restaurant ad incrementality
              </p>
              <p className="text-xs text-slate-500 max-w-md mt-1">
                Every response invokes live read-only tools ({(meta.tools || []).length} available) and cites exact confidence intervals, metric definitions, and limitations.
              </p>
            </div>
          )}

          {messages.map((m, idx) => {
            const msgMeta = m.meta && typeof m.meta === "object" ? m.meta : null;
            const modeBadge = formatModeBadge(msgMeta?.mode);
            const grounding = parseGroundingAudit(msgMeta?.grounding_audit);
            const llmNotice = sanitizeNotice(msgMeta?.llm_notice);
            const providerModel = formatProviderModel(msgMeta);
            const toolsUsed = Array.isArray(msgMeta?.tools_used) ? msgMeta.tools_used : [];
            const kpiCards = Array.isArray(msgMeta?.kpi_cards)
              ? msgMeta.kpi_cards.filter((k) => k && typeof k === "object")
              : [];
            const limitations = Array.isArray(msgMeta?.limitations)
              ? msgMeta.limitations.filter((l) => typeof l === "string" && l.trim())
              : [];
            const chartData =
              msgMeta?.chart &&
              typeof msgMeta.chart === "object" &&
              Array.isArray(msgMeta.chart.data) &&
              typeof msgMeta.chart.xKey === "string" &&
              typeof msgMeta.chart.yKey === "string"
                ? msgMeta.chart
                : null;

            return (
              <div
                key={idx}
                className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
              >
                {m.role === "user" ? (
                  <div className="bg-brand-blue text-white rounded-2xl rounded-tr-sm px-4 py-2.5 max-w-xl text-sm shadow-sm">
                    {m.content}
                  </div>
                ) : (
                  <div className="bg-slate-50 border border-slate-200 rounded-2xl rounded-tl-sm p-4 max-w-3xl w-full space-y-3">
                    <div className="flex items-start justify-between gap-2 flex-wrap">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-800 mr-1">
                          <Bot className="w-4 h-4 text-brand-teal" />
                          AdTruth AI
                        </span>

                        {modeBadge && (
                          <span
                            className={`inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-full border ${modeBadge.className}`}
                          >
                            {modeBadge.label}
                          </span>
                        )}

                        {grounding && (
                          <span
                            className={`inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-full border ${
                              grounding.isVerified
                                ? "bg-emerald-50 text-emerald-800 border-emerald-200"
                                : "bg-rose-50 text-rose-800 border-rose-200"
                            }`}
                            title={
                              grounding.isVerified
                                ? "Confidence intervals extracted from this response matched backend tool outputs."
                                : "One or more confidence interval claims could not be verified against backend tool outputs."
                            }
                          >
                            {grounding.isVerified ? (
                              <>
                                <ShieldCheck className="w-3 h-3" />
                                Grounding Verified
                                {grounding.verifiedCiCount !== null
                                  ? ` · ${grounding.verifiedCiCount} CI checked`
                                  : ""}
                              </>
                            ) : (
                              <>
                                <AlertTriangle className="w-3 h-3" />
                                Grounding Warning
                                {grounding.ungroundedCount > 0
                                  ? ` · ${grounding.ungroundedCount} unverified CI`
                                  : ""}
                                {grounding.verifiedCiCount !== null && grounding.verifiedCiCount > 0
                                  ? ` (${grounding.verifiedCiCount} verified)`
                                  : ""}
                              </>
                            )}
                          </span>
                        )}

                        {providerModel && (
                          <span className="inline-flex items-center gap-1 text-[10px] font-mono px-2 py-0.5 rounded-full bg-white border border-slate-200 text-slate-600">
                            <Cpu className="w-2.5 h-2.5 text-slate-400" />
                            {providerModel}
                          </span>
                        )}
                      </div>

                      {toolsUsed.length > 0 && (
                        <div className="flex items-center gap-1.5 flex-wrap">
                          {toolsUsed.map((t, ti) => (
                            <span
                              key={ti}
                              className="text-[10px] font-mono px-2 py-0.5 rounded bg-white border border-slate-200 text-slate-600"
                            >
                              {typeof t?.tool === "string" ? `${t.tool}()` : "tool()"}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    {llmNotice && (
                      <div className="bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 flex items-start gap-2 text-xs text-amber-900">
                        <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-600" />
                        <span>{llmNotice}</span>
                      </div>
                    )}

                    <SimpleMarkdown content={typeof m.content === "string" ? m.content : ""} compact />

                    {kpiCards.length > 0 && (
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
                        {kpiCards.map((k, ki) => (
                          <div key={ki} className="bg-white border border-slate-200 rounded-lg p-2.5">
                            <div className="text-[10px] uppercase font-semibold text-slate-500">{k.label}</div>
                            <div className="text-sm font-bold text-slate-900 mt-0.5">{k.value}</div>
                            <div className="text-[10px] text-slate-500">{k.sub}</div>
                          </div>
                        ))}
                      </div>
                    )}

                    {chartData && (
                      <div className="bg-white border border-slate-200 rounded-lg p-3">
                        <div className="text-xs font-semibold text-slate-700 mb-2">
                          {chartData.title}
                        </div>
                        <div className="h-44">
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={chartData.data} barSize={36}>
                              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                              <XAxis dataKey={chartData.xKey} tick={{ fontSize: 10 }} />
                              <YAxis tick={{ fontSize: 10 }} />
                              <Tooltip />
                              <Bar dataKey={chartData.yKey} fill="#0d9488" radius={[4, 4, 0, 0]} />
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    )}

                    {limitations.length > 0 && (
                      <div className="text-[11px] text-slate-600 bg-white border border-slate-200 rounded-lg px-3 py-2">
                        <span className="font-semibold text-slate-700">Limitations: </span>
                        {limitations.join(" · ")}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}

          {loading && (
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <Loader2 className="w-4 h-4 animate-spin text-brand-blue" />
              Calling verified backend analytics tools...
            </div>
          )}
          <div ref={endRef} />
        </div>

        {error && (
          <div className="mx-5 mb-2 text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
            {error}
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendQuestion();
          }}
          className="border-t border-slate-200 p-3 flex items-center gap-2 bg-white"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask e.g. 'Are Tomato Ads actually profitable?' or 'Why did Kolkata GMV decline?'"
            className="flex-1 text-sm px-3.5 py-2 rounded-lg border border-slate-200 focus:outline-none focus:border-brand-blue focus:ring-1 focus:ring-brand-blue"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-blue text-white text-sm font-semibold hover:bg-blue-700 transition disabled:opacity-50"
          >
            <Send className="w-4 h-4" />
            Ask
          </button>
        </form>
      </div>
    </div>
  );
}
