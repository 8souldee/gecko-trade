"""
Gecko Trade — Layered Security Module (Defense in Depth).
Provides:
  1. Constant-time API key authentication on ALL /api/* routes (except /api/health)
     and /ws/live WebSocket connections when GECKO_API_KEY is set or GECKO_ENV=production.
  2. Sliding-window per-IP rate limiting (read / proxy / strict buckets).
  3. Hardened HTTP security headers middleware + redacted request logging.
  4. Strict input validation helpers (symbol, interval, range, RSS feed allowlist).
"""
from __future__ import annotations

import hmac
import re
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from core.config import get_settings
from core.logging_setup import redact_secrets, setup_logging

logger = setup_logging()

SYMBOL_RE = re.compile(r"^[A-Z0-9^._&=-]{1,20}$")
ALLOWED_INTERVALS = frozenset({"1m", "2m", "5m", "15m", "30m", "60m", "1h", "2h", "4h", "1d", "1wk", "1mo"})
ALLOWED_BINANCE_INTERVALS = frozenset({"1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "1d", "1w", "1M"})
ALLOWED_RANGES = frozenset({"1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "max"})

ALLOWED_RSS_FEEDS: Dict[str, str] = {
    "india": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "crypto": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=BTC-USD,ETH-USD&region=US&lang=en-US",
    "us": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=^GSPC&region=US&lang=en-US",
    "global": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=GC=F&region=US&lang=en-US",
    "ipo": "https://news.google.com/rss/search?q=India+Mainboard+IPO&hl=en-IN&gl=IN&ceid=IN:en",
}

PUBLIC_API_PATHS = frozenset({"/api/health"})


def get_api_key() -> str:
    return get_settings().api_key


def is_production() -> bool:
    return get_settings().is_production


def get_allowed_origins() -> list[str]:
    return get_settings().allowed_origins


def validate_symbol(sym: str) -> str:
    cleaned = (sym or "").strip().upper()
    if not SYMBOL_RE.match(cleaned):
        raise HTTPException(status_code=400, detail="Invalid symbol format")
    return cleaned


def validate_interval(interval: str, *, binance: bool = False) -> str:
    raw = (interval or "").strip()
    if binance:
        if raw not in ALLOWED_BINANCE_INTERVALS:
            raise HTTPException(status_code=400, detail=f"Invalid Binance interval: {raw}")
        return raw
    low = raw.lower()
    if low not in ALLOWED_INTERVALS:
        raise HTTPException(status_code=400, detail=f"Invalid interval: {raw}")
    return low


def validate_range(rng: str) -> str:
    low = (rng or "").strip().lower()
    if low not in ALLOWED_RANGES:
        raise HTTPException(status_code=400, detail=f"Invalid range: {rng}")
    return low


def _extract_token(headers: Dict[str, str], query_token: str = "") -> str:
    provided = (headers.get("x-api-key") or "").strip()
    if not provided:
        auth = (headers.get("authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            provided = auth[7:].strip()
    if not provided and query_token:
        provided = query_token.strip()
    return provided


def require_api_key(request: Request) -> None:
    """
    When GECKO_API_KEY is set (or GECKO_ENV=production), require a matching
    X-API-Key header or Authorization: Bearer <token> using constant-time comparison.
    """
    settings = get_settings()
    expected = settings.api_key
    if not expected:
        if settings.is_production:
            raise HTTPException(status_code=503, detail="Server missing GECKO_API_KEY in production")
        return

    low_headers = {k.lower(): v for k, v in request.headers.items()}
    provided = _extract_token(low_headers)
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Unauthorized: invalid or missing API key")


def verify_ws_auth(websocket: WebSocket) -> bool:
    """Constant-time auth check for WebSocket upgrades (/ws/live)."""
    settings = get_settings()
    expected = settings.api_key
    if not expected:
        return not settings.is_production
    low_headers = {k.lower(): v for k, v in websocket.headers.items()}
    query_token = websocket.query_params.get("token", "")
    provided = _extract_token(low_headers, query_token=query_token)
    return bool(provided and hmac.compare_digest(provided, expected))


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
        if len(self._hits) > 5000:
            stale = [k for k, v in self._hits.items() if not v or v[-1] < cutoff]
            for k in stale:
                self._hits.pop(k, None)
        return None

    def reset(self) -> None:
        self._hits.clear()


rate_limiter = SlidingRateLimiter()


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        t0 = time.monotonic()
        path = request.url.path
        settings = get_settings()
        client_ip = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )

        response = None

        # Skip auth/rate-limiting on CORS preflight requests
        if request.method != "OPTIONS" and path.startswith("/api/"):
            # Layer 1: Rate limiting (strict / proxy / read buckets)
            is_sensitive = (
                request.method in ("POST", "PUT", "DELETE")
                or path.startswith("/api/ai")
                or path.startswith("/api/ipo/analyze")
                or path.startswith("/api/proxy/gemini")
            )
            if is_sensitive:
                bucket_name, limit = "strict", settings.rate_limit_strict
            elif path.startswith("/api/proxy/"):
                bucket_name, limit = "proxy", settings.rate_limit_proxy
            else:
                bucket_name, limit = "read", settings.rate_limit_read

            retry = rate_limiter.check(f"{client_ip}:{bucket_name}", max_requests=limit, window_sec=60.0)
            if retry is not None:
                response = JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests — slow down."},
                    headers={"Retry-After": str(retry)},
                )
            # Layer 2: API key auth on ALL /api/* routes except public health
            elif path not in PUBLIC_API_PATHS:
                try:
                    require_api_key(request)
                except HTTPException as exc:
                    response = JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

        # Layer 3: Reject oversized bodies (> 1 MB)
        if response is None:
            content_len = request.headers.get("content-length")
            if content_len and content_len.isdigit() and int(content_len) > 1_048_576:
                response = JSONResponse(status_code=413, content={"detail": "Payload too large"})

        if response is None:
            response = await call_next(request)

        # Layer 4: Hardened Security Headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=(), payment=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, max-age=0"
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"

        ms = int((time.monotonic() - t0) * 1000)
        if path.startswith("/api/") or path == "/health":
            logger.info("%s %s -> %d (%dms)", request.method, redact_secrets(path), response.status_code, ms)

        return response
