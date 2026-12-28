"""
Gecko Trade — Centralized Environment Configuration (zero hardcoded secrets).
All secrets are read strictly from environment variables on the server.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet, List


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.getenv(name, str(default)))))
    except Exception:
        return default


def _env_float(name: str, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(os.getenv(name, str(default)))))
    except Exception:
        return default


DEFAULT_PROXY_HOSTS: FrozenSet[str] = frozenset({
    "query1.finance.yahoo.com",
    "query2.finance.yahoo.com",
    "finance.yahoo.com",
    "fc.yahoo.com",
    "www.screener.in",
    "data-api.binance.vision",
    "nsearchives.nseindia.com",
    "economictimes.indiatimes.com",
    "feeds.finance.yahoo.com",
    "news.google.com",
    "generativelanguage.googleapis.com",
    "apiconnect.angelone.in",
})


@dataclass(frozen=True)
class Settings:
    app_name: str = "Gecko Trade API"
    version: str = "9.10.0-p8"
    env: str = field(default_factory=lambda: os.getenv("GECKO_ENV", "dev").strip().lower())
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").strip().upper())
    api_key: str = field(default_factory=lambda: os.getenv("GECKO_API_KEY", "").strip())
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    alert_webhook_url: str = field(default_factory=lambda: os.getenv("ALERT_WEBHOOK_URL", "").strip())
    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip())
    telegram_chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", "").strip())
    allowed_origins_raw: str = field(default_factory=lambda: os.getenv("ALLOWED_ORIGINS", "").strip())
    db_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("GECKO_DB_PATH", str(Path(__file__).resolve().parent.parent / "data" / "gecko_trade.db"))
        )
    )
    http_timeout_sec: float = field(default_factory=lambda: _env_float("HTTP_TIMEOUT_SEC", 8.0, 2.0, 30.0))
    http_max_retries: int = field(default_factory=lambda: _env_int("HTTP_MAX_RETRIES", 2, 0, 5))
    cache_ttl_quote: int = field(default_factory=lambda: _env_int("CACHE_TTL_QUOTE", 10, 2, 300))
    cache_ttl_search: int = field(default_factory=lambda: _env_int("CACHE_TTL_SEARCH", 60, 10, 600))
    cache_ttl_rss: int = field(default_factory=lambda: _env_int("CACHE_TTL_RSS", 180, 30, 1800))
    cache_ttl_nse_csv: int = field(default_factory=lambda: _env_int("CACHE_TTL_NSE_CSV", 3600, 300, 86400))
    rate_limit_read: int = field(default_factory=lambda: _env_int("RATE_LIMIT_READ", 90, 10, 1000))
    rate_limit_proxy: int = field(default_factory=lambda: _env_int("RATE_LIMIT_PROXY", 60, 10, 600))
    rate_limit_strict: int = field(default_factory=lambda: _env_int("RATE_LIMIT_STRICT", 20, 5, 200))
    proxy_hosts: FrozenSet[str] = DEFAULT_PROXY_HOSTS

    @property
    def is_production(self) -> bool:
        return self.env in ("prod", "production")

    @property
    def allowed_origins(self) -> List[str]:
        if self.allowed_origins_raw:
            return [o.strip() for o in self.allowed_origins_raw.split(",") if o.strip()]
        return [
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "http://localhost:5173",
            "https://appassets.geckotrade.local",
        ]

    def public_summary(self) -> dict:
        """Safe diagnostic summary — NEVER includes secret values."""
        return {
            "version": self.version,
            "env": self.env,
            "auth_required": bool(self.api_key) or self.is_production,
            "api_key_configured": bool(self.api_key),
            "gemini_configured": bool(self.gemini_api_key),
            "allowed_origins_count": len(self.allowed_origins),
            "http_timeout_sec": self.http_timeout_sec,
            "http_max_retries": self.http_max_retries,
            "db_file": self.db_path.name,
        }


def get_settings() -> Settings:
    """Reads live env vars (handy for tests and dynamic deployments)."""
    return Settings()
