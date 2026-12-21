# AdTruth AI — Deployment Readiness Guide

> **Deployment Status:** AdTruth AI is hardened and validated for local execution and future single-worker deployment. **No public deployment has been performed** and no public domain is claimed.

---

## 1. Architecture & DuckDB Concurrency Strategy

- **Single-Worker Backend (`--workers 1`):** DuckDB (`backend/data/processed/adtruth.duckdb`) does not allow multiple OS processes to share a writable database file safely and can hit cross-process file-locking contention.
  - **Initial deployment MUST run with `--workers 1`** and `ADTRUTH_AUTO_INIT_DB=false`.
  - All runtime analytics queries (`AnalyticsService`) open DuckDB with `read_only=True`.
- **In-Memory Rate Limiter:** `InMemoryRateLimiter` ([security.py](file:///d:/AI_Open/backend/app/core/security.py)) is process-local, matching the single-worker deployment model.
- **Future Multi-Instance Scaling:** To scale beyond 1 backend worker/replica, move DuckDB to a read-only baked image/snapshot (or migrate to MotherDuck / PostgreSQL) and back the rate limiter with a shared store (Redis) or edge/API-gateway rate limiting.

---

## 2. Backend Hosting Environment Variables

Configure these variables on the backend host (never in frontend `VITE_*` variables):

| Variable | Production Value / Example | Notes |
|---|---|---|
| `ADTRUTH_ENVIRONMENT` | `production` | Enables path redaction in `/health` & strict production checks |
| `ADTRUTH_AUTO_INIT_DB` | `false` | Prevents runtime writable DuckDB initialization |
| `ADTRUTH_CORS_ORIGINS` | `["https://your-frontend.example.com"]` | Explicit frontend origin(s); wildcard `"*"` is rejected |
| `ADTRUTH_LLM_PROVIDER` | `openai_compatible` | OpenAI-compatible protocol |
| `ADTRUTH_LLM_BASE_URL` | `https://api.groq.com/openai/v1` | Groq endpoint |
| `ADTRUTH_LLM_MODEL` | `openai/gpt-oss-120b` | Configured model |
| `ADTRUTH_LLM_API_KEY` | `<your-groq-api-key>` | Stored **only** on backend; leave blank for deterministic mode |
| `ADTRUTH_ANALYST_AUTH_REQUIRED` | `true` | Enforces `HttpOnly` session cookie on `POST /api/v1/analyst/ask` |
| `ADTRUTH_PUBLIC_DEMO_MODE` | `true` | Enables immediate judge access via auto-issued signed `HttpOnly` demo sessions without an access code |
| `ADTRUTH_ANALYST_ACCESS_CODE` | *(optional)* | Operator passcode used only when `ADTRUTH_PUBLIC_DEMO_MODE=false` |
| `ADTRUTH_JUDGE_DEMO_ACCESS_CODE` | *(optional)* | Dedicated judge passcode used only when `ADTRUTH_PUBLIC_DEMO_MODE=false` |
| `ADTRUTH_SESSION_SECRET` | `<32+-byte-random-secret>` | HMAC-SHA256 signing key for session cookies |
| `ADTRUTH_SESSION_TTL_SECONDS` | `3600` | Session lifetime (seconds) |
| `ADTRUTH_SESSION_COOKIE_SAMESITE` | `none` (if cross-origin) or `lax` (same-site) | Use `none` + `Secure` when Vercel frontend calls a separate backend origin |
| `ADTRUTH_SESSION_COOKIE_SECURE` | `true` | Requires HTTPS |
| `ADTRUTH_RATE_LIMIT_ENABLED` | `true` | Enables sliding-window rate limiting |
| `ADTRUTH_ANALYST_RATE_LIMIT_REQUESTS` | `12` | Max requests per window per client IP |
| `ADTRUTH_ANALYST_RATE_LIMIT_WINDOW_SECONDS` | `60` | Window size (seconds) |
| `ADTRUTH_TRUSTED_PROXY_IPS` | `["127.0.0.1"]` (or reverse proxy IP) | Only trust `X-Forwarded-For` / `X-Forwarded-Proto` from these peers |
| `ADTRUTH_ENABLE_HSTS` | `true` (only when HTTPS is guaranteed) | Emits `Strict-Transport-Security` over verified HTTPS |

### Single-Worker Backend Startup Command

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

- **Health Check Endpoint:** `GET /api/v1/health` (returns HTTP `200` with `"status": "ok"` and redacted filesystem paths in production).

---

## 3. Frontend Hosting (Vercel) Environment Variables

| Variable | Value | Notes |
|---|---|---|
| `VITE_API_BASE_URL` | `https://your-backend.example.com` | Public backend HTTPS origin; **never** put API keys or secrets in `VITE_*` |

Build command: `npm run build` | Output directory: `dist`

---

## 4. HTTPS & Cookie Requirements

- In cross-origin deployments (e.g., Vercel frontend → separate backend host), **both** origins must be served over **HTTPS**, `ADTRUTH_SESSION_COOKIE_SECURE=true`, `ADTRUTH_SESSION_COOKIE_SAMESITE=none`, and `ADTRUTH_CORS_ORIGINS` must list the exact `https://` frontend origin.
- Enable `ADTRUTH_ENABLE_HSTS=true` only after confirming TLS termination is active in front of the backend.

---

## 5. Pre-Deployment Secrets Checklist

- [ ] `backend/.env` is not committed (`.gitignore` excludes `.env`).
- [ ] `backend/.env.example` contains placeholders only.
- [ ] `ADTRUTH_SESSION_SECRET` is a unique random value generated for production (and if `ADTRUTH_PUBLIC_DEMO_MODE=false`, `ADTRUTH_ANALYST_ACCESS_CODE` / `ADTRUTH_JUDGE_DEMO_ACCESS_CODE` are also unique random secrets, never committed or placed in `VITE_*`).
- [ ] `ADTRUTH_LLM_API_KEY` is set only in backend host secrets (never in `frontend/` or `VITE_*`).
- [ ] `npm run build` + secret scan confirm zero API keys or `ADTRUTH_*` secrets in `frontend/dist/assets/*.js`.
- [ ] Backend runs with `--workers 1` and `ADTRUTH_AUTO_INIT_DB=false`.

---

## 6. Judge Demo Instructions (Production — Public Demo Mode)

1. Open the Vercel dashboard URL — all analytics pages load immediately without login.
2. Navigate to **AI Analyst** in the sidebar and ask questions immediately (no access code or login is required when `ADTRUTH_PUBLIC_DEMO_MODE=true`).
3. On load, the frontend automatically requests `POST /api/v1/analyst/session`, which issues a restricted, signed `HttpOnly` session cookie (`adtruth_analyst_session`) subject to CSRF origin validation, `12 req/60s` per-client rate limiting, `64 KB` body size limits, `1000`-char question / `12`-turn history bounds, and the 7-tool read-only allowlist.
4. To restrict access behind an access code instead of Public Demo Mode, set `ADTRUTH_PUBLIC_DEMO_MODE=false` along with `ADTRUTH_ANALYST_ACCESS_CODE` or `ADTRUTH_JUDGE_DEMO_ACCESS_CODE` on the backend host.
