"""Centralized FastAPI client for the AdTruth AI Streamlit submission dashboard.

Handles timeouts, safe error messages (no secret/traceback leakage), and
HttpOnly session cookies for the AI Analyst endpoints.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

import httpx

DEFAULT_BACKEND_URL = "http://127.0.0.1:8000"


class ApiClientError(Exception):
    """Raised when the FastAPI backend returns an error or is unreachable."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def sanitize_error_text(text: str) -> str:
    """Strip any accidental bearer tokens, API keys, or stack traces from error text."""
    cleaned = (text or "").strip()
    cleaned = re.sub(r"Bearer\s+[A-Za-z0-9._\-]+", "Bearer [redacted]", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:gsk|sk)_[A-Za-z0-9_\-]{8,}\b", "[redacted_key]", cleaned)
    first_line = cleaned.splitlines()[0] if cleaned else "Request failed."
    if first_line.lower().startswith("traceback"):
        return "Backend returned an internal error."
    return first_line[:240]


def resolve_backend_url() -> str:
    """Read backend URL from environment or Streamlit secrets, defaulting to local FastAPI."""
    env_url = os.getenv("ADTRUTH_BACKEND_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    try:
        import streamlit as st

        secret_url = str(st.secrets.get("ADTRUTH_BACKEND_URL", "")).strip()
        if secret_url:
            return secret_url.rstrip("/")
    except Exception:
        pass
    return DEFAULT_BACKEND_URL


def resolve_app_origin() -> Optional[str]:
    """Optional Origin header for cross-origin CSRF validation when configured."""
    env_origin = os.getenv("ADTRUTH_APP_ORIGIN", "").strip()
    if env_origin:
        return env_origin.rstrip("/")
    try:
        import streamlit as st

        secret_origin = str(st.secrets.get("ADTRUTH_APP_ORIGIN", "")).strip()
        if secret_origin:
            return secret_origin.rstrip("/")
    except Exception:
        pass
    return None


class AdTruthApiClient:
    """HTTP client wrapping all existing AdTruth AI FastAPI endpoints."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout_seconds: float = 35.0,
        origin: Optional[str] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.base_url = (base_url or resolve_backend_url()).rstrip("/")
        raw_origin = origin if origin is not None else resolve_app_origin()
        self.origin = raw_origin.strip().rstrip("/") if isinstance(raw_origin, str) and raw_origin.strip() else None
        kwargs: Dict[str, Any] = {
            "base_url": self.base_url,
            "timeout": timeout_seconds,
            "follow_redirects": True,
        }
        if transport is not None:
            kwargs["transport"] = transport
        self._client = httpx.Client(**kwargs)

    def close(self) -> None:
        self._client.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        mutating: bool = False,
    ) -> Dict[str, Any]:
        headers: Dict[str, str] = {"Accept": "application/json"}
        if mutating and self.origin:
            headers["Origin"] = self.origin
        try:
            resp = self._client.request(
                method,
                path,
                params=params,
                json=json_body,
                headers=headers,
            )
        except httpx.TimeoutException as exc:
            raise ApiClientError("Backend request timed out. Please retry shortly.") from exc
        except httpx.ConnectError as exc:
            raise ApiClientError(
                f"Cannot reach AdTruth API at {self.base_url}. Ensure the FastAPI server is running."
            ) from exc
        except httpx.HTTPError as exc:
            raise ApiClientError(f"Network error contacting backend: {type(exc).__name__}") from exc

        try:
            payload = resp.json() if resp.content else {}
        except ValueError:
            payload = {}

        if resp.status_code >= 400:
            detail = ""
            if isinstance(payload, dict):
                err_obj = payload.get("error")
                if isinstance(err_obj, dict) and isinstance(err_obj.get("message"), str):
                    detail = err_obj["message"]
                elif isinstance(payload.get("detail"), str):
                    detail = payload["detail"]
            msg = sanitize_error_text(detail) if detail else f"Backend returned HTTP {resp.status_code}."
            raise ApiClientError(msg, status_code=resp.status_code)

        if not isinstance(payload, dict):
            raise ApiClientError("Unexpected response format from backend.")
        return payload

    def health(self) -> Dict[str, Any]:
        return self._request("GET", "/api/v1/health")

    def overview(
        self,
        *,
        city: Optional[str] = None,
        start_week: int = 1,
        end_week: int = 26,
        objective: Optional[str] = None,
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {"start_week": start_week, "end_week": end_week}
        if city:
            params["city"] = city
        if objective:
            params["objective"] = objective
        return self._request("GET", "/api/v1/analytics/overview", params=params)

    def cities(self) -> Dict[str, Any]:
        return self._request("GET", "/api/v1/analytics/cities")

    def campaigns(
        self,
        *,
        limit: int = 100,
        city: Optional[str] = None,
        objective: Optional[str] = None,
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {"limit": limit}
        if city:
            params["city"] = city
        if objective:
            params["objective"] = objective
        return self._request("GET", "/api/v1/analytics/campaigns", params=params)

    def incrementality(self) -> Dict[str, Any]:
        return self._request("GET", "/api/v1/analytics/incrementality")

    def anomalies(self) -> Dict[str, Any]:
        return self._request("GET", "/api/v1/analytics/anomalies")

    def questions(self, question_id: Optional[int] = None) -> Dict[str, Any]:
        params = {"question_id": question_id} if question_id is not None else None
        return self._request("GET", "/api/v1/analytics/questions", params=params)

    def analyst_suggestions(self) -> Dict[str, Any]:
        return self._request("GET", "/api/v1/analyst/suggestions")

    def analyst_session(self) -> Dict[str, Any]:
        return self._request("GET", "/api/v1/analyst/session")

    def create_analyst_session(self, access_code: Optional[str] = None) -> Dict[str, Any]:
        body = {"access_code": access_code} if access_code else {}
        return self._request("POST", "/api/v1/analyst/session", json_body=body, mutating=True)

    def clear_analyst_session(self) -> Dict[str, Any]:
        return self._request("DELETE", "/api/v1/analyst/session", mutating=True)

    def ask_analyst(self, question: str, history: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/analyst/ask",
            json_body={"question": question, "history": history or []},
            mutating=True,
        )
