"""
Gecko Trade — Phase 2 Automated Backend Test Suite.
Runs with Python stdlib unittest + FastAPI TestClient (zero extra packages needed).
Also discoverable by pytest if installed.
Uses an isolated temporary SQLite DB and mocks outbound HTTP calls.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Isolate DB BEFORE importing main/engine
_TMP_DIR = tempfile.TemporaryDirectory(prefix="gecko_test_")
os.environ["GECKO_DB_PATH"] = str(Path(_TMP_DIR.name) / "test_gecko.db")
os.environ["GECKO_ENV"] = "dev"
os.environ.pop("GECKO_API_KEY", None)
os.environ.pop("GEMINI_API_KEY", None)

import httpx
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from angel_one import AngelOneConnector
from core.cache import TTLCache
from core.http_client import HostBlockedError, assert_allowed_url, fetch_with_retry
from core.logging_setup import redact_secrets
from database import GeckoDatabase
from engine import GeckoEngine
import main as main_mod
from proxy_routes import proxy_cache
from security import rate_limiter


def _mock_response(status: int, json_data=None, text: str = "", headers: dict | None = None) -> httpx.Response:
    req = httpx.Request("GET", "https://example.test/")
    if json_data is not None:
        return httpx.Response(status, json=json_data, headers=headers, request=req)
    return httpx.Response(status, text=text, headers=headers, request=req)


class TestTTLCache(unittest.TestCase):
    def test_hit_miss_stale_and_eviction(self):
        c = TTLCache(max_items=2)
        val, stale, _ = c.get("missing")
        self.assertIsNone(val)
        self.assertFalse(stale)

        c.set("a", {"v": 1}, ttl_sec=5)
        val, stale, age = c.get("a")
        self.assertEqual(val, {"v": 1})
        self.assertFalse(stale)
        self.assertGreaterEqual(age, 0.0)

        # Force expiry via internal timestamp
        c._store["a"] = (time.monotonic() - 1.0, time.monotonic() - 10.0, {"v": 1})
        s_val, is_stale, s_age = c.get("a", allow_stale=True)
        self.assertEqual(s_val, {"v": 1})
        self.assertTrue(is_stale)
        self.assertGreater(s_age, 5.0)

        # Evict expired on strict get
        v2, _, _ = c.get("a", allow_stale=False)
        self.assertIsNone(v2)

        # Capacity eviction
        c.set("k1", 1, ttl_sec=60)
        c.set("k2", 2, ttl_sec=60)
        c.set("k3", 3, ttl_sec=60)
        st = c.stats()
        self.assertEqual(st["entries"], 2)
        self.assertEqual(st["evictions"], 1)


class TestLoggingRedaction(unittest.TestCase):
    def test_redacts_all_secret_formats(self):
        fake_gemini = "AIza" + "SyFakeTestKey1234567890ABCDEFG"
        fake_aq = "AQ." + "AbFakeTokenValue9876543210XYZ"
        raw = (
            f"key={fake_gemini} alt={fake_aq} "
            f"https://x.test/api?key=supersecret123&a=1 "
            f"Authorization: Bearer my.jwt.token "
            f"x-goog-api-key: secretHdrVal pin=1234 totp=JBSWY3DPEHPK3PXP"
        )
        clean = redact_secrets(raw)
        for leaked in (fake_gemini, fake_aq, "supersecret123", "my.jwt.token", "secretHdrVal", "1234", "JBSWY3DPEHPK3PXP"):
            self.assertNotIn(leaked, clean)
        self.assertIn("[REDACTED_GEMINI_KEY]", clean)
        self.assertIn("[REDACTED_AUTH_KEY]", clean)


class TestHttpClient(unittest.TestCase):
    def test_ssrf_allowlist(self):
        self.assertEqual(
            assert_allowed_url("https://data-api.binance.vision/api/v3/klines"),
            "data-api.binance.vision",
        )
        for bad in (
            "http://data-api.binance.vision/api/v3/klines",
            "https://evil.example.com/steal",
            "file:///etc/passwd",
            "http://169.254.169.254/latest/meta-data/",
        ):
            with self.assertRaises(HostBlockedError):
                assert_allowed_url(bad)

    def test_retries_transient_503_and_429_then_succeeds(self):
        seq = [
            _mock_response(503, text="busy"),
            _mock_response(429, text="slow down", headers={"retry-after": "0"}),
            _mock_response(200, json_data={"ok": True}),
        ]
        mock_client = MagicMock(spec=httpx.AsyncClient)
        mock_client.request = AsyncMock(side_effect=seq)
        mock_client.aclose = AsyncMock()

        async def run():
            with patch("core.http_client.asyncio.sleep", new=AsyncMock()):
                return await fetch_with_retry(
                    "GET",
                    "https://data-api.binance.vision/api/v3/klines",
                    max_retries=2,
                    client=mock_client,
                )

        resp = asyncio.run(run())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(mock_client.request.call_count, 3)

    def test_raises_after_timeout_retries_exhausted(self):
        mock_client = MagicMock(spec=httpx.AsyncClient)
        mock_client.request = AsyncMock(side_effect=httpx.ReadTimeout("timeout"))

        async def run():
            with patch("core.http_client.asyncio.sleep", new=AsyncMock()):
                await fetch_with_retry(
                    "GET",
                    "https://query1.finance.yahoo.com/v8/finance/chart/^NSEI",
                    max_retries=1,
                    client=mock_client,
                )

        with self.assertRaises(httpx.ReadTimeout):
            asyncio.run(run())
        self.assertEqual(mock_client.request.call_count, 2)


class TestDatabaseV2(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="gecko_db_")
        self.db_path = Path(self.td.name) / "unit.db"
        self.db = GeckoDatabase(db_path=self.db_path)

    def tearDown(self):
        self.td.cleanup()

    def test_wal_schema_and_helpers(self):
        st = self.db.stats()
        self.assertEqual(st["schema_version"], 4)
        self.assertEqual(st["journal_mode"], "wal")

        # Candles cache upsert + load
        bars = [
            {"t": 1000, "o": 100, "h": 105, "l": 99, "c": 104, "v": 10, "tbv": 6},
            {"t": 2000, "o": 104, "h": 106, "l": 102, "c": 103, "v": 12, "tbv": 5},
        ]
        self.assertEqual(self.db.save_candles_cache("BTCUSDT", "1m", bars, "live-binance-vision"), 2)
        loaded = self.db.load_candles_cache("BTCUSDT", "1m")
        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded[0]["tbv"], 6.0)

        # News deduplication + age filtering
        now_ts = time.time()
        inserted = self.db.upsert_news_items([
            {"text": "RBI keeps repo rate steady", "country": "INDIA", "tags": ["RBI"], "score": 0.2, "impact": "HIGH", "fetched_ts": now_ts, "time": "10:00"},
            {"text": "  RBI keeps   repo rate steady ", "country": "INDIA", "tags": ["RBI"], "score": 0.2, "impact": "HIGH", "fetched_ts": now_ts, "time": "10:01"},
            {"text": "Old headline", "country": "US", "tags": ["US"], "score": -0.1, "impact": "MED", "fetched_ts": now_ts - 90000, "time": "01:00"},
        ])
        self.assertEqual(inserted, 2)
        recent = self.db.load_recent_news(max_age_sec=86400)
        self.assertEqual(len(recent), 1)
        self.assertIn("RBI", recent[0]["text"])

        # Signal log + open position persistence
        self.db.log_signal("BTCUSDT", "1m", "BUY CE", "A", 72.5, 45.0, 20.0, 95000.0, "live-binance-vision", {"rsi": 61})
        pos = {"asset_id": "BTCUSDT", "side": "CE", "strike": "95000 CE", "entry": 95000.0, "target": 96000.0, "sl": 94500.0}
        self.db.save_open_position(pos)
        self.assertEqual(self.db.load_open_position()["strike"], "95000 CE")
        self.db.save_open_position(None)
        self.assertIsNone(self.db.load_open_position())

        st2 = self.db.stats()
        self.assertEqual(st2["candles_cached"], 2)
        self.assertEqual(st2["news_items"], 2)
        self.assertEqual(st2["signal_logs"], 1)
        self.assertEqual(st2["open_positions"], 0)


class TestAngelOneRefresh(unittest.TestCase):
    def test_expired_token_refreshes_and_retries_quote(self):
        with patch.dict(os.environ, {
            "ANGEL_API_KEY": "test_angel_key",
            "ANGEL_JWT_TOKEN": "expired_jwt",
            "ANGEL_REFRESH_TOKEN": "valid_refresh",
        }, clear=False):
            c = AngelOneConnector()

        expired_resp = MagicMock()
        expired_resp.status_code = 401
        expired_resp.content = b'{"status":false,"errorcode":"AG8001","message":"Invalid Token"}'
        expired_resp.json.return_value = {"status": False, "errorcode": "AG8001", "message": "Invalid Token"}

        refresh_resp = MagicMock()
        refresh_resp.status_code = 200
        refresh_resp.json.return_value = {
            "status": True,
            "data": {"jwtToken": "fresh_jwt", "refreshToken": "fresh_refresh"},
        }

        ok_quote_resp = MagicMock()
        ok_quote_resp.status_code = 200
        ok_quote_resp.content = b'{"status":true}'
        ok_quote_resp.json.return_value = {
            "status": True,
            "data": {"fetched": [{"symbolToken": "99926000", "ltp": 25100.5, "open": 25000, "high": 25150, "low": 24980, "close": 25010, "percentChange": 0.36, "tradeVolume": 1000}]},
        }

        with patch("httpx.post", side_effect=[expired_resp, refresh_resp, ok_quote_resp]):
            out = c.fetch_live_quotes(["NIFTY"])

        self.assertTrue(out["ok"])
        self.assertEqual(out["quotes"]["NIFTY"]["ltp"], 25100.5)
        self.assertEqual(c.jwt_token, "fresh_jwt")


class TestEngineOfflineSafety(unittest.TestCase):
    def test_step_offline_never_crashes_or_fakes_candles(self):
        td = tempfile.TemporaryDirectory(prefix="gecko_eng_")
        try:
            eng = GeckoEngine(db_path=Path(td.name) / "eng.db")
            with patch.object(eng.market, "refresh_asset", new=AsyncMock()), \
                 patch.object(eng.news, "refresh_if_stale", new=AsyncMock()):
                payload = asyncio.run(eng.step())
            self.assertEqual(payload["active"]["grade"], "OFFLINE")
            self.assertEqual(payload["active"]["candles"], [])
            self.assertEqual(payload["active"]["signal"], "WAIT")
            self.assertFalse(payload["active"]["micro"]["supertrend_flipped"])
            self.assertEqual(eng.enter_position("BTCUSDT", "CE"), {})

            # Persistence across restart
            eng.db.save_open_position({"asset_id": "BTCUSDT", "side": "CE", "strike": "50000 CE", "entry": 50000.0, "target": 51000.0, "sl": 49500.0})
            eng2 = GeckoEngine(db_path=Path(td.name) / "eng.db")
            self.assertEqual(eng2.open_pos["strike"], "50000 CE")
        finally:
            td.cleanup()


class TestSecurityAndProxyRoutes(unittest.TestCase):
    def setUp(self):
        rate_limiter.reset()
        proxy_cache.clear()
        os.environ["GECKO_ENV"] = "dev"
        os.environ.pop("GECKO_API_KEY", None)
        os.environ.pop("GEMINI_API_KEY", None)
        self.client = TestClient(main_mod.app)

    def tearDown(self):
        os.environ["GECKO_ENV"] = "dev"
        os.environ.pop("GECKO_API_KEY", None)
        os.environ.pop("GEMINI_API_KEY", None)
        rate_limiter.reset()

    def test_auth_enforced_on_all_api_and_ws_except_health(self):
        os.environ["GECKO_API_KEY"] = "top-secret-gecko-token"

        # Public health JSON + OLED HTML
        r_h = self.client.get("/api/health")
        self.assertEqual(r_h.status_code, 200)
        self.assertNotIn("top-secret-gecko-token", r_h.text)
        self.assertEqual(r_h.json()["database"]["schema_version"], 4)
        self.assertEqual(r_h.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r_h.headers["X-Frame-Options"], "DENY")
        self.assertEqual(r_h.headers["Cache-Control"], "no-store, max-age=0")

        r_html = self.client.get("/health")
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("text/html", r_html.headers["content-type"])
        self.assertIn("GECKO TRADE", r_html.text)
        self.assertNotIn("top-secret-gecko-token", r_html.text)

        # Protected GET and POST routes reject missing/wrong key
        for method, path in (
            ("GET", "/api/state"),
            ("GET", "/api/angel/quotes"),
            ("GET", "/api/proxy/yahoo?symbol=^NSEI"),
            ("GET", "/api/trades/export"),
            ("POST", "/api/trade"),
            ("POST", "/api/proxy/gemini"),
        ):
            r_unauth = self.client.request(method, path, json={"action": "CE"} if method == "POST" else None)
            self.assertEqual(r_unauth.status_code, 401, f"Expected 401 on {method} {path}")

        # Valid X-API-Key and Bearer succeed
        r_ok1 = self.client.get("/api/state", headers={"X-API-Key": "top-secret-gecko-token"})
        self.assertEqual(r_ok1.status_code, 200)
        r_ok2 = self.client.get("/api/trades/export", headers={"Authorization": "Bearer top-secret-gecko-token"})
        self.assertEqual(r_ok2.status_code, 200)
        self.assertIn("Time,Asset,Contract,Reason,PnL_INR", r_ok2.text)

        # CORS preflight OPTIONS is not rejected by API key auth
        r_opt = self.client.options("/api/state", headers={"Origin": "http://localhost:8000", "Access-Control-Request-Method": "GET"})
        self.assertNotEqual(r_opt.status_code, 401)

        # WebSocket rejects unauthorized and accepts valid token
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect("/ws/live"):
                pass
        self.assertEqual(ctx.exception.code, 1008)

        with self.client.websocket_connect("/ws/live?token=top-secret-gecko-token") as ws:
            msg = ws.receive_json()
            self.assertIn("wallet", msg)

    def test_production_missing_api_key_returns_503_and_hsts(self):
        os.environ["GECKO_ENV"] = "production"
        os.environ.pop("GECKO_API_KEY", None)
        r = self.client.get("/api/state")
        self.assertEqual(r.status_code, 503)
        self.assertIn("Strict-Transport-Security", r.headers)

    def test_rate_limit_strict_bucket_returns_429(self):
        os.environ["RATE_LIMIT_STRICT"] = "5"
        try:
            statuses = [self.client.post("/api/config", json={"trailing_sl": True}).status_code for _ in range(6)]
            self.assertEqual(statuses[:5], [200] * 5)
            self.assertEqual(statuses[5], 429)
        finally:
            os.environ.pop("RATE_LIMIT_STRICT", None)

    def test_proxy_routes_cache_stale_ssrf_and_gemini(self):
        yahoo_mock = _mock_response(200, json_data={"chart": {"result": [{"meta": {"regularMarketPrice": 25200.0, "chartPreviousClose": 25000.0}}]}})
        with patch("proxy_routes.fetch_with_retry", new=AsyncMock(return_value=yahoo_mock)) as mf:
            r1 = self.client.get("/api/proxy/yahoo?symbol=^NSEI&interval=15m&range=1mo")
            r2 = self.client.get("/api/proxy/yahoo?symbol=^NSEI&interval=15m&range=1mo")
            self.assertEqual(r1.status_code, 200)
            self.assertFalse(r1.json()["cached"])
            self.assertTrue(r2.json()["cached"])
            self.assertEqual(mf.call_count, 1)

        # Force cache stale and simulate upstream outage -> honest "delayed" fallback
        proxy_cache._store["yahoo:^NSEI:15m:1mo"] = (time.monotonic() - 1.0, time.monotonic() - 30.0, proxy_cache._store["yahoo:^NSEI:15m:1mo"][2])
        with patch("proxy_routes.fetch_with_retry", new=AsyncMock(side_effect=httpx.ReadTimeout("down"))):
            r3 = self.client.get("/api/proxy/yahoo?symbol=^NSEI&interval=15m&range=1mo")
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(r3.json()["status"], "delayed")
            self.assertTrue(r3.json()["stale"])

        # Binance proxy
        bin_mock = _mock_response(200, json_data=[[1700000000000, "50000", "50100", "49900", "50050", "10", 0, 0, 0, "6"]])
        with patch("proxy_routes.fetch_with_retry", new=AsyncMock(return_value=bin_mock)):
            rb = self.client.get("/api/proxy/binance?symbol=BTCUSDT&interval=15m&limit=10")
            self.assertEqual(rb.status_code, 200)
            self.assertEqual(rb.json()["source"], "data-api.binance.vision")

        # NSE CSV proxy cache MISS -> HIT
        csv_mock = _mock_response(200, text="SYMBOL,NAME OF COMPANY\nRELIANCE,Reliance Industries\n")
        with patch("proxy_routes.fetch_with_retry", new=AsyncMock(return_value=csv_mock)):
            rc1 = self.client.get("/api/proxy/nse-csv")
            rc2 = self.client.get("/api/proxy/nse-csv")
            self.assertEqual(rc1.status_code, 200)
            self.assertEqual(rc1.headers["X-Gecko-Cache"], "MISS")
            self.assertEqual(rc2.headers["X-Gecko-Cache"], "HIT")

        # RSS allowlist + SSRF rejection
        rss_xml = "<rss><channel><item><title>Nifty rallies</title><link>https://example.test</link><pubDate>Sat</pubDate></item></channel></rss>"
        with patch("proxy_routes.fetch_with_retry", new=AsyncMock(return_value=_mock_response(200, text=rss_xml))):
            rr = self.client.get("/api/proxy/rss?feed=india")
            self.assertEqual(rr.status_code, 200)
            self.assertEqual(rr.json()["count"], 1)
        self.assertEqual(self.client.get("/api/proxy/rss?feed=http://evil.com").status_code, 400)
        self.assertEqual(self.client.get("/api/proxy/yahoo?symbol=../../etc/passwd").status_code, 400)

        # Global indices live mocked (verify 1-day change uses closes[-2], not 5-day chartPreviousClose)
        idx_mock = _mock_response(200, json_data={
            "chart": {
                "result": [{
                    "meta": {"regularMarketPrice": 25280.4, "chartPreviousClose": 25728.55},
                    "indicators": {"quote": [{"close": [25728.55, 25526.0, 25280.4]}]},
                }]
            }
        })
        with patch("proxy_routes.fetch_with_retry", new=AsyncMock(return_value=idx_mock)):
            rg = self.client.get("/api/proxy/global-indices")
            self.assertEqual(rg.status_code, 200)
            self.assertEqual(rg.json()["status"], "live")
            self.assertEqual(rg.json()["live_count"], 11)
            self.assertEqual(rg.json()["indices"][0]["chg_pct"], -0.96)

        # Gemini relay: honest 503 when unset, clean 200 without leaking key when set
        rg_off = self.client.post("/api/proxy/gemini", json={"prompt": "hi"})
        self.assertEqual(rg_off.status_code, 503)

        os.environ["GEMINI_API_KEY"] = "AIzaTestOnlyNeverLeakThisValue99999"
        gem_mock = _mock_response(200, json_data={"candidates": [{"content": {"parts": [{"text": "Mock analysis OK"}]}}]})
        with patch("proxy_routes.fetch_with_retry", new=AsyncMock(return_value=gem_mock)):
            rg_on = self.client.post("/api/proxy/gemini", json={"prompt": "hi"})
            self.assertEqual(rg_on.status_code, 200)
            self.assertEqual(rg_on.json()["text"], "Mock analysis OK")
            self.assertNotIn("AIzaTestOnlyNeverLeakThisValue99999", rg_on.text)

    def test_fundamentals_endpoint_and_checklist(self):
        from proxy_routes import _parse_quote_summary, proxy_cache

        os.environ["GECKO_API_KEY"] = "test-fund-key-123"
        headers = {"X-API-Key": "test-fund-key-123"}
        proxy_cache.clear()

        # Auth enforced & symbol validated
        self.assertEqual(self.client.get("/api/proxy/fundamentals?symbol=RELIANCE.NS").status_code, 401)
        self.assertEqual(
            self.client.get("/api/proxy/fundamentals?symbol=../bad", headers=headers).status_code,
            400,
        )

        sample = {
            "price": {"longName": "Test Corp", "currency": "INR", "regularMarketPrice": {"raw": 100.0}, "marketCap": {"fmt": "1.2T"}},
            "assetProfile": {"sector": "Technology", "industry": "Software", "longBusinessSummary": "Test summary."},
            "summaryDetail": {"trailingPE": {"raw": 18.0, "fmt": "18.0"}, "forwardPE": {"raw": 14.0, "fmt": "14.0"}, "fiftyTwoWeekLow": {"fmt": "80"}, "fiftyTwoWeekHigh": {"fmt": "120"}},
            "defaultKeyStatistics": {"priceToBook": {"fmt": "3.2"}, "trailingEps": {"fmt": "5.5"}},
            "financialData": {
                "returnOnEquity": {"raw": 0.25, "fmt": "25.0%"},
                "debtToEquity": {"raw": 20.0, "fmt": "20.0%"},
                "profitMargins": {"raw": 0.18, "fmt": "18.0%"},
                "freeCashflow": {"raw": 500.0, "fmt": "500B"},
                "targetMeanPrice": {"raw": 125.0, "fmt": "125"},
                "recommendationKey": "buy",
            },
            "earnings": {
                "financialsChart": {
                    "yearly": [{"date": 2026, "revenue": {"fmt": "100B"}, "earnings": {"fmt": "18B"}, "profitMargin": {"fmt": "18%"}}],
                    "quarterly": [{"fiscalQuarter": "2Q2027", "revenue": {"fmt": "28B"}, "earnings": {"fmt": "5B"}, "profitMargin": {"fmt": "17.8%"}}],
                }
            },
        }
        parsed = _parse_quote_summary("TEST.NS", sample)
        self.assertEqual(parsed["overview"]["name"], "Test Corp")
        self.assertEqual(parsed["fundamentals"]["pe_trailing"], "18.0")
        self.assertEqual(len(parsed["financials"]["yearly"]), 1)
        self.assertEqual(len(parsed["financials"]["quarterly"]), 1)
        self.assertEqual(parsed["checklist"]["verdict"], "STRONG QUALITY")

        with patch("proxy_routes._fetch_yahoo_fundamentals_raw", new=AsyncMock(return_value=parsed)) as mf:
            r1 = self.client.get("/api/proxy/fundamentals?symbol=TEST.NS", headers=headers)
            r2 = self.client.get("/api/proxy/fundamentals?symbol=TEST.NS", headers=headers)
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertFalse(r1.json()["cached"])
            self.assertTrue(r2.json()["cached"])
            self.assertEqual(mf.await_count, 1)

    def test_screener_parser_and_ipos_hub(self):
        from proxy_routes import _parse_screener_html
        fake_html = '''
        <h1>Sample India Ltd</h1>
        <span class="name">Market Cap</span><span class="number">10,000</span>
        <span class="name">Current Price</span><span class="number">500</span>
        <span class="name">High / Low</span><span class="number">600</span> / <span class="number">400</span>
        <span class="name">Stock P/E</span><span class="number">20.0</span>
        <span class="name">Book Value</span><span class="number">250</span>
        <span class="name">Dividend Yield</span><span class="number">1.0</span>
        <span class="name">ROCE</span><span class="number">18.5</span>
        <span class="name">ROE</span><span class="number">16.2</span>
        <span class="name">Face Value</span><span class="number">5.0</span>
        <div class="sub show-more-box about">Sample manufacturer.</div>
        <div class="pros"><ul><li>Low debt</li></ul></div>
        <div class="cons"><ul><li>Cyclical margin</li></ul></div>
        <section id="quarters"><table><tr><th></th><th>Mar 2026</th><th>Jun 2026</th></tr>
          <tr><td>Sales +</td><td>1,200</td><td>1,300</td></tr>
          <tr><td>OPM %</td><td>15%</td><td>16%</td></tr>
          <tr><td>Net Profit +</td><td>120</td><td>140</td></tr>
        </table></section>
        '''
        parsed = _parse_screener_html("SAMPLE.NS", fake_html)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["overview"]["name"], "Sample India Ltd")
        self.assertEqual(parsed["overview"]["market_cap"], "₹10,000 Cr")
        self.assertEqual(parsed["fundamentals"]["pe_trailing"], "20.0")
        self.assertEqual(parsed["fundamentals"]["roe"], "16.2%")
        self.assertEqual(parsed["fundamentals"]["face_value"], "₹5.0")
        self.assertEqual(parsed["checklist"]["verdict"], "STRONG QUALITY")
        self.assertEqual(len(parsed["financials"]["quarterly"]), 2)

        os.environ["GECKO_API_KEY"] = "test-fund-key-123"
        with patch("main.fetch_ipo_news", new=AsyncMock(return_value=[{"title": "Test IPO News", "link": "https://example.com", "pub_date": "Mon"}])):
            ri = self.client.get("/api/ipos", headers={"X-API-Key": "test-fund-key-123"})
            self.assertEqual(ri.status_code, 200)
            body = ri.json()
            self.assertGreaterEqual(len(body["ipos"]), 8)
            self.assertIn("makes", body["ipos"][0])
            self.assertIn("sells_to", body["ipos"][0])
            self.assertIn("competitors", body["ipos"][0])
            self.assertEqual(len(body["news"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
