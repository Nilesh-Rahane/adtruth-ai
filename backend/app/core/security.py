"""Security utilities for AdTruth AI: signed HttpOnly sessions, CSRF checks, and rate limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional, Sequence, Tuple

from fastapi import HTTPException, Request

from app.core.config import Settings

SESSION_COOKIE_NAME = "adtruth_analyst_session"
RESTAURANT_SESSION_COOKIE_NAME = "adtruth_restaurant_session"


@dataclass(frozen=True)
class SessionPayload:
    """Verified server-issued analyst session claims."""

    sid: str
    exp: int


@dataclass(frozen=True)
class RestaurantSessionPayload:
    """Verified server-issued restaurant portal session claims."""

    sid: str
    restaurant_id: str
    exp: int


class AnalystSessionManager:
    """Stateless HMAC-SHA256 signed session cookie manager.

    Uses `settings.session_secret` when configured, or generates an ephemeral
    CSPRNG key per process so no signing secret is ever hardcoded.
    """

    def __init__(self, secret: str = "", ttl_seconds: int = 3600) -> None:
        cleaned = (secret or "").strip()
        self._key = (cleaned if cleaned else secrets.token_urlsafe(32)).encode("utf-8")
        self.ttl_seconds = max(60, int(ttl_seconds))

    def _sign(self, payload_b64: str) -> str:
        digest = hmac.new(self._key, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    def create_token(self, now: Optional[int] = None) -> Tuple[str, SessionPayload]:
        ts = int(now if now is not None else time.time())
        payload = SessionPayload(sid=secrets.token_urlsafe(16), exp=ts + self.ttl_seconds)
        raw = json.dumps({"sid": payload.sid, "exp": payload.exp}, separators=(",", ":")).encode("utf-8")
        payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        sig = self._sign(payload_b64)
        return f"{payload_b64}.{sig}", payload

    def verify_token(self, token: Optional[str], now: Optional[int] = None) -> Optional[SessionPayload]:
        if not token or not isinstance(token, str) or "." not in token:
            return None
        parts = token.split(".", 1)
        if len(parts) != 2:
            return None
        payload_b64, sig = parts
        expected_sig = self._sign(payload_b64)
        if not hmac.compare_digest(sig, expected_sig):
            return None
        try:
            padded = payload_b64 + "=" * (-len(payload_b64) % 4)
            data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            sid = data.get("sid")
            exp = int(data.get("exp"))
        except Exception:
            return None
        if not isinstance(sid, str) or not sid:
            return None
        ts = int(now if now is not None else time.time())
        if ts >= exp:
            return None
        return SessionPayload(sid=sid, exp=exp)


class RestaurantSessionManager:
    """Stateless HMAC-SHA256 signed session cookie manager scoped to a single restaurant_id."""

    def __init__(self, secret: str = "", ttl_seconds: int = 3600) -> None:
        cleaned = (secret or "").strip()
        self._key = (cleaned if cleaned else secrets.token_urlsafe(32)).encode("utf-8")
        self.ttl_seconds = max(60, int(ttl_seconds))

    def _sign(self, payload_b64: str) -> str:
        digest = hmac.new(self._key, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    def create_token(
        self, restaurant_id: str, now: Optional[int] = None
    ) -> Tuple[str, RestaurantSessionPayload]:
        ts = int(now if now is not None else time.time())
        payload = RestaurantSessionPayload(
            sid=secrets.token_urlsafe(16),
            restaurant_id=restaurant_id.strip(),
            exp=ts + self.ttl_seconds,
        )
        raw = json.dumps(
            {
                "sid": payload.sid,
                "restaurant_id": payload.restaurant_id,
                "exp": payload.exp,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        sig = self._sign(payload_b64)
        return f"{payload_b64}.{sig}", payload

    def verify_token(
        self, token: Optional[str], now: Optional[int] = None
    ) -> Optional[RestaurantSessionPayload]:
        if not token or not isinstance(token, str) or "." not in token:
            return None
        parts = token.split(".", 1)
        if len(parts) != 2:
            return None
        payload_b64, sig = parts
        expected_sig = self._sign(payload_b64)
        if not hmac.compare_digest(sig, expected_sig):
            return None
        try:
            padded = payload_b64 + "=" * (-len(payload_b64) % 4)
            data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            sid = data.get("sid")
            restaurant_id = data.get("restaurant_id")
            exp = int(data.get("exp"))
        except Exception:
            return None
        if not isinstance(sid, str) or not sid:
            return None
        if not isinstance(restaurant_id, str) or not restaurant_id.strip():
            return None
        ts = int(now if now is not None else time.time())
        if ts >= exp:
            return None
        return RestaurantSessionPayload(sid=sid, restaurant_id=restaurant_id.strip(), exp=exp)


class InMemoryRateLimiter:
    """Thread-safe, process-local sliding-window rate limiter.

    NOTE: This rate limiter is process-local. Initial deployment must run a
    single backend worker (`--workers 1`). Multi-instance deployments require
    a shared store (e.g., Redis) or edge/gateway rate limiting.
    """

    def __init__(self, max_requests: int = 10, window_seconds: int = 60) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self._buckets: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, now: Optional[float] = None) -> Tuple[bool, int, int]:
        """Return (allowed, remaining, retry_after_seconds)."""
        ts = float(now if now is not None else time.monotonic())
        cutoff = ts - self.window_seconds
        with self._lock:
            q = self._buckets.setdefault(key, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (ts - q[0])) + 1)
                return False, 0, retry_after
            q.append(ts)
            remaining = max(0, self.max_requests - len(q))
            return True, remaining, 0


def get_client_ip(request: Request, settings: Settings) -> str:
    """Resolve client IP safely, trusting forwarded headers only from configured proxies."""
    peer_ip = request.client.host if request.client and request.client.host else "unknown"
    trusted = {ip.strip() for ip in settings.trusted_proxy_ips if ip.strip()}
    if peer_ip in trusted:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            first = xff.split(",")[0].strip()
            if first:
                return first
        xri = request.headers.get("x-real-ip", "").strip()
        if xri:
            return xri
    return peer_ip


def verify_csrf_origin(request: Request, settings: Settings) -> None:
    """Validate Origin/Referer on cookie-authenticated mutating requests."""
    origin = request.headers.get("origin")
    if origin:
        if origin not in settings.cors_origins:
            raise HTTPException(status_code=403, detail="Origin not allowed.")
        return

    referer = request.headers.get("referer")
    if referer:
        if not any(referer.startswith(allowed.rstrip("/") + "/") or referer == allowed for allowed in settings.cors_origins):
            raise HTTPException(status_code=403, detail="Referer origin not allowed.")
        return

    if settings.is_production and (
        SESSION_COOKIE_NAME in request.cookies or RESTAURANT_SESSION_COOKIE_NAME in request.cookies
    ):
        raise HTTPException(status_code=403, detail="Missing Origin header for session request.")


def verify_access_code(provided: Optional[str], expected: str) -> bool:
    """Constant-time comparison for optional analyst access code."""
    if not expected:
        return True
    if not provided or not isinstance(provided, str):
        return False
    return hmac.compare_digest(provided.strip().encode("utf-8"), expected.strip().encode("utf-8"))


def verify_any_access_code(provided: Optional[str], expected_codes: Sequence[str]) -> bool:
    """Constant-time comparison against one or more configured analyst/judge access codes."""
    candidates = [code.strip() for code in expected_codes if code and code.strip()]
    if not candidates:
        return True
    if not provided or not isinstance(provided, str):
        return False
    provided_bytes = provided.strip().encode("utf-8")
    matched = False
    for candidate in candidates:
        if hmac.compare_digest(provided_bytes, candidate.encode("utf-8")):
            matched = True
    return matched
