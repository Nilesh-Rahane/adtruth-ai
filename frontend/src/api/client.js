const BASE_URL = import.meta.env.VITE_API_BASE_URL || "";

async function request(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const usesSessionCookie =
    path.startsWith("/api/v1/analyst") || path.startsWith("/api/v1/restaurant");
  const hasBody = options.body !== undefined && options.body !== null;

  const headers = {
    ...(hasBody ? { "Content-Type": "application/json" } : {}),
    ...(options.headers || {}),
  };

  const fetchOptions = {
    ...options,
    method,
    credentials: usesSessionCookie ? "include" : "omit",
    headers,
  };

  let res;
  try {
    res = await fetch(`${BASE_URL}${path}`, fetchOptions);
  } catch (err) {
    if (method === "GET" && err instanceof TypeError) {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      res = await fetch(`${BASE_URL}${path}`, fetchOptions);
    } else {
      throw err;
    }
  }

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
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = res.status;
    throw err;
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
  budgetOptimizer: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") qs.set(k, v);
    });
    const q = qs.toString();
    return request(`/api/v1/analytics/budget-optimizer${q ? `?${q}` : ""}`);
  },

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

  createRestaurantSession: (restaurantId, accessCode = "") =>
    request("/api/v1/restaurant/session", {
      method: "POST",
      body: JSON.stringify({
        restaurant_id: restaurantId,
        access_code: accessCode,
      }),
    }),

  createRestaurantDemoSession: () =>
    request("/api/v1/restaurant/demo-session", {
      method: "POST",
    }),

  restaurantPortal: () => request("/api/v1/restaurant/portal"),

  logoutRestaurantSession: () =>
    request("/api/v1/restaurant/logout", {
      method: "POST",
    }),
};
