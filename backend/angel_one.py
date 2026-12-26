"""
Gecko Trade — Angel One SmartAPI Connector (Free India NSE/BSE/F&O API).
Reads credentials ONLY from environment variables (never hardcoded or committed):
  - ANGEL_API_KEY
  - ANGEL_CLIENT_CODE
  - ANGEL_PIN
  - ANGEL_TOTP_SECRET

To enable live NSE/F&O feeds when deploying, install optional deps:
  pip install smartapi-python pyotp
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from typing import Any, Dict, List, Optional

IST = timezone(timedelta(hours=5, minutes=30))
TOKEN_ERR_CODES = {"AG8001", "AG8002", "AG8003", "AB1010", "AB1004"}

# Common NSE/BSE symbol tokens for Angel One SmartAPI (verify against OpenAPIScripMaster.json)
ANGEL_TOKENS: Dict[str, Dict[str, str]] = {
    "NIFTY": {"exchange": "NSE", "tradingsymbol": "Nifty 50", "symboltoken": "99926000"},
    "BANKNIFTY": {"exchange": "NSE", "tradingsymbol": "Nifty Bank", "symboltoken": "99926009"},
    "SENSEX": {"exchange": "BSE", "tradingsymbol": "SENSEX", "symboltoken": "99919000"},
    "RELIANCE": {"exchange": "NSE", "tradingsymbol": "RELIANCE-EQ", "symboltoken": "2885"},
    "TCS": {"exchange": "NSE", "tradingsymbol": "TCS-EQ", "symboltoken": "11536"},
    "HDFCBANK": {"exchange": "NSE", "tradingsymbol": "HDFCBANK-EQ", "symboltoken": "1333"},
    "ICICIBANK": {"exchange": "NSE", "tradingsymbol": "ICICIBANK-EQ", "symboltoken": "4963"},
    "SBIN": {"exchange": "NSE", "tradingsymbol": "SBIN-EQ", "symboltoken": "3045"},
    "INFY": {"exchange": "NSE", "tradingsymbol": "INFY-EQ", "symboltoken": "1594"},
}


class AngelOneConnector:
    def __init__(self) -> None:
        self.api_key = os.getenv("ANGEL_API_KEY", "").strip()
        self.client_code = os.getenv("ANGEL_CLIENT_CODE", "").strip()
        self.pin = os.getenv("ANGEL_PIN", "").strip()
        self.totp_secret = os.getenv("ANGEL_TOTP_SECRET", "").strip()
        self.jwt_token: Optional[str] = os.getenv("ANGEL_JWT_TOKEN", "").strip() or None
        self.refresh_token: Optional[str] = os.getenv("ANGEL_REFRESH_TOKEN", "").strip() or None
        self.login_date_ist: Optional[str] = None
        self.session: Any = None
        self.connected: bool = bool(self.jwt_token and self.api_key)
        self.last_error: Optional[str] = None

    @property
    def can_auto_login(self) -> bool:
        return bool(self.api_key and self.client_code and self.pin and self.totp_secret)

    @property
    def configured(self) -> bool:
        return bool(self.can_auto_login or (self.api_key and self.jwt_token))

    def _today_ist(self) -> str:
        return datetime.now(IST).strftime("%Y-%m-%d")

    def _base_headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-UserType": "USER",
            "X-SourceID": "WEB",
            "X-ClientLocalIP": "127.0.0.1",
            "X-ClientPublicIP": "127.0.0.1",
            "X-MACAddress": "00:00:00:00:00:00",
            "X-PrivateKey": self.api_key,
        }

    def _headers(self) -> Dict[str, str]:
        h = self._base_headers()
        h["Authorization"] = f"Bearer {self.jwt_token}"
        return h

    def _is_token_expired(self, body: Dict[str, Any], status_code: int = 200) -> bool:
        if status_code in (401, 403):
            return True
        code = str(body.get("errorcode") or body.get("errorCode") or "").upper()
        msg = str(body.get("message") or "").lower()
        return code in TOKEN_ERR_CODES or ("token" in msg and ("expir" in msg or "invalid" in msg)) or "session expired" in msg

    def refresh_session(self) -> bool:
        if not (self.api_key and self.refresh_token):
            return False
        try:
            import httpx
            r = httpx.post(
                "https://apiconnect.angelone.in/rest/auth/angelbroking/jwt/v1/generateTokens",
                headers=self._headers(),
                json={"refreshToken": self.refresh_token},
                timeout=10.0,
            )
            data = r.json()
            if data.get("status") and data.get("data", {}).get("jwtToken"):
                self.jwt_token = data["data"]["jwtToken"]
                self.refresh_token = data["data"].get("refreshToken") or self.refresh_token
                self.login_date_ist = self._today_ist()
                self.connected = True
                self.last_error = None
                return True
        except Exception as e:
            self.last_error = str(e)
        return False

    def connect(self, force: bool = False) -> bool:
        if force:
            self.jwt_token = None
            self.session = None
            self.connected = False
        elif self.jwt_token and self.api_key:
            # If we can auto-login and day rolled over in IST, refresh proactively
            if self.can_auto_login and self.login_date_ist and self.login_date_ist != self._today_ist():
                if self.refresh_session():
                    return True
                self.jwt_token = None
            else:
                self.connected = True
                self.last_error = None
                return True
        if not self.can_auto_login:
            if self.jwt_token and self.api_key:
                self.connected = True
                self.last_error = None
                return True
            self.last_error = "Daily JWT expired or missing. Set ANGEL_API_KEY, ANGEL_CLIENT_CODE, ANGEL_PIN, and ANGEL_TOTP_SECRET env vars for auto-refresh."
            return False
        try:
            import pyotp  # type: ignore
            totp = pyotp.TOTP(self.totp_secret).now()
        except ImportError:
            self.last_error = "Install pyotp (pip install pyotp) for automatic daily TOTP login"
            return False

        # Try SmartConnect SDK first, otherwise direct official REST login
        try:
            from SmartApi import SmartConnect  # type: ignore
            smart = SmartConnect(api_key=self.api_key)
            resp = smart.generateSession(self.client_code, self.pin, totp)
            if resp and resp.get("status"):
                data = resp.get("data") or {}
                self.session = smart
                self.jwt_token = data.get("jwtToken")
                self.refresh_token = data.get("refreshToken") or self.refresh_token
                self.login_date_ist = self._today_ist()
                self.connected = True
                self.last_error = None
                return True
            self.last_error = str(resp.get("message") if isinstance(resp, dict) else "Login failed")
            return False
        except ImportError:
            pass
        except Exception as e:
            self.last_error = str(e)
            return False

        try:
            import httpx
            r = httpx.post(
                "https://apiconnect.angelone.in/rest/auth/angelbroking/user/v1/loginByPassword",
                headers=self._base_headers(),
                json={"clientcode": self.client_code, "password": self.pin, "totp": totp},
                timeout=10.0,
            )
            data = r.json()
            if data.get("status") and data.get("data", {}).get("jwtToken"):
                d = data["data"]
                self.jwt_token = d["jwtToken"]
                self.refresh_token = d.get("refreshToken") or self.refresh_token
                self.login_date_ist = self._today_ist()
                self.connected = True
                self.last_error = None
                return True
            self.last_error = str(data.get("message") or f"HTTP {r.status_code}")
            return False
        except Exception as e:
            self.last_error = str(e)
            return False

    def fetch_live_quotes(self, asset_ids: Optional[List[str]] = None, _retried: bool = False) -> Dict[str, Any]:
        """Batch fetch real-time NSE/BSE LTP & OHLC from Angel One SmartAPI Market Data endpoint."""
        if not self.connected or (self.can_auto_login and self.login_date_ist and self.login_date_ist != self._today_ist()):
            if not self.connect():
                return {"ok": False, "error": self.last_error or "Not connected", "quotes": {}}
        ids = [a.upper() for a in (asset_ids or list(ANGEL_TOKENS.keys())) if a.upper() in ANGEL_TOKENS]
        exchange_tokens: Dict[str, List[str]] = {}
        tok_to_id: Dict[str, str] = {}
        for aid in ids:
            meta = ANGEL_TOKENS[aid]
            exchange_tokens.setdefault(meta["exchange"], []).append(meta["symboltoken"])
            tok_to_id[meta["symboltoken"]] = aid
        try:
            import httpx
            r = httpx.post(
                "https://apiconnect.angelone.in/rest/secure/angelbroking/market/v1/quote/",
                headers=self._headers(),
                json={"mode": "FULL", "exchangeTokens": exchange_tokens},
                timeout=10.0,
            )
            body = r.json() if r.content else {}
            if not body.get("status"):
                if not _retried and self._is_token_expired(body, r.status_code):
                    # Try refreshToken first, then full daily TOTP re-login
                    if self.refresh_session() or (self.can_auto_login and self.connect(force=True)):
                        return self.fetch_live_quotes(asset_ids=ids, _retried=True)
                self.connected = False
                self.last_error = str(body.get("message") or f"HTTP {r.status_code}")
                return {"ok": False, "expired": self._is_token_expired(body, r.status_code), "error": self.last_error, "quotes": {}}
            fetched = body.get("data", {}).get("fetched", []) or []
            quotes: Dict[str, Any] = {}
            for item in fetched:
                tok = str(item.get("symbolToken", ""))
                aid = tok_to_id.get(tok, tok)
                quotes[aid] = {
                    "ltp": item.get("ltp"),
                    "open": item.get("open"),
                    "high": item.get("high"),
                    "low": item.get("low"),
                    "close": item.get("close"),
                    "pct_change": item.get("percentChange"),
                    "volume": item.get("tradeVolume"),
                }
            return {"ok": True, "source": "Angel One SmartAPI", "quotes": quotes}
        except Exception as e:
            self.last_error = str(e)
            return {"ok": False, "error": self.last_error, "quotes": {}}

    def get_ltp(self, asset_id: str) -> Optional[float]:
        if self.session:
            meta = ANGEL_TOKENS.get(asset_id)
            if meta:
                try:
                    resp = self.session.ltpData(meta["exchange"], meta["tradingsymbol"], meta["symboltoken"])
                    if resp and resp.get("status") and resp.get("data"):
                        return float(resp["data"]["ltp"])
                except Exception as e:
                    self.last_error = str(e)
        res = self.fetch_live_quotes([asset_id])
        q = res.get("quotes", {}).get(asset_id.upper())
        return float(q["ltp"]) if q and q.get("ltp") is not None else None

    def status(self) -> Dict[str, Any]:
        return {
            "broker": "Angel One SmartAPI",
            "free_api": True,
            "configured": self.configured,
            "auto_refresh_enabled": self.can_auto_login,
            "connected": self.connected,
            "login_date_ist": self.login_date_ist,
            "supported_assets": list(ANGEL_TOKENS.keys()),
            "required_env_vars": [
                "ANGEL_API_KEY",
                "ANGEL_CLIENT_CODE",
                "ANGEL_PIN",
                "ANGEL_TOTP_SECRET",
            ],
            "note": (
                "Live session active (auto-refreshes daily via TOTP)"
                if self.connected and self.can_auto_login
                else ("Live JWT active (expires daily at midnight IST)" if self.connected
                      else (self.last_error or "Set ANGEL_* env vars on your host (never in chat/Git) for live auto-refreshing NSE/BSE/F&O quotes."))
            ),
        }
