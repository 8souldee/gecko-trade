"""
Gecko Trade — Resilient Outbound HTTP Client with Retries, Backoff & Host Allowlist.
Prevents SSRF, respects Retry-After on HTTP 429, retries transient 5xx/timeouts,
and records per-host latency/error counters for /health.
"""
from __future__ import annotations

import asyncio
import random
import time
from collections import defaultdict
from typing import Any, Dict, FrozenSet, Optional
from urllib.parse import urlparse

import httpx

from core.config import DEFAULT_PROXY_HOSTS
from core.logging_setup import redact_secrets, setup_logging

logger = setup_logging()
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class HostBlockedError(ValueError):
    """Raised when an outbound request targets a non-HTTPS or non-allowlisted host."""


class HttpMetrics:
    def __init__(self) -> None:
        self.per_host: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {"ok": 0, "errors": 0, "retries": 0, "last_status": None, "last_ms": 0, "last_error": None}
        )

    def record(self, host: str, ok: bool, status: Optional[int], ms: int, retries: int, err: Optional[str] = None) -> None:
        h = self.per_host[host]
        if ok:
            h["ok"] += 1
            h["last_error"] = None
        else:
            h["errors"] += 1
            h["last_error"] = redact_secrets(err or "")[:180]
        h["retries"] += retries
        h["last_status"] = status
        h["last_ms"] = ms

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        return dict(self.per_host)


metrics = HttpMetrics()


def assert_allowed_url(url: str, allowed_hosts: FrozenSet[str] = DEFAULT_PROXY_HOSTS) -> str:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise HostBlockedError("Only HTTPS URLs are allowed")
    host = parsed.hostname.lower()
    if host not in allowed_hosts:
        raise HostBlockedError(f"Host not allowlisted: {host}")
    return host


async def fetch_with_retry(
    method: str,
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    json_body: Any = None,
    timeout_sec: float = 8.0,
    max_retries: int = 2,
    allowed_hosts: FrozenSet[str] = DEFAULT_PROXY_HOSTS,
    client: Optional[httpx.AsyncClient] = None,
) -> httpx.Response:
    host = assert_allowed_url(url, allowed_hosts)
    req_headers = {"User-Agent": "Mozilla/5.0 GeckoTrade/9.4", **(headers or {})}
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=timeout_sec, follow_redirects=True)
    t0 = time.monotonic()
    last_exc: Optional[Exception] = None
    retries_used = 0

    try:
        for attempt in range(max_retries + 1):
            try:
                resp = await http.request(method, url, params=params, headers=req_headers, json=json_body)
                if resp.status_code in RETRY_STATUSES and attempt < max_retries:
                    retries_used += 1
                    ra = resp.headers.get("retry-after")
                    wait = min(3.0, float(ra)) if (ra and ra.isdigit()) else (0.35 * (2 ** attempt) + random.uniform(0, 0.2))
                    logger.warning("Retry %d/%d %s HTTP %s (wait %.2fs)", attempt + 1, max_retries, host, resp.status_code, wait)
                    await asyncio.sleep(wait)
                    continue
                ms = int((time.monotonic() - t0) * 1000)
                ok = 200 <= resp.status_code < 400
                metrics.record(host, ok, resp.status_code, ms, retries_used, None if ok else f"HTTP {resp.status_code}")
                return resp
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                if attempt < max_retries:
                    retries_used += 1
                    wait = 0.35 * (2 ** attempt) + random.uniform(0, 0.2)
                    logger.warning("Retry %d/%d %s %s (wait %.2fs)", attempt + 1, max_retries, host, type(exc).__name__, wait)
                    await asyncio.sleep(wait)
                    continue
                break
        ms = int((time.monotonic() - t0) * 1000)
        msg = f"{type(last_exc).__name__}: {last_exc}" if last_exc else "Unknown HTTP error"
        metrics.record(host, False, None, ms, retries_used, msg)
        raise last_exc or RuntimeError(msg)
    finally:
        if owns_client:
            await http.aclose()
