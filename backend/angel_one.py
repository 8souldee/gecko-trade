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

import os
from typing import Any, Dict, List, Optional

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
        self.session: Any = None
        self.connected: bool = bool(self.jwt_token and self.api_key)
        self.last_error: Optional[str] = None

    @property
    def configured(self) -> bool:
        return bool(self.api_key and ((self.client_code and self.pin and self.totp_secret) or self.jwt_token))

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.jwt_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-UserType": "USER",
            "X-SourceID": "WEB",
            "X-ClientLocalIP": "127.0.0.1",
            "X-ClientPublicIP": "127.0.0.1",
            "X-MACAddress": "00:00:00:00:00:00",
            "X-PrivateKey": self.api_key,
        }

    def connect(self) -> bool:
        if self.jwt_token and self.api_key:
            self.connected = True
            self.last_error = None
            return True
        if not self.configured:
            self.last_error = "Missing ANGEL_* environment variables"
            return False
        try:
            import pyotp  # type: ignore
            totp = pyotp.TOTP(self.totp_secret).now()
        except ImportError:
            self.last_error = "Install pyotp (pip install pyotp) for automatic TOTP login"
            return False

        # Try SmartConnect SDK first, otherwise direct official REST login
        try:
            from SmartApi import SmartConnect  # type: ignore
            smart = SmartConnect(api_key=self.api_key)
            resp = smart.generateSession(self.client_code, self.pin, totp)
            if resp and resp.get("status"):
                self.session = smart
                self.jwt_token = resp.get("data", {}).get("jwtToken")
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
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "X-UserType": "USER",
                    "X-SourceID": "WEB",
                    "X-ClientLocalIP": "127.0.0.1",
                    "X-ClientPublicIP": "127.0.0.1",
                    "X-MACAddress": "00:00:00:00:00:00",
                    "X-PrivateKey": self.api_key,
                },
                json={"clientcode": self.client_code, "password": self.pin, "totp": totp},
                timeout=10.0,
            )
            data = r.json()
            if data.get("status") and data.get("data", {}).get("jwtToken"):
                self.jwt_token = data["data"]["jwtToken"]
                self.connected = True
                self.last_error = None
                return True
            self.last_error = str(data.get("message") or f"HTTP {r.status_code}")
            return False
        except Exception as e:
            self.last_error = str(e)
            return False

    def fetch_live_quotes(self, asset_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        """Batch fetch real-time NSE/BSE LTP & OHLC from Angel One SmartAPI Market Data endpoint."""
        if not self.connected and not self.connect():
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
            body = r.json()
            if not body.get("status"):
                self.last_error = str(body.get("message") or f"HTTP {r.status_code}")
                return {"ok": False, "error": self.last_error, "quotes": {}}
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
            "connected": self.connected,
            "supported_assets": list(ANGEL_TOKENS.keys()),
            "required_env_vars": [
                "ANGEL_API_KEY",
                "ANGEL_CLIENT_CODE",
                "ANGEL_PIN",
                "ANGEL_TOTP_SECRET",
            ],
            "note": (
                "Live session active"
                if self.connected
                else (self.last_error or "Set ANGEL_* env vars on your host (never in chat/Git) to enable live NSE/BSE/F&O quotes.")
            ),
        }
