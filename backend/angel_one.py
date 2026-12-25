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
from typing import Any, Dict, Optional

# Common NSE symbol tokens for Angel One SmartAPI (verify against latest OpenAPIScripMaster.json)
ANGEL_TOKENS: Dict[str, Dict[str, str]] = {
    "NIFTY": {"exchange": "NSE", "tradingsymbol": "Nifty 50", "symboltoken": "99926000"},
    "BANKNIFTY": {"exchange": "NSE", "tradingsymbol": "Nifty Bank", "symboltoken": "99926009"},
    "RELIANCE": {"exchange": "NSE", "tradingsymbol": "RELIANCE-EQ", "symboltoken": "2885"},
    "TCS": {"exchange": "NSE", "tradingsymbol": "TCS-EQ", "symboltoken": "11536"},
}


class AngelOneConnector:
    def __init__(self) -> None:
        self.api_key = os.getenv("ANGEL_API_KEY", "").strip()
        self.client_code = os.getenv("ANGEL_CLIENT_CODE", "").strip()
        self.pin = os.getenv("ANGEL_PIN", "").strip()
        self.totp_secret = os.getenv("ANGEL_TOTP_SECRET", "").strip()
        self.session: Any = None
        self.connected: bool = False
        self.last_error: Optional[str] = None

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.client_code and self.pin and self.totp_secret)

    def connect(self) -> bool:
        if not self.configured:
            self.last_error = "Missing ANGEL_* environment variables"
            return False
        try:
            import pyotp  # type: ignore
            from SmartApi import SmartConnect  # type: ignore

            totp = pyotp.TOTP(self.totp_secret).now()
            smart = SmartConnect(api_key=self.api_key)
            resp = smart.generateSession(self.client_code, self.pin, totp)
            if resp and resp.get("status"):
                self.session = smart
                self.connected = True
                self.last_error = None
                return True
            self.last_error = str(resp.get("message") if isinstance(resp, dict) else "Login failed")
            return False
        except ImportError:
            self.last_error = "Install optional packages: pip install smartapi-python pyotp"
            return False
        except Exception as e:
            self.last_error = str(e)
            return False

    def get_ltp(self, asset_id: str) -> Optional[float]:
        if not self.connected or not self.session:
            return None
        meta = ANGEL_TOKENS.get(asset_id)
        if not meta:
            return None
        try:
            resp = self.session.ltpData(meta["exchange"], meta["tradingsymbol"], meta["symboltoken"])
            if resp and resp.get("status") and resp.get("data"):
                return float(resp["data"]["ltp"])
        except Exception as e:
            self.last_error = str(e)
        return None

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
                else (self.last_error or "Set ANGEL_* env vars on your host (never in chat/Git) to enable live NSE/F&O.")
            ),
        }
