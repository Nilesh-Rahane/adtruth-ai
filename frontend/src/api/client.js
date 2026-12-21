const BASE_URL = import.meta.env.VITE_API_BASE_URL || "";

async function request(path, options = {}) {
  const res = await fetch(`${BASE_URL}${path}`, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });

  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    throw new Error(`Invalid JSON response from ${path}`);
  }

  if (!res.ok) {
    const msg =
      data?.error?.message ||
      data?.detail ||
      `Request failed (${res.status}) for ${path}`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const api = {
  health: () => request("/api/v1/health"),

  overview: (filters = {}) => {
    const params = new URLSearchParams();
    if (filters.city) params.set("city", filters.city);
    if (filters.objective) params.set("objective", filters.objective);
    if (filters.startWeek) params.set("start_week", String(filters.startWeek));
    if (filters.endWeek) params.set("end_week", String(filters.endWeek));
    const qs = params.toString();
    return request(`/api/v1/analytics/overview${qs ? `?${qs}` : ""}`);
  },

  cities: () => request("/api/v1/analytics/cities"),

  campaigns: (filters = {}) => {
    const params = new URLSearchParams();
    if (filters.city) params.set("city", filters.city);
    if (filters.objective) params.set("objective", filters.objective);
    params.set("limit", String(filters.limit || 100));
    return request(`/api/v1/analytics/campaigns?${params.toString()}`);
  },

  incrementality: () => request("/api/v1/analytics/incrementality"),

  anomalies: () => request("/api/v1/analytics/anomalies"),

  questions: (questionId) =>
    request(`/api/v1/analytics/questions${questionId ? `?question_id=${questionId}` : ""}`),

  reports: () => request("/api/v1/analytics/reports"),

  analystSuggestions: () => request("/api/v1/analyst/suggestions"),

  analystSession: () => request("/api/v1/analyst/session"),

  createAnalystSession: (accessCode) =>
    request("/api/v1/analyst/session", {
      method: "POST",
      body: JSON.stringify(accessCode ? { access_code: accessCode } : {}),
    }),

  clearAnalystSession: () =>
    request("/api/v1/analyst/session", {
      method: "DELETE",
    }),

  askAnalyst: (question, history = []) =>
    request("/api/v1/analyst/ask", {
      method: "POST",
      body: JSON.stringify({ question, history }),
    }),
};
