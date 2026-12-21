# AdTruth AI — Security Audit Report

**Audit Date:** 2026-12-21  
**Scope:** FastAPI backend (`backend/app/`), DuckDB lifecycle (`duckdb_manager.py`), AI Analyst (`ai_agent.py`, `ai_tools.py`, `analyst.py`), React/Vite frontend (`frontend/src/`), environment configuration (`backend/.env.example`, `.gitignore`), and deployment readiness.

---

## 1. Executive Summary

Prior to Phase 6 hardening, AdTruth AI had strong **AI tool-calling boundaries** (7 Pydantic-validated read-only tools, no arbitrary SQL tool, row-specific CI grounding audit, and sanitized HTTP error codes) and **read-only DuckDB analytics queries** (`read_only=True`). However, it lacked **authentication**, **rate limiting**, **strict CORS/security headers**, **request-size/history bounds**, and **production path redaction**, leaving the LLM-backed `/api/v1/analyst/ask` endpoint open to abuse if exposed publicly.

---

## 2. Findings Register

| ID | Severity | Component | Finding (Pre-Hardening) | Remediation |
|---|---|---|---|---|
| **SEC-01** | **CRITICAL** | `backend/app/api/analyst.py` | `POST /api/v1/analyst/ask` had **no authentication**, allowing any unauthenticated caller to trigger multi-turn Groq LLM API calls and incur cost/quota exhaustion. | Added server-managed HMAC-signed `HttpOnly` session cookies (`POST/GET/DELETE /api/v1/analyst/session`) with optional `ADTRUTH_ANALYST_ACCESS_CODE` and `ADTRUTH_ANALYST_AUTH_REQUIRED=true` by default. |
| **SEC-02** | **HIGH** | `backend/app/api/analyst.py` | **No rate limiting** on `/api/v1/analyst/ask` or `/session`, enabling automated flooding and LLM quota DoS. | Added process-local sliding-window rate limiter (`HTTP 429` + `Retry-After`) keyed by verified client IP; forwarded headers trusted only from `ADTRUTH_TRUSTED_PROXY_IPS`. |
| **SEC-03** | **HIGH** | `backend/app/main.py` | CORS used `allow_credentials=True` alongside `allow_methods=["*"]` and `allow_headers=["*"]`, and had no wildcard-with-credentials guard. | Restricted `allow_methods` and `allow_headers` to explicit allowlists and added a `Settings` validator rejecting `"*"` origins when credentials are enabled. |
| **SEC-04** | **MEDIUM** | `backend/app/main.py` | **Missing HTTP security headers** (`X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, `Content-Security-Policy`, conditional `HSTS`). | Added `SecurityHeadersMiddleware` setting all defensive headers, with CSP compatible with Swagger `/docs` and HSTS enabled only when `ADTRUTH_ENABLE_HSTS=true` over HTTPS. |
| **SEC-05** | **MEDIUM** | `backend/app/api/analyst.py` | `AskRequest.history` had **no `max_length`**, `AskRequest`/`ChatTurn` did not forbid extra fields (`tool_calls`), and there was no request body size cap. | Enforced `ConfigDict(extra="forbid")`, `question` max `1000` chars, `history` max `12` turns (`4000` chars/turn), and a `64 KB` body size limit (`HTTP 413`) on `/api/v1/analyst/*`. |
| **SEC-06** | **MEDIUM** | `backend/app/api/analytics.py`, `analyst.py`, `health.py` | `FileNotFoundError` and `/api/v1/health` returned raw filesystem paths (`str(exc)`, `db_path`, `raw_data_dir`) to clients. | Replaced raw exception strings in HTTP 404/503 responses with generic messages and redacted filesystem paths in `/api/v1/health` when `ADTRUTH_ENVIRONMENT=production`. |
| **SEC-07** | **MEDIUM** | `backend/app/db/duckdb_manager.py` | DuckDB does not support concurrent multi-worker access when any process opens the file writable; `auto_init_db` opens writable if enabled. | Documented mandatory **single-worker (`--workers 1`)** deployment with `ADTRUTH_AUTO_INIT_DB=false` and `read_only=True` for all runtime analytics queries. |
| **SEC-08** | **LOW** | `backend/.env`, `frontend/src/` | Verified `.gitignore` ignores `.env` and `frontend/src/` contains zero `VITE_*` secrets or API keys; `.env.example` contains placeholders only. | Added automated secret-hygiene tests and documented pre-deploy secret scan checks. |

---

## 3. Verified Existing Controls (Preserved)

- **No arbitrary SQL tool:** `AnalystToolkit` exposes only 7 fixed, Pydantic-validated read-only tools (`get_overview`, `get_business_questions`, `get_city_metrics`, `get_campaign_metrics`, `get_incrementality`, `get_anomalies`, `get_metric_definition`).
- **Parameterized / static SQL:** `analytics_service.py` uses parameterized DuckDB queries (`?` placeholders) for user filters (`city`, `objective`, `start_week`, `end_week`).
- **Provider error sanitization:** `ai_agent.py` extracts only alphanumeric `error.code`/`error.type` and never echoes provider response bodies or `Authorization` headers.
- **Row-specific statistical grounding:** `audit_statistical_grounding` prevents cross-row CI borrowing and flags unverified intervals.
