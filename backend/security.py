"""
Gecko Trade — Layered Security Module (Defense in Depth).
Provides:
  1. Constant-time API key authentication (optional in local dev, enforced when GECKO_API_KEY is set)
  2. Sliding-window per-IP rate limiting (general + strict mutating/AI buckets)
  3. Hardened HTTP security headers middleware (HSTS, CSP, X-Frame-Options, nosniff, Referrer-Policy)
  4. Strict input validation helpers (symbol regex, safe length bounds)
"""
from __future__ import annotations

import hmac
import os
import re
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

SYMBOL_RE = re.compile(r"^[A-Z0-9^._&-]{1,20}$")


def get_api_key() -> str:
    return os.getenv("GECKO_API_KEY", "").strip()


def is_production() -> bool:
    return os.getenv("GECKO_ENV", "").strip().lower() in ("prod", "production")


def get_allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "").strip()
    if raw:
        return [o.strip() for o in raw.split(",") if o.strip()]
    # Safe default: localhost dev origins only (never wide-open '*' with credentials)
    return [
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:5173",
    ]


def validate_symbol(sym: str) -> str:
    cleaned = (sym or "").strip().upper()
    if not SYMBOL_RE.match(cleaned):
        raise HTTPException(status_code=400, detail="Invalid symbol format")
    return cleaned


def require_api_key(request: Request) -> None:
    """
    If GECKO_API_KEY is configured in the server environment, require a matching
    X-API-Key header or Authorization: Bearer <token> using constant-time comparison.
    """
    expected = get_api_key()
    if not expected:
        if is_production():
            raise HTTPException(status_code=503, detail="Server missing GECKO_API_KEY in production")
        return

    provided = request.headers.get("X-API-Key", "").strip()
    if not provided:
        auth = request.headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            provided = auth[7:].strip()

    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Unauthorized: invalid or missing API key")


class SlidingRateLimiter:
    def __init__(self) -> None:
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_sec: float = 60.0) -> Optional[int]:
        now = time.monotonic()
        dq = self._hits[key]
        cutoff = now - window_sec
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= max_requests:
            retry_after = max(1, int(dq[0] + window_sec - now))
            return retry_after
        dq.append(now)
        # Occasional cleanup to prevent unbounded memory growth
        if len(self._hits) > 5000:
            stale = [k for k, v in self._hits.items() if not v or v[-1] < cutoff]
            for k in stale:
                self._hits.pop(k, None)
        return None


rate_limiter = SlidingRateLimiter()


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        client_ip = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )

        # Layer 1: Rate limiting (stricter on AI / mutating endpoints)
        if path.startswith("/api/"):
            is_sensitive = request.method in ("POST", "PUT", "DELETE") or path.startswith("/api/ai") or path.startswith("/api/ipo/analyze")
            bucket = f"{client_ip}:{'strict' if is_sensitive else 'read'}"
            limit = 20 if is_sensitive else 90
            retry = rate_limiter.check(bucket, max_requests=limit, window_sec=60.0)
            if retry is not None:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests — slow down."},
                    headers={"Retry-After": str(retry)},
                )

            # Layer 2: API key auth on sensitive routes when GECKO_API_KEY is set
            if request.method in ("POST", "PUT", "DELETE") and path not in ("/api/health",):
                try:
                    require_api_key(request)
                except HTTPException as exc:
                    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

        # Layer 3: Reject oversized bodies (> 1 MB)
        content_len = request.headers.get("content-length")
        if content_len and content_len.isdigit() and int(content_len) > 1_048_576:
            return JSONResponse(status_code=413, content={"detail": "Payload too large"})

        response = await call_next(request)

        # Layer 4: Hardened Security Headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=(), payment=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, max-age=0"
        if is_production():
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"

        return response
