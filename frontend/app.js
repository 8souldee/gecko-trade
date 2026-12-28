/* Gecko Trade v9.8.0 — Phase 6 Responsive Terminal Logic
 * Zero dependencies · Zero fake candles · Zero hardcoded colors.
 * Preserves all 17 legacy localStorage keys; excludes gt_keys & gt_pin_hash from export/import.
 */
(function () {
  "use strict";

  const CORE_ASSETS = [
    { id: "NIFTY", name: "NIFTY 50", cat: "F&O", country: "INDIA", source: "yahoo", symbol: "^NSEI", cur: "₹", dec: 2 },
    { id: "BANKNIFTY", name: "BANKNIFTY", cat: "F&O", country: "INDIA", source: "yahoo", symbol: "^NSEBANK", cur: "₹", dec: 2 },
    { id: "BTCUSDT", name: "BTC / USDT", cat: "Crypto", country: "CRYPTO", source: "binance", symbol: "BTCUSDT", cur: "$", dec: 1 },
    { id: "ETHUSDT", name: "ETH / USDT", cat: "Crypto", country: "CRYPTO", source: "binance", symbol: "ETHUSDT", cur: "$", dec: 2 },
    { id: "SOLUSDT", name: "SOL / USDT", cat: "Crypto", country: "CRYPTO", source: "binance", symbol: "SOLUSDT", cur: "$", dec: 2 },
    { id: "RELIANCE", name: "RELIANCE", cat: "Stocks", country: "INDIA", source: "yahoo", symbol: "RELIANCE.NS", cur: "₹", dec: 2 },
    { id: "TCS", name: "TCS", cat: "Stocks", country: "INDIA", source: "yahoo", symbol: "TCS.NS", cur: "₹", dec: 2 },
    { id: "NVDA", name: "NVDA", cat: "Stocks", country: "US", source: "yahoo", symbol: "NVDA", cur: "$", dec: 2 },
    { id: "XAUUSD", name: "GOLD (XAU)", cat: "Global", country: "GLOBAL", source: "yahoo", symbol: "GC=F", cur: "$", dec: 2 },
    { id: "US500", name: "S&P 500", cat: "Global", country: "US", source: "yahoo", symbol: "^GSPC", cur: "$", dec: 2 },
  ];

  // Export/import allowlist — strictly excludes gt_keys and gt_pin_hash!
  const EXPORTABLE_KEYS = [
    "gt_watchlist",
    "gt_wallet",
    "gt_positions",
    "gt_open_pos",
    "gt_trade_history",
    "gt_portfolio",
    "gt_prefs",
    "gt_theme",
    "gt_overlays",
    "gt_custom_stocks",
  ];

  const TAB_ORDER = ["desk", "markets", "news", "proof", "portfolio", "settings"];

  const loadLS = (key, fallback) => {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (_) {
      return fallback;
    }
  };
  const saveLS = (key, val) => {
    try {
      localStorage.setItem(key, JSON.stringify(val));
    } catch (_) {}
  };

  const esc = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  const cssVar = (name) =>
    getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";

  const normalizeTheme = (t) => {
    const raw = String(t || "oled").toLowerCase().replace(/"/g, "");
    if (raw === "slate") return "slate";
    if (raw === "light") return "light";
    return "oled"; // maps legacy 'black' -> 'oled'
  };

  const fmtNum = (n, dec = 2) => {
    if (n === null || n === undefined || !Number.isFinite(Number(n))) return "—";
    return Number(n).toLocaleString("en-IN", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  };

  const fmtAge = (sec) => {
    if (sec === null || sec === undefined || !Number.isFinite(Number(sec))) return "n/a";
    const s = Math.max(0, Math.round(Number(sec)));
    if (s < 60) return `${s}s`;
    if (s < 3600) return `${Math.round(s / 60)}m`;
    return `${(s / 3600).toFixed(1)}h`;
  };

  const fmtTimeShort = (tsSec, tf) => {
    const d = new Date(tsSec * 1000);
    if (tf === "1d") return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
    return d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
  };

  // Persistent legacy state (preserving all gt_* keys)
  let keys = loadLS("gt_keys", { gemini: "", angel: "", client: "", backend: "", backendKey: "" });
  let wallet = loadLS("gt_wallet", { cash: 100000, wins: 0, losses: 0 });
  let legacyOpenPos = loadLS("gt_open_pos", null);
  let positions = loadLS("gt_positions", []);
  let tradeHistory = loadLS("gt_trade_history", []);
  let watchlist = loadLS("gt_watchlist", ["NIFTY", "BTCUSDT", "RELIANCE", "TCS", "NVDA"]);
  let theme = normalizeTheme(localStorage.getItem("gt_theme") ? loadLS("gt_theme", "oled") : "oled");
  let overlays = (() => {
    const raw = loadLS("gt_overlays", { ema9: true, ema21: true, vwap: true });
    return {
      ema9: raw.ema9 !== undefined ? !!raw.ema9 : raw.ema !== undefined ? !!raw.ema : true,
      ema21: raw.ema21 !== undefined ? !!raw.ema21 : raw.ema !== undefined ? !!raw.ema : true,
      vwap: raw.vwap !== undefined ? !!raw.vwap : true,
    };
  })();

  const state = {
    tab: "desk",
    activeAsset: CORE_ASSETS[0],
    tf: "15m",
    whyTab: "chart",
    fundTab: "overview",
    fundData: null,
    fundLoading: false,
    fundError: "",
    ipoFilter: "ALL",
    ipoData: [],
    ipoNews: [],
    ipoSnapshot: "",
    ipoDisclaimer: "",
    newsFilter: "ALL",
    backendOnline: false,
    backendStatus: "offline",
    backendVersion: "",
    backendAuthError: false,
    backendPayload: null,
    activeAnalysis: null,
    candles: [],
    chartLoading: false,
    chartError: "",
    chartFeedMode: "offline",
    chartSourceLabel: "",
    sparklines: {},
    newsItems: [],
    newsLiveOk: false,
    newsError: "",
    globalIndices: null,
    wfReport: null,
    costProfiles: null,
    engineStatus: null,
    alerts: null,
    // Chart viewport state
    viewStart: 0,
    viewCount: 72,
    hoverIdx: -1,
    dragging: false,
    dragStartX: 0,
    dragStartView: 0,
    pinchDist: 0,
    pinchCount: 0,
    pointers: new Map(),
    masterStocks: [],
    refreshTimer: null,
  };

  const $ = (id) => document.getElementById(id);

  const backendBase = () => {
    const custom = (keys.backend || "").trim().replace(/\/+$/, "");
    if (custom) return custom;
    if (location.hostname === "appassets.geckotrade.local") return "";
    if (location.protocol === "http:" || location.protocol === "https:") return location.origin;
    return "";
  };

  const apiFetch = async (path, opts = {}) => {
    const base = backendBase();
    if (!base) throw new Error("No backend URL configured");
    const headers = Object.assign({}, opts.headers || {});
    if (keys.backendKey) headers["X-API-Key"] = keys.backendKey;
    if (opts.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), opts.timeoutMs || 15000);
    try {
      const resp = await fetch(`${base}${path}`, { ...opts, headers, signal: ctrl.signal });
      const text = await resp.text();
      let json = null;
      try {
        json = text ? JSON.parse(text) : null;
      } catch (_) {}
      if (!resp.ok) {
        const err = new Error((json && (json.detail || json.error)) || `HTTP ${resp.status}`);
        err.status = resp.status;
        throw err;
      }
      return json;
    } finally {
      clearTimeout(timer);
    }
  };

  let toastTimer = null;
  const toast = (msg) => {
    const el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(timerOrNull());
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2900);
  };
  const timerOrNull = () => toastTimer;

  const setPill = (pillId, textId, mode, label) => {
    const pill = $(pillId);
    const txt = $(textId);
    if (!pill || !txt) return;
    pill.classList.remove("live", "delayed", "offline");
    pill.classList.add(mode === "live" ? "live" : mode === "delayed" ? "delayed" : "offline");
    txt.textContent = label || mode.toUpperCase();
  };

  // --- Theme ---
  const applyTheme = (t, persist = true) => {
    theme = normalizeTheme(t);
    document.documentElement.setAttribute("data-theme", theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", cssVar("--bg"));
    document.querySelectorAll("[data-set-theme]").forEach((b) => {
      b.classList.toggle("active", b.dataset.setTheme === theme);
    });
    if (persist) saveLS("gt_theme", theme);
    drawMainChart();
    if (state.wfReport) drawEquityChart(state.wfReport.trades || []);
    if (state.backendPayload) renderScanner();
  };

  // --- Navigation ---
  const switchTab = (tab) => {
    if (!TAB_ORDER.includes(tab)) return;
    state.tab = tab;
    document.querySelectorAll("[data-view]").forEach((el) => {
      el.classList.toggle("hidden", el.dataset.view !== tab);
    });
    document.querySelectorAll(".side-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tab);
    });
    document.querySelectorAll(".bnav-btn").forEach((b) => {
      if (b.dataset.accountTab) {
        b.classList.toggle("active", tab === "portfolio" || tab === "settings");
      } else {
        b.classList.toggle("active", b.dataset.tab === tab);
      }
    });
    if (tab === "desk") {
      requestAnimationFrame(() => drawMainChart());
    } else if (tab === "markets") {
      loadGlobalIndices();
      renderScanner();
      renderStockSearch($("stockSearchInput").value);
      loadIpos();
    } else if (tab === "news") {
      loadNews24h();
    } else if (tab === "proof") {
      loadCostProfiles();
      if (state.wfReport) requestAnimationFrame(() => drawEquityChart(state.wfReport.trades || []));
    } else if (tab === "portfolio") {
      loadEngineAndAlerts();
      renderPortfolio();
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  };

  // --- Indicators (for real chart overlays & offline crypto analysis) ---
  const calcEMA = (values, period) => {
    if (!values.length) return [];
    const k = 2 / (period + 1);
    const out = [values[0]];
    for (let i = 1; i < values.length; i++) {
      out.push(values[i] * k + out[i - 1] * (1 - k));
    }
    return out;
  };

  const calcVWAP = (candles) => {
    let pv = 0;
    let vv = 0;
    return candles.map((c) => {
      const typ = (c.h + c.l + c.c) / 3;
      const v = Math.max(0, Number(c.v) || 0);
      pv += typ * v;
      vv += v;
      return vv > 0 ? pv / vv : typ;
    });
  };

  const calcRSI = (closes, period = 14) => {
    if (closes.length < period + 2) return 50;
    let g = 0;
    let l = 0;
    for (let i = closes.length - period; i < closes.length; i++) {
      const d = closes[i] - closes[i - 1];
      if (d >= 0) g += d;
      else l -= d;
    }
    if (g === 0 && l === 0) return 50;
    if (l === 0) return 100;
    const rs = g / l;
    return 100 - 100 / (1 + rs);
  };

  // --- Data fetching (Proxy first, zero CORS; Binance Vision direct fallback for 24/7 crypto) ---
  const yahooRangeForTf = (tf) => {
    if (tf === "5m") return "5d";
    if (tf === "15m") return "1mo";
    if (tf === "1h") return "6mo";
    return "2y";
  };

  const parseYahooBars = (data) => {
    const res = data?.chart?.result?.[0];
    if (!res) return [];
    const ts = res.timestamp || [];
    const q = res.indicators?.quote?.[0] || {};
    const bars = [];
    for (let i = 0; i < ts.length; i++) {
      const o = q.open?.[i];
      const h = q.high?.[i];
      const l = q.low?.[i];
      const c = q.close?.[i];
      const v = q.volume?.[i] ?? 0;
      if ([o, h, l, c].every((x) => x !== null && x !== undefined && Number.isFinite(Number(x)))) {
        bars.push({ t: Number(ts[i]), o: Number(o), h: Number(h), l: Number(l), c: Number(c), v: Number(v) || 0 });
      }
    }
    return bars;
  };

  const parseBinanceBars = (klines) => {
    if (!Array.isArray(klines)) return [];
    return klines.map((k) => ({
      t: Math.floor(Number(k[0]) / 1000),
      o: Number(k[1]),
      h: Number(k[2]),
      l: Number(k[3]),
      c: Number(k[4]),
      v: Number(k[5]) || 0,
    }));
  };

  const loadChartCandles = async (asset, tf) => {
    state.chartLoading = true;
    state.chartError = "";
    renderChartOverlayState();

    let bars = [];
    let mode = "offline";
    let srcLabel = "";
    let errMsg = "";

    const isBinance = asset.source === "binance";
    if (state.backendOnline) {
      try {
        if (isBinance) {
          const r = await apiFetch(`/api/proxy/binance?symbol=${encodeURIComponent(asset.symbol)}&interval=${encodeURIComponent(tf)}&limit=180`);
          bars = parseBinanceBars(r.klines);
          mode = r.status === "delayed" || r.stale ? "delayed" : "live";
          srcLabel = `${r.source || "binance"} via proxy`;
          if (r.error) errMsg = r.error;
        } else {
          const rng = yahooRangeForTf(tf);
          const r = await apiFetch(`/api/proxy/yahoo?symbol=${encodeURIComponent(asset.symbol)}&interval=${encodeURIComponent(tf)}&range=${encodeURIComponent(rng)}`);
          bars = parseYahooBars(r.data);
          mode = r.status === "delayed" || r.stale ? "delayed" : "live";
          srcLabel = `Yahoo via proxy (${rng})`;
          if (r.error) errMsg = r.error;
        }
      } catch (e) {
        errMsg = e.message || "Proxy fetch failed";
      }
    }

    // CORS-safe direct fallback for 24/7 crypto when backend is unreachable
    if (!bars.length && isBinance) {
      try {
        const resp = await fetch(
          `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(asset.symbol)}&interval=${encodeURIComponent(tf)}&limit=180`
        );
        if (!resp.ok) throw new Error(`Binance Vision HTTP ${resp.status}`);
        const kl = await resp.json();
        bars = parseBinanceBars(kl);
        mode = "live";
        srcLabel = "data-api.binance.vision (direct)";
        errMsg = "";
      } catch (e) {
        errMsg = e.message || "Direct crypto feed failed";
      }
    }

    if (!bars.length && !errMsg) {
      errMsg = isBinance
        ? "No candles returned from Binance Vision."
        : "Backend offline — connect your FastAPI server in Settings to fetch Yahoo/NSE charts without CORS errors.";
    }

    state.chartLoading = false;
    state.candles = bars;
    state.chartFeedMode = bars.length ? mode : "offline";
    state.chartSourceLabel = srcLabel;
    state.chartError = errMsg;

    if (bars.length) {
      state.sparklines[asset.id] = bars.slice(-24).map((b) => b.c);
      state.viewCount = Math.min(bars.length, window.innerWidth < 720 ? 48 : 84);
      state.viewStart = Math.max(0, bars.length - state.viewCount);
    }
    state.hoverIdx = -1;

    renderDeskHero();
    renderChartOverlayState();
    drawMainChart();
    const hasMatchingBackend =
      state.backendOnline &&
      state.activeAnalysis?.hive_mind &&
      state.activeAnalysis?.asset?.id === asset.id;
    if (!hasMatchingBackend) {
      renderOfflineHivePreview();
      renderWhySignal();
    }
  };

  const refreshBackendState = async (quiet = false) => {
    const base = backendBase();
    if (!base) {
      state.backendOnline = false;
      state.backendStatus = "offline";
      setPill("globalFeedPill", "globalFeedText", "offline", "Standalone");
      showBanner("Standalone mode — connect your backend in Settings for Yahoo, NSE, 24h News & Walk-Forward.", "info");
      return;
    }

    try {
      const h = await apiFetch("/api/health", { timeoutMs: 8000 });
      state.backendVersion = h.version || "";
      state.backendOnline = true;
      state.backendAuthError = false;
      const st = await apiFetch("/api/state", { timeoutMs: 12000 });
      state.backendPayload = st;
      state.backendStatus = "live";
      setPill("globalFeedPill", "globalFeedText", "live", `API Live`);

      if (st.market_status?.is_holiday) {
        showBanner(st.market_status.banner || "Indian equity markets are closed for a holiday today. Crypto runs 24/7.", "warn");
      } else {
        hideBanner();
      }

      if (CORE_ASSETS.some((c) => c.id === state.activeAsset.id)) {
        const res = await apiFetch(`/api/analyze/${encodeURIComponent(state.activeAsset.id)}`);
        state.activeAnalysis = res;
      }

      renderDeskHero();
      renderJudgeAndHive();
      renderWhySignal();
      renderScanner();
      renderPortfolio();
      if (!quiet && st.active?.hive_mind) {
        loadEngineAndAlerts(st.engine_24h, st.alerts);
      }
      // Pull compact 24h news into dock
      loadNews24h(true);
    } catch (e) {
      if (e.status === 401 || e.status === 403) {
        state.backendOnline = false;
        state.backendAuthError = true;
        setPill("globalFeedPill", "globalFeedText", "offline", "Key Needed");
        showBanner("Backend requires X-API-Key. Open Settings and paste your server access key.", "error");
      } else {
        state.backendOnline = false;
        state.backendStatus = "offline";
        setPill("globalFeedPill", "globalFeedText", "offline", "Offline");
        if (!quiet) {
          showBanner(`Backend unreachable (${e.message}). Crypto runs direct; Yahoo/NSE/News need backend.`, "warn");
        }
      }
    }
  };

  const showBanner = (text, kind = "info") => {
    const el = $("globalBanner");
    if (!el) return;
    el.className = `banner ${kind}`;
    $("globalBannerText").textContent = text;
  };
  const hideBanner = () => $("globalBanner")?.classList.add("hidden");

  // --- Render Desk ---
  const renderTickerStrip = () => {
    const wrap = $("tickerStrip");
    if (!wrap) return;
    wrap.innerHTML = CORE_ASSETS.map(
      (a) =>
        `<button type="button" class="ticker-pill ${a.id === state.activeAsset.id ? "active" : ""}" data-select-asset="${esc(a.id)}">${esc(a.name)}</button>`
    ).join("");
  };

  const renderAssetPicker = () => {
    const wrap = $("assetPickerList");
    if (!wrap) return;
    wrap.innerHTML = CORE_ASSETS.map(
      (a) =>
        `<button type="button" class="picker-item ${a.id === state.activeAsset.id ? "active" : ""}" data-select-asset="${esc(a.id)}">
          <div class="p-name">${esc(a.name)}</div>
          <div class="p-cat">${esc(a.cat)} · ${esc(a.symbol)}</div>
        </button>`
    ).join("");
  };

  const renderDeskHero = () => {
    const a = state.activeAsset;
    $("topAssetLabel").textContent = a.name;
    $("heroSymbol").textContent = `${a.name} · ${a.symbol}`;
    setPill(
      "deskAssetFeedPill",
      "deskAssetFeedText",
      state.chartFeedMode,
      state.chartFeedMode === "live" ? "Live" : state.chartFeedMode === "delayed" ? "Delayed" : "Offline"
    );

    const lastBar = state.candles.length ? state.candles[state.candles.length - 1] : null;
    const prevBar = state.candles.length > 1 ? state.candles[state.candles.length - 2] : null;
    const aaMatches = state.activeAnalysis?.asset?.id === a.id;
    const rawPrice = lastBar ? lastBar.c : aaMatches ? state.activeAnalysis?.last ?? null : null;
    const price = rawPrice !== null && Number(rawPrice) > 0 ? Number(rawPrice) : null;

    $("heroPrice").textContent = price !== null ? `${a.cur}${fmtNum(price, a.dec)}` : "—";

    let chgPct = null;
    if (lastBar && prevBar && prevBar.c > 0) {
      const refBar = state.tf === "1d" ? prevBar : state.candles[0];
      chgPct = ((lastBar.c - refBar.c) / refBar.c) * 100;
    } else if (price !== null && aaMatches && state.activeAnalysis?.change_pct !== undefined) {
      chgPct = Number(state.activeAnalysis.change_pct);
    }

    const deltaEl = $("heroDelta");
    deltaEl.classList.remove("up", "dn", "flat");
    if (chgPct !== null && Number.isFinite(chgPct)) {
      const spanLbl = state.tf === "1d" ? "1d" : state.candles.length ? `${state.candles.length} bars` : "sess";
      deltaEl.textContent = `${chgPct >= 0 ? "+" : ""}${chgPct.toFixed(2)}% (${spanLbl})`;
      deltaEl.classList.add(chgPct > 0.01 ? "up" : chgPct < -0.01 ? "dn" : "flat");
    } else {
      deltaEl.textContent = "—";
      deltaEl.classList.add("flat");
    }

    const ms = state.backendPayload?.market_status;
    if (a.cat === "Crypto") {
      $("heroMarketState").textContent = "Crypto 24/7 session";
    } else if (ms) {
      $("heroMarketState").textContent = ms.is_holiday
        ? `Holiday: ${ms.holiday_name || "Closed"}`
        : ms.india_open
          ? "India NSE Open"
          : "Market Closed";
    } else {
      $("heroMarketState").textContent = `${a.cat} · ${state.tf}`;
    }

    $("heroSourceNote").textContent = state.chartSourceLabel ? `· ${state.chartSourceLabel}` : "";
    $("heroStarBtn").textContent = watchlist.includes(a.id) ? "★ Saved" : "☆ Watch";

    const errBox = $("deskFeedError");
    if (state.chartError) {
      errBox.classList.remove("hidden");
      $("deskFeedErrorText").textContent = state.chartError;
    } else {
      errBox.classList.add("hidden");
    }
  };

  const dirClass = (d) => {
    const u = String(d || "").toUpperCase();
    if (u === "BULLISH" || u === "CE" || u === "BUY CE") return "bull";
    if (u === "BEARISH" || u === "PE" || u === "BUY PE") return "bear";
    if (u === "VETO") return "veto";
    return "neut";
  };

  const renderJudgeAndHive = () => {
    const h = state.activeAnalysis?.hive_mind;
    if (!h) {
      renderOfflineHivePreview();
      return;
    }
    const dec = h.decision || "WAIT";
    const decEl = $("judgeDecision");
    decEl.textContent = dec;
    decEl.className = `judge-signal ${dec.includes("CE") ? "ce" : dec.includes("PE") ? "pe" : "wait"}`;
    $("judgeSub").textContent = h.vetoed
      ? "Blocked by Risk Agent / low data trust"
      : `${h.votes?.length || 4} agents voted · threshold ±${h.decision_threshold ?? 18}`;
    const gr = state.activeAnalysis?.grade || "NO-TRADE";
    const grEl = $("judgeGrade");
    grEl.textContent = gr;
    grEl.className = `dir-chip ${gr === "VETO" ? "veto" : dec.includes("CE") ? "bull" : dec.includes("PE") ? "bear" : "neut"}`;
    $("judgeConviction").textContent = `${Number(h.conviction || 0).toFixed(0)}%`;
    $("judgeTrust").textContent = `${Number(h.composite_trust || 0).toFixed(0)}%`;
    const ns = Number(h.net_score || 0);
    $("judgeNetScore").textContent = `${ns >= 0 ? "+" : ""}${ns.toFixed(1)}`;
    $("judgeWeightSource").textContent = h.weights_used?.source || "baseline";

    const vb = $("judgeVetoBox");
    if (h.vetoed && (h.veto_reasons || []).length) {
      vb.classList.remove("hidden");
      vb.textContent = `VETO: ${h.veto_reasons.join(" · ")}`;
    } else {
      vb.classList.add("hidden");
    }

    const votes = h.votes || [];
    $("hiveGrid").innerHTML = votes
      .map((v) => {
        const dc = dirClass(v.direction);
        const pct = Math.min(100, Math.max(8, Math.round(Math.abs(Number(v.signed_score || 0)))));
        return `<div class="agent-card">
          <div class="agent-top">
            <span class="agent-name">${esc(v.agent)}</span>
            <span class="dir-chip ${dc}">${esc(v.direction)}</span>
          </div>
          <div class="bar-track"><div class="bar-fill ${dc}" style="width:${v.direction === "VETO" ? 100 : pct}%"></div></div>
          <div class="agent-meta mono">
            <span>Trust ${Math.round(Number(v.trust || 0) * 100)}%</span>
            <span>Age ${fmtAge(v.data_age_sec)}</span>
          </div>
          <div class="agent-reason" title="${esc(v.reason)}">${esc(v.reason)}</div>
        </div>`;
      })
      .join("");
    $("hiveFreshLabel").textContent = `Trust ${Number(h.composite_trust || 0).toFixed(0)}%`;
  };

  // Client-side honest preview when backend is unreachable (for Crypto direct or custom stock charts)
  const renderOfflineHivePreview = () => {
    const bars = state.candles;
    if (!bars.length || bars.length < 25) {
      $("judgeDecision").textContent = "WAIT";
      $("judgeDecision").className = "judge-signal wait";
      $("judgeSub").textContent = "Waiting for live candles or backend connection";
      $("judgeGrade").textContent = "OFFLINE";
      $("judgeGrade").className = "dir-chip neut";
      $("judgeConviction").textContent = "0%";
      $("judgeTrust").textContent = "0%";
      $("judgeNetScore").textContent = "0.0";
      $("hiveGrid").innerHTML = ["CHART", "NEWS", "MACRO", "RISK"]
        .map(
          (ag) => `<div class="agent-card">
            <div class="agent-top"><span class="agent-name">${ag}</span><span class="dir-chip neut">OFFLINE</span></div>
            <div class="bar-track"><div class="bar-fill neut" style="width:0%"></div></div>
            <div class="agent-meta mono"><span>Trust 0%</span><span>Age n/a</span></div>
            <div class="agent-reason">Connect backend for full Hive Mind vote.</div>
          </div>`
        )
        .join("");
      return;
    }

    const closes = bars.map((b) => b.c);
    const e9 = calcEMA(closes, 9).at(-1);
    const e21 = calcEMA(closes, 21).at(-1);
    const rsi = calcRSI(closes, 14);
    const score = (e9 > e21 ? 18 : -18) + (rsi > 58 ? 10 : rsi < 42 ? -10 : 0);
    const dir = score >= 12 ? "BULLISH" : score <= -12 ? "BEARISH" : "NEUTRAL";
    const onlineNonCore = state.backendOnline;
    const newsCnt = state.newsItems?.length || 0;
    const idxLive = state.globalIndices?.live_count;
    const idxTot = state.globalIndices?.total || 11;

    $("judgeDecision").textContent = "WAIT";
    $("judgeDecision").className = "judge-signal wait";
    $("judgeSub").textContent = onlineNonCore
      ? "Searched stock chart preview (full 4-agent vote runs on core 10)"
      : "Chart-only preview (News/Macro/Risk require backend)";
    $("judgeGrade").textContent = onlineNonCore ? "PREVIEW" : "PARTIAL";
    $("judgeGrade").className = "dir-chip neut";
    $("judgeConviction").textContent = `${Math.abs(score)}%`;
    $("judgeTrust").textContent = onlineNonCore ? "50%" : "35%";
    $("judgeNetScore").textContent = `${score >= 0 ? "+" : ""}${score}`;
    $("judgeWeightSource").textContent = onlineNonCore ? "chart-preview" : "offline-preview";
    $("judgeVetoBox").classList.add("hidden");

    const cards = [
      { ag: "CHART", d: dir, s: Math.abs(score) * 2, t: "70%", a: "chart", r: `EMA9 ${e9 > e21 ? ">" : "<"} EMA21 · RSI ${rsi.toFixed(1)} (${bars.length} real bars)` },
      onlineNonCore
        ? { ag: "NEWS", d: newsCnt > 0 ? "NEUTRAL" : "WAIT", s: newsCnt > 0 ? 35 : 0, t: newsCnt > 0 ? "60%" : "0%", a: "24h", r: newsCnt > 0 ? `${newsCnt} deduped 24h headlines loaded on News tab.` : "Waiting for RSS headlines." }
        : { ag: "NEWS", d: "OFFLINE", s: 0, t: "0%", a: "n/a", r: "Requires FastAPI backend RSS engine." },
      onlineNonCore
        ? { ag: "MACRO", d: idxLive ? "NEUTRAL" : "WAIT", s: idxLive ? 40 : 0, t: idxLive ? "60%" : "0%", a: "live", r: idxLive ? `${idxLive}/${idxTot} global indices live via backend.` : "Open Markets to poll 11 global indices." }
        : { ag: "MACRO", d: "OFFLINE", s: 0, t: "0%", a: "n/a", r: "Requires FastAPI global-indices proxy." },
      { ag: "RISK", d: "NEUTRAL", s: 30, t: "50%", a: "guard", r: onlineNonCore ? "Searched stocks show WAIT until walk-forward proof is checked." : "Local preview forces WAIT until backend verifies news/macro." },
    ];
    $("hiveGrid").innerHTML = cards
      .map((c) => {
        const dc = dirClass(c.d);
        return `<div class="agent-card">
          <div class="agent-top"><span class="agent-name">${c.ag}</span><span class="dir-chip ${dc}">${c.d}</span></div>
          <div class="bar-track"><div class="bar-fill ${dc}" style="width:${Math.min(100, c.s)}%"></div></div>
          <div class="agent-meta mono"><span>Trust ${c.t}</span><span>${c.a}</span></div>
          <div class="agent-reason">${esc(c.r)}</div>
        </div>`;
      })
      .join("");
  };

  const renderWhySignal = () => {
    const matchesAsset = state.activeAnalysis?.asset?.id === state.activeAsset.id;
    const why = matchesAsset ? state.activeAnalysis?.hive_mind?.why_signal : null;
    const list = $("whyList");
    if (!why) {
      if (state.backendOnline && state.candles.length >= 25) {
        const closes = state.candles.map((b) => b.c);
        const e9 = calcEMA(closes, 9).at(-1);
        const e21 = calcEMA(closes, 21).at(-1);
        const rsi = calcRSI(closes, 14);
        list.innerHTML = `<li><strong>${esc(state.activeAsset.name)}</strong> (${state.candles.length} real bars loaded): EMA9 ${e9 > e21 ? "above" : "below"} EMA21 · RSI ${rsi.toFixed(1)}.</li>
          <li>Full automated 4-agent server scoring runs on the 10 core watchlist instruments; check Stock Fundamentals below for ratios &amp; financials.</li>`;
      } else {
        list.innerHTML = "<li>Connect your backend server to view full Chart, 24h News, Macro &amp; Risk factor breakdowns.</li>";
      }
      return;
    }
    const map = {
      chart: why.chart_factors || [],
      news: why.news_factors || [],
      macro: why.macro_factors || [],
      risk: why.risk_checks || [],
    };
    const items = map[state.whyTab] || [];
    list.innerHTML = items.length ? items.map((x) => `<li>${esc(x)}</li>`).join("") : "<li>No active items.</li>";
  };

  // --- Live Stock Fundamentals (Overview | Fundamentals | Financials) ---
  const lookupFaceValue = (asset) => {
    if (asset?.fv) return String(asset.fv);
    if (!asset?.symbol) return "";
    const symBase = asset.symbol.replace(/\.(NS|BO)$/i, "").toUpperCase();
    const row = state.masterStocks.find((s) => s.sym.toUpperCase() === symBase && s.fv);
    return row ? String(row.fv) : "";
  };

  const loadStockFundamentals = async (asset) => {
    const body = $("fundBody");
    const chip = $("fundVerdictChip");
    if (!body) return;
    if (!asset || asset.cat !== "Stocks") {
      state.fundData = null;
      state.fundLoading = false;
      state.fundError = "";
      chip?.classList.add("hidden");
      setPill("fundFeedPill", "fundFeedText", "offline", "Stock Only");
      body.innerHTML = `<div class="muted" style="font-size:12px;">Fundamentals apply to equities (not indices or crypto). Quick view:</div>
        <div class="pill-group" style="margin-top:8px;">
          <button type="button" class="btn btn-sm btn-teal" data-select-asset="RELIANCE">RELIANCE</button>
          <button type="button" class="btn btn-sm btn-teal" data-select-asset="TCS">TCS</button>
          <button type="button" class="btn btn-sm btn-teal" data-select-asset="NVDA">NVDA</button>
          <button type="button" class="btn btn-sm" data-goto="markets">Search 5,910 →</button>
        </div>`;
      return;
    }

    if (!state.backendOnline) {
      state.fundData = null;
      state.fundLoading = false;
      state.fundError = "Backend offline — connect your FastAPI server in Settings to load live P/E, ROE, Overview & Financials.";
      renderFundamentals();
      return;
    }

    state.fundLoading = true;
    state.fundError = "";
    renderFundamentals();
    try {
      const data = await apiFetch(`/api/proxy/fundamentals?symbol=${encodeURIComponent(asset.symbol)}`, { timeoutMs: 20000 });
      state.fundData = data;
      state.fundError = data.error || "";
    } catch (e) {
      state.fundData = null;
      state.fundError = e.message || "Fundamentals fetch failed";
    } finally {
      state.fundLoading = false;
      renderFundamentals();
    }
  };

  const renderFundamentals = () => {
    const body = $("fundBody");
    const chip = $("fundVerdictChip");
    if (!body) return;
    if (state.fundLoading) {
      chip?.classList.add("hidden");
      setPill("fundFeedPill", "fundFeedText", "delayed", "Loading");
      body.innerHTML = `<div class="skeleton" style="height:16px;width:60%;margin-bottom:8px;"></div><div class="skeleton" style="height:64px;width:100%;"></div>`;
      return;
    }
    const d = state.fundData;
    if (!d) {
      chip?.classList.add("hidden");
      setPill("fundFeedPill", "fundFeedText", "offline", "Offline");
      body.innerHTML = `<div class="${state.fundError ? "warn" : "muted"}" style="font-size:12px;">${esc(state.fundError || "No fundamental data loaded yet.")}</div>`;
      return;
    }
    setPill("fundFeedPill", "fundFeedText", d.status === "delayed" ? "delayed" : "live", d.cached ? "Cached" : "Live");
    const cl = d.checklist || {};
    if (chip && cl.verdict) {
      chip.classList.remove("hidden", "bull", "bear", "neut");
      chip.textContent = cl.verdict;
      chip.classList.add(cl.verdict.includes("STRONG") ? "bull" : cl.verdict.includes("WEAK") ? "bear" : "neut");
    }

    const ov = d.overview || {};
    const f = d.fundamentals || {};
    const fin = d.financials || {};
    const fv = (lookupFaceValue(state.activeAsset) || String(f.face_value || "").replace(/^₹/, "")).trim();
    const val = (x) => (x !== null && x !== undefined && x !== "" ? String(x) : "—");

    if (state.fundTab === "overview") {
      const tiles = [
        { k: ov.market_cap_label || "Market Cap", v: val(ov.market_cap) },
        { k: "52W Range", v: ov.week52_low && ov.week52_high ? `${ov.week52_low} – ${ov.week52_high}` : "—" },
        { k: "Face Value", v: fv ? `₹${fv}` : "—" },
        { k: "Beta", v: val(ov.beta) },
        { k: "Analyst Consensus", v: val(ov.analyst_rec), s: ov.analyst_count ? `${ov.analyst_count} analysts` : "" },
        { k: "Mean Target", v: ov.analyst_target ? `${ov.currency === "INR" ? "₹" : ov.currency === "USD" ? "$" : ""}${ov.analyst_target}` : "—", s: "not guaranteed" },
      ];
      const checksHtml = (cl.items || [])
        .map((it) => {
          const cls = it.state === "PASS" ? "bull" : it.state === "FAIL" ? "bear" : "neut";
          return `<div class="fund-check-row">
            <div><strong>${esc(it.label)}</strong> <span class="muted">· ${esc(it.note)}</span></div>
            <span class="dir-chip ${cls}">${esc(it.state)}</span>
          </div>`;
        })
        .join("");
      body.innerHTML = `<div style="margin-bottom:8px;">
          <strong style="font-size:14px;">${esc(ov.name || d.symbol)}</strong>
          <div class="dim" style="font-size:11px;">${esc(ov.sector)} · ${esc(ov.industry)}${ov.employees ? ` · ${Number(ov.employees).toLocaleString()} staff` : ""}</div>
        </div>
        <div class="kpi-grid">${tiles.map((t) => `<div class="kpi-card"><div class="k">${esc(t.k)}</div><div class="v mono" style="font-size:13px;">${esc(t.v)}</div>${t.s ? `<div class="s">${esc(t.s)}</div>` : ""}</div>`).join("")}</div>
        ${ov.summary ? `<p class="fund-summary">${esc(ov.summary)}</p>` : ""}
        <div class="fund-checks">${checksHtml}</div>
        <div class="honesty-note" style="margin-top:10px;">${esc(cl.note || d.disclaimer || "")}</div>`;
    } else if (state.fundTab === "fundamentals") {
      const ratios = [
        { k: "P/E (Trailing)", v: val(f.pe_trailing) },
        { k: "P/E (Forward)", v: val(f.pe_forward) },
        { k: "P/B Ratio", v: val(f.pb_ratio) },
        { k: "PEG Ratio", v: val(f.peg_ratio) },
        { k: "ROE", v: val(f.roe) },
        { k: "ROA", v: val(f.roa) },
        { k: "EPS (TTM)", v: val(f.eps_trailing) },
        { k: "Book Value", v: val(f.book_value) },
        { k: "Face Value", v: fv ? `₹${fv}` : "—" },
        { k: "Div Yield", v: val(f.div_yield) },
        { k: "Debt / Equity", v: val(f.debt_to_equity) },
        { k: "Current Ratio", v: val(f.current_ratio) },
        { k: "Profit Margin", v: val(f.profit_margin) },
        { k: "Op Margin", v: val(f.operating_margin) },
        { k: "Rev Growth", v: val(f.revenue_growth) },
        { k: "Earn Growth", v: val(f.earnings_growth) },
        { k: "Free Cash Flow", v: val(f.free_cashflow) },
        { k: "Total Cash", v: val(f.total_cash) },
        { k: "Total Debt", v: val(f.total_debt) },
      ];
      body.innerHTML = `<div class="kpi-grid">${ratios.map((r) => `<div class="kpi-card"><div class="k">${esc(r.k)}</div><div class="v mono" style="font-size:14px;">${esc(r.v)}</div></div>`).join("")}</div>
        <div class="dim" style="margin-top:8px;font-size:11px;">Source: ${esc(d.source || "Yahoo Finance")} · ${esc(d.disclaimer || "")}</div>`;
    } else {
      const mkTable = (rows, emptyTxt) =>
        rows && rows.length
          ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Period</th><th>Revenue</th><th>Net Profit</th><th>Margin</th></tr></thead><tbody>${rows
              .map((r) => `<tr><td class="mono">${esc(r.period)}</td><td class="mono">${esc(val(r.revenue))}</td><td class="mono">${esc(val(r.profit))}</td><td class="mono">${esc(val(r.margin))}</td></tr>`)
              .join("")}</tbody></table></div>`
          : `<div class="muted" style="font-size:12px;">${emptyTxt}</div>`;
      body.innerHTML = `<div class="card-title" style="margin-bottom:6px;">Yearly Financials</div>${mkTable(fin.yearly, "No yearly statements returned.")}
        <div class="card-title" style="margin:12px 0 6px;">Quarterly Financials</div>${mkTable(fin.quarterly, "No quarterly statements returned.")}
        <div class="dim" style="margin-top:8px;font-size:11px;">Source: ${esc(d.source || "Yahoo Finance")} · Always cross-check official NSE/BSE filings.</div>`;
    }
  };

  // --- Candlestick + Volume Canvas Chart ---
  const renderChartOverlayState = () => {
    const st = $("chartState");
    if (state.chartLoading) {
      st.classList.remove("hidden");
      $("chartStateMsg").textContent = `Loading real ${state.activeAsset.name} (${state.tf}) candles…`;
    } else if (!state.candles.length) {
      st.classList.remove("hidden");
      $("chartStateMsg").textContent = state.chartError || "No real candle data available.";
    } else {
      st.classList.add("hidden");
    }
  };

  const drawMainChart = () => {
    const canvas = $("mainChart");
    const wrap = $("chartWrap");
    if (!canvas || !wrap) return;
    const rect = wrap.getBoundingClientRect();
    if (rect.width < 40 || rect.height < 40) return;

    const dpr = Math.min(2.5, window.devicePixelRatio || 1);
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const W = rect.width;
    const H = rect.height;
    const bg = cssVar("--bg");
    const gridCol = cssVar("--chart-grid");
    const textDim = cssVar("--text-dim");
    const textCol = cssVar("--text");
    const green = cssVar("--green");
    const red = cssVar("--red");
    const volUp = cssVar("--chart-vol-up");
    const volDn = cssVar("--chart-vol-dn");
    const ema9Col = cssVar("--chart-ema9");
    const ema21Col = cssVar("--chart-ema21");
    const vwapCol = cssVar("--chart-vwap");
    const teal = cssVar("--teal");

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    const bars = state.candles;
    if (!bars.length) return;

    const count = Math.max(12, Math.min(bars.length, state.viewCount));
    const start = Math.max(0, Math.min(bars.length - count, Math.round(state.viewStart)));
    state.viewStart = start;
    state.viewCount = count;
    const slice = bars.slice(start, start + count);

    const allCloses = bars.map((b) => b.c);
    const ema9All = overlays.ema9 ? calcEMA(allCloses, 9) : null;
    const ema21All = overlays.ema21 ? calcEMA(allCloses, 21) : null;
    const vwapAll = overlays.vwap ? calcVWAP(bars) : null;

    let minP = Infinity;
    let maxP = -Infinity;
    let maxV = 0;
    for (let i = 0; i < slice.length; i++) {
      const b = slice[i];
      if (b.l < minP) minP = b.l;
      if (b.h > maxP) maxP = b.h;
      if (b.v > maxV) maxV = b.v;
    }
    const padP = (maxP - minP || Math.abs(maxP) * 0.01 || 1) * 0.1;
    minP -= padP;
    maxP += padP;

    const padL = 8;
    const padR = 66;
    const padT = 26;
    const padB = 24;
    const plotW = Math.max(10, W - padL - padR);
    const plotH = Math.max(20, H - padT - padB);
    const priceH = plotH * 0.78;
    const volTop = padT + priceH + 8;
    const volH = Math.max(14, plotH * 0.22 - 8);

    const xFor = (i) => padL + ((i + 0.5) / slice.length) * plotW;
    const yFor = (p) => padT + (1 - (p - minP) / (maxP - minP || 1)) * priceH;

    // Horizontal grid & Y labels
    ctx.font = "10px ui-monospace, Menlo, monospace";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    for (let g = 0; g <= 4; g++) {
      const p = minP + (g / 4) * (maxP - minP);
      const y = yFor(p);
      ctx.strokeStyle = gridCol;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(W - padR, y);
      ctx.stroke();
      ctx.fillStyle = textDim;
      ctx.fillText(fmtNum(p, state.activeAsset.dec), W - padR + 5, y);
    }

    // X time ticks (align first tick left and last tick right to avoid clipping)
    ctx.textBaseline = "top";
    const tickStep = Math.max(1, Math.floor(slice.length / 5));
    for (let i = 0; i < slice.length; i += tickStep) {
      const x = xFor(i);
      if (i === 0) {
        ctx.textAlign = "left";
        ctx.fillStyle = textDim;
        ctx.fillText(fmtTimeShort(slice[i].t, state.tf), padL, H - padB + 6);
      } else if (i + tickStep >= slice.length && x > W - padR - 36) {
        continue;
      } else {
        ctx.textAlign = "center";
        ctx.fillStyle = textDim;
        ctx.fillText(fmtTimeShort(slice[i].t, state.tf), x, H - padB + 6);
      }
    }

    // Volume bars + Candlesticks
    const candleW = Math.max(2, Math.min(12, (plotW / slice.length) * 0.66));
    for (let i = 0; i < slice.length; i++) {
      const b = slice[i];
      const x = xFor(i);
      const isUp = b.c >= b.o;

      if (maxV > 0 && b.v > 0) {
        const vh = (b.v / maxV) * volH;
        ctx.fillStyle = isUp ? volUp : volDn;
        ctx.fillRect(x - candleW / 2, volTop + volH - vh, candleW, vh);
      }

      ctx.strokeStyle = isUp ? green : red;
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      ctx.moveTo(x, yFor(b.h));
      ctx.lineTo(x, yFor(b.l));
      ctx.stroke();

      const yO = yFor(b.o);
      const yC = yFor(b.c);
      const top = Math.min(yO, yC);
      const bh = Math.max(1.5, Math.abs(yC - yO));
      ctx.fillStyle = isUp ? green : red;
      ctx.fillRect(x - candleW / 2, top, candleW, bh);
    }

    // Overlays helper
    const drawLine = (arr, color) => {
      if (!arr) return;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      for (let i = 0; i < slice.length; i++) {
        const v = arr[start + i];
        const x = xFor(i);
        const y = Math.max(padT, Math.min(padT + priceH, yFor(v)));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
    };
    drawLine(ema9All, ema9Col);
    drawLine(ema21All, ema21Col);
    drawLine(vwapAll, vwapCol);

    // Last price dashed line + badge
    const lastB = bars[bars.length - 1];
    const lastY = Math.max(padT, Math.min(padT + priceH, yFor(lastB.c)));
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = teal;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padL, lastY);
    ctx.lineTo(W - padR, lastY);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = teal;
    ctx.fillRect(W - padR + 2, lastY - 9, padR - 4, 18);
    ctx.fillStyle = bg;
    ctx.font = "bold 10px ui-monospace, Menlo, monospace";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(fmtNum(lastB.c, state.activeAsset.dec), W - padR + 5, lastY);

    // Crosshair + OHLCV tooltip
    const tt = $("chartTooltip");
    if (state.hoverIdx >= 0 && state.hoverIdx < slice.length) {
      const i = state.hoverIdx;
      const b = slice[i];
      const hx = xFor(i);
      const hy = yFor(b.c);
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = textCol;
      ctx.globalAlpha = 0.35;
      ctx.beginPath();
      ctx.moveTo(hx, padT);
      ctx.lineTo(hx, H - padB);
      ctx.moveTo(padL, hy);
      ctx.lineTo(W - padR, hy);
      ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.setLineDash([]);
      tt.classList.remove("hidden");
      tt.textContent = `${fmtTimeShort(b.t, state.tf)}  O ${fmtNum(b.o, state.activeAsset.dec)}  H ${fmtNum(b.h, state.activeAsset.dec)}  L ${fmtNum(b.l, state.activeAsset.dec)}  C ${fmtNum(b.c, state.activeAsset.dec)}  V ${Math.round(b.v).toLocaleString()}`;
    } else {
      tt.classList.add("hidden");
    }

    $("chartBarCount").textContent = `${slice.length}/${bars.length} bars`;
    $("chartLastTs").textContent = `Last: ${fmtTimeShort(lastB.t, state.tf)}`;
  };

  // Pointer/pinch/wheel events on chart
  const initChartInteractions = () => {
    const wrap = $("chartWrap");
    if (!wrap) return;

    const indexFromClientX = (clientX) => {
      const rect = wrap.getBoundingClientRect();
      const plotW = Math.max(10, rect.width - 8 - 66);
      const rel = (clientX - rect.left - 8) / plotW;
      const idx = Math.floor(rel * state.viewCount);
      return Math.max(0, Math.min(state.viewCount - 1, idx));
    };

    wrap.addEventListener("pointerdown", (e) => {
      wrap.setPointerCapture?.(e.pointerId);
      state.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (state.pointers.size === 1) {
        state.dragging = true;
        state.dragStartX = e.clientX;
        state.dragStartView = state.viewStart;
        state.hoverIdx = indexFromClientX(e.clientX);
        drawMainChart();
      } else if (state.pointers.size === 2) {
        state.dragging = false;
        const pts = Array.from(state.pointers.values());
        state.pinchDist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
        state.pinchCount = state.viewCount;
      }
    });

    wrap.addEventListener("pointermove", (e) => {
      if (state.pointers.has(e.pointerId)) {
        state.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      }
      if (state.pointers.size === 2 && state.pinchDist > 10) {
        const pts = Array.from(state.pointers.values());
        const d = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
        const factor = state.pinchDist / Math.max(10, d);
        const oldEnd = state.viewStart + state.viewCount;
        state.viewCount = Math.max(12, Math.min(state.candles.length || 60, Math.round(state.pinchCount * factor)));
        state.viewStart = Math.max(0, oldEnd - state.viewCount);
        drawMainChart();
        return;
      }
      if (state.dragging && state.candles.length) {
        const rect = wrap.getBoundingClientRect();
        const plotW = Math.max(20, rect.width - 74);
        const dx = e.clientX - state.dragStartX;
        const shiftBars = (dx / plotW) * state.viewCount;
        state.viewStart = Math.max(0, Math.min(state.candles.length - state.viewCount, state.dragStartView - shiftBars));
      }
      if (state.candles.length) {
        state.hoverIdx = indexFromClientX(e.clientX);
        drawMainChart();
      }
    });

    const endPtr = (e) => {
      state.pointers.delete(e.pointerId);
      if (state.pointers.size < 2) state.pinchDist = 0;
      if (state.pointers.size === 0) state.dragging = false;
    };
    wrap.addEventListener("pointerup", endPtr);
    wrap.addEventListener("pointercancel", endPtr);
    wrap.addEventListener("pointerleave", () => {
      if (!state.dragging) {
        state.hoverIdx = -1;
        drawMainChart();
      }
    });

    wrap.addEventListener(
      "wheel",
      (e) => {
        if (!state.candles.length) return;
        e.preventDefault();
        const zoomIn = e.deltaY < 0;
        const oldEnd = state.viewStart + state.viewCount;
        state.viewCount = Math.max(
          12,
          Math.min(state.candles.length, Math.round(state.viewCount * (zoomIn ? 0.82 : 1.22)))
        );
        state.viewStart = Math.max(0, oldEnd - state.viewCount);
        drawMainChart();
      },
      { passive: false }
    );

    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(() => {
        if (state.tab === "desk") drawMainChart();
        if (state.tab === "proof" && state.wfReport) drawEquityChart(state.wfReport.trades || []);
      }).observe(wrap);
    }
  };

  // --- Markets: Global Indices, Sparkline Scanner, 5,900+ Stock Search, IPOs ---
  const loadGlobalIndices = async () => {
    const grid = $("globalIndicesGrid");
    if (!state.backendOnline) {
      setPill("globalIdxPill", "globalIdxText", "offline", "Backend Off");
      grid.innerHTML = `<div class="muted" style="grid-column:1/-1;font-size:12px;">Connect your backend server in Settings to fetch 11 live global indices without browser CORS errors.</div>`;
      return;
    }
    try {
      const data = await apiFetch("/api/proxy/global-indices");
      state.globalIndices = data;
      setPill("globalIdxPill", "globalIdxText", data.status || "delayed", `${data.live_count || 0}/${data.total || 0} Live`);
      grid.innerHTML = (data.indices || [])
        .map((x) => {
          const chg = x.chg_pct;
          const cls = chg > 0 ? "pos" : chg < 0 ? "neg" : "muted";
          return `<div class="idx-tile">
            <div class="name">${esc(x.name || x.symbol)}</div>
            <div class="val mono">${x.price !== null ? fmtNum(x.price, 2) : "—"}</div>
            <div class="${cls} mono" style="font-size:11px;font-weight:700;">${chg !== null && chg !== undefined ? `${chg >= 0 ? "+" : ""}${Number(chg).toFixed(2)}%` : esc(x.error || "offline")}</div>
          </div>`;
        })
        .join("");
    } catch (e) {
      setPill("globalIdxPill", "globalIdxText", "offline", "Error");
      grid.innerHTML = `<div class="neg" style="grid-column:1/-1;font-size:12px;">${esc(e.message)}</div>`;
    }
  };

  const sparkSvg = (vals) => {
    if (!vals || vals.length < 3) return `<span class="dim" style="font-size:10px;">—</span>`;
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const span = max - min || 1;
    const pts = vals
      .map((v, i) => `${((i / (vals.length - 1)) * 74 + 2).toFixed(1)},${(20 - ((v - min) / span) * 16 + 2).toFixed(1)}`)
      .join(" ");
    const col = vals[vals.length - 1] >= vals[0] ? cssVar("--green") : cssVar("--red-text");
    return `<svg class="spark-svg" viewBox="0 0 78 24" aria-hidden="true"><polyline fill="none" stroke="${col}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" points="${pts}"/></svg>`;
  };

  const renderScanner = () => {
    const body = $("scannerBody");
    if (!body) return;
    const rows = state.backendPayload?.scanner || CORE_ASSETS.map((a) => ({
      id: a.id, name: a.name, cur: a.cur, dec: a.dec, last: null, change_pct: null, hive_decision: "WAIT", composite_trust: 0, feed_mode: "offline",
    }));
    $("scannerCount").textContent = `${rows.length} instruments`;
    body.innerHTML = rows
      .map((r) => {
        const chg = r.change_pct;
        const dc = dirClass(r.hive_decision);
        const fc = r.feed_mode === "live" ? "pos" : r.feed_mode === "delayed" ? "warn" : "neg";
        return `<tr class="clickable" data-select-asset="${esc(r.id)}">
          <td><strong>${esc(r.name)}</strong></td>
          <td class="mono">${r.last !== null && Number(r.last) > 0 ? `${esc(r.cur)}${fmtNum(r.last, r.dec)}` : "—"}</td>
          <td class="mono ${Number(r.last) > 0 && chg > 0 ? "pos" : Number(r.last) > 0 && chg < 0 ? "neg" : "muted"}">${Number(r.last) > 0 && chg !== null ? `${chg >= 0 ? "+" : ""}${Number(chg).toFixed(2)}%` : "—"}</td>
          <td>${sparkSvg(state.sparklines[r.id])}</td>
          <td><span class="dir-chip ${dc}">${esc(r.hive_decision || "WAIT")}</span></td>
          <td class="mono">${Math.round(Number(r.composite_trust || 0))}%</td>
          <td class="${fc}" style="font-size:11px;font-weight:700;text-transform:uppercase;">${esc(r.feed_mode || "offline")}</td>
        </tr>`;
      })
      .join("");
  };

  const buildMasterStocks = () => {
    const nse = Array.isArray(window.NSE_MASTER)
      ? window.NSE_MASTER.map((r) => ({ sym: r[0], name: r[1], fv: r[2] || "", exch: "NSE", yahoo: `${r[0]}.NS`, code: r[4] || "" }))
      : [];
    const bse = Array.isArray(window.BSE_MASTER)
      ? window.BSE_MASTER.map((r) => ({ sym: r[0], name: r[1], fv: r[2] && r[2] !== "—" ? r[2] : "", exch: "BSE", yahoo: `${r[0]}.BO`, code: r[4] || "" }))
      : [];
    state.masterStocks = [...nse, ...bse];
    $("masterStockCount").textContent = `${state.masterStocks.length.toLocaleString()} stocks`;
  };

  const renderStockSearch = (qRaw) => {
    const wrap = $("stockSearchResults");
    if (!wrap) return;
    const q = (qRaw || "").trim().toUpperCase();
    if (!state.masterStocks.length) {
      wrap.innerHTML = `<div class="muted" style="font-size:12px;">Stock master lists not loaded.</div>`;
      return;
    }
    const matches = q
      ? state.masterStocks.filter(
          (s) => s.sym.toUpperCase().includes(q) || s.name.toUpperCase().includes(q) || String(s.code).includes(q)
        ).slice(0, 24)
      : state.masterStocks.filter((s) => ["TCS", "RELIANCE", "HDFCBANK", "INFY", "ICICIBANK", "SBIN"].includes(s.sym)).slice(0, 12);

    if (!matches.length) {
      wrap.innerHTML = `<div class="muted" style="font-size:12px;">No stock matched "${esc(qRaw)}".</div>`;
      return;
    }
    wrap.innerHTML = matches
      .map(
        (s) => `<div class="stock-row">
          <div class="meta">
            <div class="sym">${esc(s.sym)} <span class="dim" style="font-size:10px;font-weight:600;">${esc(s.exch)}</span></div>
            <div class="nm">${esc(s.name)}</div>
          </div>
          <div class="pill-group" style="flex-shrink:0;">
            <button type="button" class="btn btn-sm" data-open-fund="${esc(s.yahoo)}" data-stock-sym="${esc(s.sym)}" data-stock-fv="${esc(s.fv)}" data-stock-exch="${esc(s.exch)}">Info</button>
            <button type="button" class="btn btn-sm btn-teal" data-open-stock="${esc(s.yahoo)}" data-stock-sym="${esc(s.sym)}" data-stock-fv="${esc(s.fv)}" data-stock-exch="${esc(s.exch)}">Chart</button>
          </div>
        </div>`
      )
      .join("");
  };

  const ipoCardHtml = (p) => {
    const stage = String(p.stage || p.status || "INFO").toUpperCase();
    const stCls = stage === "OPEN" ? "bull" : stage.includes("LISTED") ? "neut" : "neut";
    return `<article class="ipo-card">
      <div class="ipo-card-head">
        <div>
          <div class="ipo-card-name">${esc(p.name || p.company)}</div>
          <div class="dim" style="font-size:11px;">${esc(p.sector || "")} · ${esc(p.board || "Mainboard")}</div>
        </div>
        <span class="dir-chip ${stCls}">${esc(stage)}</span>
      </div>
      <div class="ipo-card-gmp">GMP: ${esc(p.gmp || "Not reported")} <span class="dim" style="font-weight:500;font-size:10px;">(${esc(p.gmp_note || "Unofficial")})</span></div>
      <div class="ipo-kv">
        <div><span>Price Band</span><strong class="mono">${esc(p.price_band || "Check RHP")}</strong></div>
        <div><span>Lot / Min</span><strong class="mono">${esc(p.lot_size || "Check RHP")}</strong></div>
        <div><span>Bidding Dates</span><strong>${esc(p.dates || "—")}</strong></div>
        <div><span>Listing Date</span><strong>${esc(p.listing_date || "—")}</strong></div>
        <div><span>Issue Size</span><strong>${esc(p.issue_size || "Check RHP")}</strong></div>
        <div><span>Subscription</span><strong>${esc(p.subscription || "—")}</strong></div>
        <div><span>P/E · ROE · FV</span><strong class="mono">${esc(p.pe || "—")} · ${esc(p.roe || "—")} · ${esc(p.face_value || "—")}</strong></div>
        <div><span>Financials</span><strong>${esc(p.financials || "Check RHP")}</strong></div>
      </div>
      <div class="ipo-detail-list">
        <div><strong>What it makes:</strong> ${esc(p.makes || "Verify in official RHP.")}</div>
        <div><strong>Who it sells to:</strong> ${esc(p.sells_to || "Verify customer mix in RHP.")}</div>
        <div><strong>Competitors:</strong> ${esc(p.competitors || "Verify peers in RHP.")}</div>
        <div><strong>Future &amp; risks:</strong> ${esc(p.future_outlook || "Read RHP risk factors carefully.")}</div>
      </div>
    </article>`;
  };

  const renderIpos = () => {
    const el = $("ipoList");
    if (!el) return;
    if (state.ipoSnapshot) $("ipoSnapshotLbl").textContent = `Snapshot: ${state.ipoSnapshot}`;
    if (state.ipoDisclaimer) $("ipoDisclaimer").textContent = state.ipoDisclaimer;

    const f = state.ipoFilter || "ALL";
    const list = (state.ipoData || []).filter((p) => {
      const st = String(p.stage || "").toUpperCase();
      if (f === "ALL") return true;
      if (f === "OPEN") return st === "OPEN" || st === "UPCOMING";
      if (f === "LISTING") return st.includes("LISTING") || st === "CLOSED";
      if (f === "LISTED") return st === "LISTED";
      return true;
    });
    el.innerHTML = list.length
      ? list.map(ipoCardHtml).join("")
      : `<div class="muted" style="font-size:12px;">No IPOs match filter "${esc(f)}".</div>`;

    const nw = $("ipoNewsWrap");
    const nl = $("ipoNewsList");
    if (nw && nl) {
      if (state.ipoNews && state.ipoNews.length) {
        nw.classList.remove("hidden");
        nl.innerHTML = state.ipoNews
          .map(
            (n) => `<div class="news-item">
              <div class="headline" style="font-size:12px;">${n.link && /^https?:\/\//i.test(n.link) ? `<a href="${esc(n.link)}" target="_blank" rel="noopener noreferrer" style="color:inherit;">${esc(n.title)}</a>` : esc(n.title)}</div>
              <div class="news-meta"><span>${esc(n.pub_date || "")}</span></div>
            </div>`
          )
          .join("");
      } else {
        nw.classList.add("hidden");
      }
    }
  };

  const loadIpos = async () => {
    const el = $("ipoList");
    if (!el) return;
    if (!state.backendOnline) {
      el.innerHTML = `<span class="warn">Backend offline — connect FastAPI server in Settings to load /api/ipos.</span>`;
      return;
    }
    el.textContent = "Loading verified IPO research…";
    try {
      const data = await apiFetch("/api/ipos", { timeoutMs: 15000 });
      state.ipoData = data.ipos || [];
      state.ipoNews = data.news || [];
      state.ipoSnapshot = data.snapshot_date || "";
      state.ipoDisclaimer = data.gmp_disclaimer || "";
      renderIpos();
    } catch (e) {
      el.innerHTML = `<span class="neg">${esc(e.message)}</span>`;
    }
  };

  const analyzeCustomIpo = async () => {
    const inp = $("ipoSearchInput");
    const out = $("ipoAnalyzeResult");
    const name = (inp?.value || "").trim();
    if (!name) {
      toast("Enter an IPO name first (e.g. Transline, Oswal, Indo-MIM).");
      return;
    }
    if (!state.backendOnline) {
      out.classList.remove("hidden");
      out.innerHTML = `<div class="banner warn" style="margin:0;"><span>Connect your backend server in Settings to research custom IPOs.</span></div>`;
      return;
    }
    out.classList.remove("hidden");
    out.innerHTML = `<div class="muted" style="font-size:12px;">Researching "${esc(name)}"…</div>`;
    $("ipoAnalyzeBtn").disabled = true;
    try {
      const r = await apiFetch("/api/ipo/analyze", {
        method: "POST",
        body: JSON.stringify({ name }),
        timeoutMs: 25000,
      });
      const matchedHtml = r.matched_ipo ? ipoCardHtml(r.matched_ipo) : "";
      const newsHtml = (r.news || []).length
        ? `<div class="news-list" style="margin-top:8px;">${r.news
            .map(
              (n) => `<div class="news-item">
                <div class="headline" style="font-size:12px;">${n.link && /^https?:\/\//i.test(n.link) ? `<a href="${esc(n.link)}" target="_blank" rel="noopener noreferrer" style="color:inherit;">${esc(n.title)}</a>` : esc(n.title)}</div>
                <div class="news-meta"><span>${esc(n.pub_date || "")}</span></div>
              </div>`
            )
            .join("")}</div>`
        : "";
      const chkHtml = (r.checklist || []).length
        ? `<ul class="why-list" style="margin-top:6px;">${r.checklist.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`
        : "";
      out.innerHTML = `<div class="card" style="background:var(--surface-2);padding:12px;">
        <div class="card-head" style="margin-bottom:6px;">
          <span class="card-title">Research: ${esc(r.name)}</span>
          <span class="dim" style="font-size:10px;">${esc(r.source || "")}</span>
        </div>
        <div style="font-size:12px;color:var(--text-muted);white-space:pre-wrap;">${esc(r.summary || "")}</div>
        ${matchedHtml ? `<div style="margin-top:8px;">${matchedHtml}</div>` : ""}
        ${newsHtml}
        ${chkHtml}
      </div>`;
    } catch (e) {
      out.innerHTML = `<div class="banner error" style="margin:0;"><span>${esc(e.message)}</span></div>`;
    } finally {
      $("ipoAnalyzeBtn").disabled = false;
    }
  };

  // --- News 24h ---
  const loadNews24h = async (compactOnly = false) => {
    if (!state.backendOnline) {
      setPill("newsFeedPill", "newsFeedText", "offline", "Offline");
      $("deskNewsList").innerHTML = `<div class="muted" style="font-size:12px;">Connect backend for deduped 24h RSS news.</div>`;
      if (!compactOnly) {
        $("newsErrorBox").classList.remove("hidden");
        $("newsErrorBox").textContent = "Backend unreachable — browser CORS blocks direct RSS feeds. Connect FastAPI server in Settings.";
        $("fullNewsList").innerHTML = "";
      }
      return;
    }
    try {
      const r = await apiFetch("/api/news/24h");
      state.newsItems = r.items || [];
      state.newsLiveOk = !!r.live_rss_ok;
      state.newsError = r.last_error || "";
      setPill("newsFeedPill", "newsFeedText", state.newsLiveOk ? "live" : "delayed", state.newsLiveOk ? `${r.count} items` : "Partial/Stale");

      $("deskNewsList").innerHTML = state.newsItems.length
        ? state.newsItems
            .slice(0, 4)
            .map((it) => newsItemHtml(it, true))
            .join("")
        : `<div class="muted" style="font-size:12px;">No headlines in last 24h.</div>`;

      if (!compactOnly) renderFullNews();
    } catch (e) {
      setPill("newsFeedPill", "newsFeedText", "offline", "Error");
      if (!compactOnly) {
        $("newsErrorBox").classList.remove("hidden");
        $("newsErrorBox").textContent = e.message;
      }
    }
  };

  const newsItemHtml = (it, compact = false) => {
    const dir = String(it.direction || "NEUTRAL").toUpperCase();
    const dc = dirClass(dir);
    const ev = (it.event_flags || []).length ? `<span class="dir-chip veto">${esc(it.event_flags[0])}</span>` : "";
    const age = it.age_minutes !== undefined ? `${Math.round(it.age_minutes)}m` : "";
    const w = it.decay_weight !== undefined ? `w=${Number(it.decay_weight).toFixed(2)}` : "";
    const title = esc(it.title || it.text || "");
    const linked = it.link && /^https?:\/\//i.test(it.link)
      ? `<a href="${esc(it.link)}" target="_blank" rel="noopener noreferrer" style="color:inherit;">${title}</a>`
      : title;
    return `<div class="news-item">
      <div class="headline" style="${compact ? "font-size:12px;" : ""}">${linked}</div>
      <div class="news-meta">
        <span class="dir-chip ${dc}">${esc(dir)}</span>
        ${ev}
        <span class="mono">${esc(age)}</span>
        <span class="mono">${esc(w)}</span>
        <span>${esc(it.source || "")}</span>
        ${!compact && (it.tags || []).length ? `<span>· ${esc(it.tags.slice(0, 3).join(", "))}</span>` : ""}
      </div>
    </div>`;
  };

  const renderFullNews = () => {
    const eb = $("newsErrorBox");
    if (state.newsError) {
      eb.classList.remove("hidden");
      eb.textContent = state.newsError;
    } else {
      eb.classList.add("hidden");
    }
    const f = state.newsFilter;
    const filtered = state.newsItems.filter((it) => {
      if (f === "ALL") return true;
      if (f === "BULLISH" || f === "BEARISH") return String(it.direction || "").toUpperCase() === f;
      if (f === "EVENT") return (it.event_flags || []).length > 0;
      const tags = (it.tags || []).map((t) => String(t).toUpperCase());
      return tags.includes(f) || String(it.region || "").toUpperCase() === f;
    });
    $("fullNewsList").innerHTML = filtered.length
      ? filtered.map((it) => newsItemHtml(it, false)).join("")
      : `<div class="muted" style="font-size:12px;">No headlines match filter "${esc(f)}".</div>`;
  };

  // --- Walk-Forward Proof ---
  const loadCostProfiles = async () => {
    const grid = $("costProfilesGrid");
    if (!state.backendOnline) {
      grid.innerHTML = `<div class="muted" style="grid-column:1/-1;font-size:12px;">Connect backend to load fee &amp; slippage schedules.</div>`;
      return;
    }
    try {
      const r = await apiFetch("/api/trading/costs");
      state.costProfiles = r.profiles || {};
      grid.innerHTML = Object.values(state.costProfiles)
        .map(
          (p) => `<div class="kpi-card">
            <div class="k">${esc(p.name)}</div>
            <div class="v mono" style="font-size:14px;">${esc(p.slippage_bps ?? 0)} bps slip</div>
            <div class="s">${esc(p.note || "")}</div>
          </div>`
        )
        .join("");
    } catch (e) {
      grid.innerHTML = `<div class="neg" style="grid-column:1/-1;font-size:12px;">${esc(e.message)}</div>`;
    }
  };

  const runWalkForward = async (overrideAssetId, overrideIv) => {
    if (!state.backendOnline) {
      toast("Connect your backend in Settings to run real walk-forward backtests.");
      $("wfErrorBox").classList.remove("hidden");
      $("wfErrorBox").textContent = "Backend offline — walk-forward backtests run on the FastAPI server using deep historical candles.";
      return;
    }
    const aid = overrideAssetId || $("wfAsset").value;
    const iv = overrideIv || $("wfInterval").value;
    const horizon = $("wfHorizon").value;
    const sl = $("wfSl").value;
    const rr = $("wfRr").value;

    $("wfErrorBox").classList.add("hidden");
    $("runWfBtn").disabled = true;
    $("runWfBtn").textContent = "Running…";
    $("wfVerdictBadge").textContent = "RUNNING";
    $("deskProofSummary").textContent = `Running ${aid} (${iv}) post-fee walk-forward…`;

    try {
      const r = await apiFetch(
        `/api/trading/walkforward/${encodeURIComponent(aid)}?interval=${encodeURIComponent(iv)}&horizon=${encodeURIComponent(horizon)}&sl_atr_mult=${encodeURIComponent(sl)}&tp_rr=${encodeURIComponent(rr)}`,
        { timeoutMs: 45000 }
      );
      state.wfReport = r;
      renderWalkForward(r);
      toast(`${aid} ${iv}: ${r.edge_verdict} (${r.trades_count ?? (r.trades || []).length} OOS trades)`);
    } catch (e) {
      $("wfErrorBox").classList.remove("hidden");
      $("wfErrorBox").textContent = e.message;
      $("wfVerdictBadge").textContent = "ERROR";
      $("deskProofSummary").textContent = `Walk-forward failed: ${e.message}`;
    } finally {
      $("runWfBtn").disabled = false;
      $("runWfBtn").textContent = "Run Test";
    }
  };

  const renderWalkForward = (r) => {
    const cur = r.cur || "";
    const verdict = r.edge_verdict || "NO_EDGE";
    const vb = $("wfVerdictBadge");
    vb.textContent = verdict;
    vb.className = `dir-chip ${verdict === "PROVEN_OOS_EDGE" ? "bull" : verdict === "UNPROVEN_LOW_SAMPLE" ? "neut" : "bear"}`;

    const net = Number(r.net_pnl || 0);
    const gross = Number(r.gross_pnl || 0);
    const cost = Number(r.total_costs ?? ((Number(r.total_fees_taxes || 0)) + (Number(r.total_slippage || 0))));
    const wr = Number(r.win_rate ?? r.win_rate_pct ?? 0);
    const simOpt = Number(r.sim_option_net_pnl || 0);
    const nTrades = Number(r.trades_count ?? r.n_trades ?? 0);

    const kpis = [
      { k: "OOS Trades", v: `${nTrades}`, s: `${r.bars_total || 0} bars (${r.history_range || ""})` },
      { k: "Win Rate", v: `${wr.toFixed(1)}%`, s: `TP-first ${Number(r.tp_before_sl_pct || 0).toFixed(1)}%` },
      { k: "Gross P&L", v: `${cur}${fmtNum(gross, 0)}`, s: "before fees/slippage", c: gross >= 0 ? "pos" : "neg" },
      { k: "Total Costs", v: `${cur}${fmtNum(cost, 0)}`, s: `Fees ${cur}${fmtNum(r.total_fees_taxes || 0, 0)} + slip ${cur}${fmtNum(r.total_slippage || 0, 0)}`, c: "warn" },
      { k: "Net P&L", v: `${cur}${fmtNum(net, 0)}`, s: "after all fees", c: net > 0 ? "pos" : net < 0 ? "neg" : "muted" },
      { k: "Profit Factor", v: `${Number(r.profit_factor || 0).toFixed(2)}`, s: "needs ≥1.15" },
      { k: "Brier Score", v: r.brier_score !== null && r.brier_score !== undefined ? Number(r.brier_score).toFixed(3) : "—", s: "lower = calibrated" },
      { k: "SimOpt* P&L", v: `${cur}${fmtNum(simOpt, 0)}`, s: "SIMULATED_OPTIONS_MODEL", c: simOpt >= 0 ? "pos" : "neg" },
    ];
    $("wfKpiGrid").innerHTML = kpis
      .map((x) => `<div class="kpi-card"><div class="k">${esc(x.k)}</div><div class="v mono ${x.c || ""}">${esc(x.v)}</div><div class="s">${esc(x.s)}</div></div>`)
      .join("");

    $("wfSampleNote").textContent = `${r.active_strategy || "WAIT"} · ${r.sample_reliability || ""}`;
    const trades = r.trades || [];
    $("wfTradesBody").innerHTML = trades.length
      ? trades
          .map(
            (t) => `<tr>
              <td><span class="dir-chip ${dirClass(t.side)}">${esc(t.side)}</span></td>
              <td class="mono">${fmtNum(t.entry, 2)}</td>
              <td class="mono">${fmtNum(t.exit, 2)}</td>
              <td>${esc(t.reason)}${t.both_hit ? ' <span class="neg">(SL=LOSS)</span>' : ""}</td>
              <td class="mono ${t.gross_pnl >= 0 ? "pos" : "neg"}">${fmtNum(t.gross_pnl, 1)}</td>
              <td class="mono warn">${fmtNum(t.total_cost, 1)}</td>
              <td class="mono ${t.net_pnl >= 0 ? "pos" : "neg"}">${fmtNum(t.net_pnl, 1)}</td>
              <td class="mono ${t.sim_option_net_pnl >= 0 ? "pos" : "neg"}">${fmtNum(t.sim_option_net_pnl, 1)}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="8" class="muted">Zero unseen trades triggered on this timeframe/fold gate.</td></tr>`;

    $("deskProofSummary").innerHTML = `<strong>${esc(r.asset)} (${esc(r.interval)})</strong> · <span class="${verdict === "PROVEN_OOS_EDGE" ? "pos" : "warn"}">${esc(verdict)}</span><br>` +
      `${nTrades} OOS trades · WR ${wr.toFixed(1)}% · Net <span class="mono ${net >= 0 ? "pos" : "neg"}">${esc(cur)}${fmtNum(net, 0)}</span> (PF ${Number(r.profit_factor || 0).toFixed(2)}). ` +
      `<span class="dim">Past OOS results never guarantee future profits.</span>`;

    drawEquityChart(trades);
  };

  const drawEquityChart = (trades) => {
    const canvas = $("wfEquityCanvas");
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 40) return;
    const dpr = Math.min(2.5, window.devicePixelRatio || 1);
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const W = rect.width;
    const H = rect.height;
    ctx.fillStyle = cssVar("--bg");
    ctx.fillRect(0, 0, W, H);

    const chronological = [...trades].reverse();
    const curve = [0];
    let cum = 0;
    chronological.forEach((t) => {
      cum += Number(t.net_pnl || 0);
      curve.push(cum);
    });
    if (curve.length < 2) {
      ctx.fillStyle = cssVar("--text-dim");
      ctx.font = "12px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No OOS trade equity curve yet", W / 2, H / 2);
      return;
    }
    const min = Math.min(...curve);
    const max = Math.max(...curve);
    const span = max - min || 1;
    const pad = 18;
    const yFor = (v) => pad + (1 - (v - min) / span) * (H - pad * 2);
    const xFor = (i) => pad + (i / (curve.length - 1)) * (W - pad * 2);

    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = cssVar("--border-strong");
    ctx.beginPath();
    ctx.moveTo(pad, yFor(0));
    ctx.lineTo(W - pad, yFor(0));
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.strokeStyle = cum >= 0 ? cssVar("--green") : cssVar("--red-text");
    ctx.lineWidth = 2;
    ctx.beginPath();
    curve.forEach((v, i) => (i === 0 ? ctx.moveTo(xFor(i), yFor(v)) : ctx.lineTo(xFor(i), yFor(v))));
    ctx.stroke();
  };

  // --- Paper Execution (SIMULATED) ---
  const placePaperTrade = async (action) => {
    if (state.backendOnline && CORE_ASSETS.some((c) => c.id === state.activeAsset.id)) {
      try {
        const res = await apiFetch("/api/trade", {
          method: "POST",
          body: JSON.stringify({ action, asset_id: state.activeAsset.id }),
        });
        state.backendPayload = res;
        renderPortfolio();
        toast(action === "EXIT" ? "Closed paper position (SIMULATED)" : `Opened ${action} paper trade (SIMULATED)`);
        return;
      } catch (e) {
        toast(`Paper trade failed: ${e.message}`);
        return;
      }
    }
    // Honest offline local simulation saved in legacy gt_wallet / gt_open_pos / gt_trade_history
    const lastBar = state.candles.at(-1);
    if (!lastBar) {
      toast("Cannot place paper trade without real live price.");
      return;
    }
    if (action === "EXIT") {
      if (!legacyOpenPos) return;
      const mult = legacyOpenPos.side === "CE" ? 1 : -1;
      const gross = ((lastBar.c - legacyOpenPos.entry) / legacyOpenPos.entry) * legacyOpenPos.notional * mult;
      const fee = 40;
      const net = gross - fee;
      wallet.cash = Number((wallet.cash + net).toFixed(2));
      if (net >= 0) wallet.wins += 1;
      else wallet.losses += 1;
      tradeHistory.unshift({
        time: new Date().toLocaleTimeString("en-IN", { hour12: false }),
        asset: legacyOpenPos.asset,
        contract: `${legacyOpenPos.side} (SIM LOCAL)`,
        reason: "Manual Exit",
        pnl: Number(net.toFixed(2)),
      });
      legacyOpenPos = null;
      saveLS("gt_wallet", wallet);
      saveLS("gt_open_pos", null);
      saveLS("gt_trade_history", tradeHistory.slice(0, 100));
      renderPortfolio();
      toast(`Closed local paper trade: Net ${net >= 0 ? "+" : ""}${net.toFixed(2)} (incl. est. ₹40 fee)`);
    } else {
      if (legacyOpenPos) {
        toast("Exit your current local paper position first.");
        return;
      }
      legacyOpenPos = { asset: state.activeAsset.name, side: action, entry: lastBar.c, notional: 25000, ts: Date.now() };
      saveLS("gt_open_pos", legacyOpenPos);
      renderPortfolio();
      toast(`Opened local ${action} paper position @ ${lastBar.c} (SIMULATED)`);
    }
  };

  // --- Portfolio & 24h Engine ---
  const loadEngineAndAlerts = async (preEngine, preAlerts) => {
    if (!state.backendOnline && !preEngine) {
      setPill("enginePill", "engineText", "offline", "Offline");
      $("engineKpiGrid").innerHTML = `<div class="muted" style="grid-column:1/-1;font-size:12px;">Backend server is offline. 24-hour scheduling runs server-side once deployed.</div>`;
      return;
    }
    try {
      const eng = preEngine || (await apiFetch("/api/engine/status"));
      const al = preAlerts ? { alerts: preAlerts } : await apiFetch("/api/alerts/recent");
      state.engineStatus = eng;
      state.alerts = al;
      const isRunning = Number(eng.heartbeat_age_sec ?? 999) < 60;
      const pushCfg = eng.alerts_push_configured || {};
      const pushOn = !!(pushCfg.webhook || pushCfg.telegram);
      const sched = eng.schedules || {};
      setPill("enginePill", "engineText", isRunning ? "live" : "delayed", isRunning ? "Running" : "Idle");
      $("engineKpiGrid").innerHTML = [
        { k: "Cycles", v: `${eng.cycle_count ?? eng.cycle ?? 0}`, s: `HB ${fmtAge(eng.heartbeat_age_sec)}` },
        { k: "Crypto 24/7", v: esc(sched.CRYPTO || "ACTIVE"), s: `India: ${sched.INDIA || "—"}` },
        { k: "Holiday", v: eng.is_holiday ? "YES" : "NO", s: eng.banner ? eng.banner.slice(0, 34) : "NSE calendar" },
        { k: "Intents Guard", v: `${eng.trade_intents_claimed ?? 0}`, s: "double-trade block" },
        { k: "Push Alerts", v: pushOn ? "ON" : "OFF", s: `Sent ${eng.alerts_push_sent ?? 0}` },
        { k: "Kill Switch", v: eng.kill_switch ? "ACTIVE" : "CLEAR", s: "daily loss limit" },
      ]
        .map((x) => `<div class="kpi-card"><div class="k">${esc(x.k)}</div><div class="v mono" style="font-size:13px;">${esc(x.v)}</div><div class="s">${esc(x.s)}</div></div>`)
        .join("");

      $("alertSuppressedNote").textContent = `${al.suppressed_duplicates || 0} dupes suppressed`;
      $("alertsList").innerHTML = (al.alerts || []).length
        ? al.alerts
            .slice(0, 15)
            .map(
              (a) => `<div class="news-item">
                <div class="headline" style="font-size:12px;">${esc(a.msg || a.message || JSON.stringify(a))}</div>
                <div class="news-meta"><span>${esc(a.level || "INFO")}</span><span>${esc(a.asset || "")}</span><span class="mono">${esc(a.time || "")}</span></div>
              </div>`
            )
            .join("")
        : `<div class="muted" style="font-size:12px;">No alerts triggered yet.</div>`;
    } catch (e) {
      setPill("enginePill", "engineText", "offline", "Error");
    }
  };

  const renderPortfolio = () => {
    const bp = state.backendPayload;
    const w = bp?.wallet || { equity: wallet.cash, cash: wallet.cash, pnl: wallet.cash - 100000, wins: wallet.wins, losses: wallet.losses, max_dd_pct: 0, kill_switch: false };
    const pos = bp ? bp.open_pos : legacyOpenPos;
    const hist = bp?.closed_trades || tradeHistory;

    $("exitPosBtn").disabled = !pos;
    $("deskPosSummary").textContent = pos
      ? `Open ${pos.side || pos.contract} on ${pos.asset || pos.asset_name} @ ${fmtNum(pos.entry, 2)} · Unrealized: ${fmtNum(pos.unrealized ?? 0, 2)} (SIMULATED)`
      : "No open paper position. Options P&L is modeled unless real option chain quotes exist.";

    $("walletKpiGrid").innerHTML = [
      { k: "Equity", v: `₹${fmtNum(w.equity, 0)}`, s: "paper balance" },
      { k: "Cash", v: `₹${fmtNum(w.cash, 0)}`, s: "available" },
      { k: "Net P&L", v: `₹${fmtNum(w.pnl, 0)}`, s: "vs ₹100k start", c: w.pnl >= 0 ? "pos" : "neg" },
      { k: "W / L", v: `${w.wins} / ${w.losses}`, s: "closed trades" },
      { k: "Max DD", v: `${Number(w.max_dd_pct || 0).toFixed(2)}%`, s: "peak-to-trough" },
    ]
      .map((x) => `<div class="kpi-card"><div class="k">${esc(x.k)}</div><div class="v mono ${x.c || ""}">${esc(x.v)}</div><div class="s">${esc(x.s)}</div></div>`)
      .join("");

    $("openPosCard").innerHTML = pos
      ? `<span><strong>OPEN (SIMULATED):</strong> ${esc(pos.asset || pos.asset_name)} ${esc(pos.side || pos.contract)} @ ${fmtNum(pos.entry, 2)}</span><button type="button" class="btn btn-sm btn-pe" id="portExitBtn">Exit</button>`
      : `<span>No open paper position.</span>`;
    $("portExitBtn")?.addEventListener("click", () => placePaperTrade("EXIT"));

    $("tradeHistoryBody").innerHTML = hist.length
      ? hist
          .slice(0, 30)
          .map(
            (t) => `<tr>
              <td class="mono">${esc(t.time)}</td>
              <td>${esc(t.asset)}</td>
              <td>${esc(t.contract)}</td>
              <td>${esc(t.reason)}</td>
              <td class="mono ${Number(t.pnl) >= 0 ? "pos" : "neg"}">${fmtNum(t.pnl, 2)}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="muted">No closed paper trades yet.</td></tr>`;
  };

  // --- Export / Import JSON (strictly excluding gt_keys & gt_pin_hash!) ---
  const exportDataJson = () => {
    const bundle = {
      app: "gecko-trade",
      schema: "p6-v1",
      exported_at: new Date().toISOString(),
      excluded: ["gt_keys", "gt_pin_hash"],
      data: {},
    };
    EXPORTABLE_KEYS.forEach((k) => {
      const raw = localStorage.getItem(k);
      if (raw !== null) {
        try {
          bundle.data[k] = JSON.parse(raw);
        } catch (_) {
          bundle.data[k] = raw;
        }
      }
    });
    const jsonStr = JSON.stringify(bundle, null, 2);
    const fname = `gecko-trade-backup-${new Date().toISOString().slice(0, 10)}.json`;
    if (window.GeckoAndroid && typeof window.GeckoAndroid.shareFile === "function") {
      window.GeckoAndroid.shareFile(fname, "application/json", jsonStr);
      $("transferStatus").textContent = `Opened share sheet with ${Object.keys(bundle.data).length} keys (gt_keys & gt_pin_hash excluded).`;
      toast("Backup ready — API keys & PIN excluded.");
      return;
    }
    const blob = new Blob([jsonStr], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = fname;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    $("transferStatus").textContent = `Exported ${Object.keys(bundle.data).length} keys (gt_keys & gt_pin_hash strictly excluded).`;
    toast("Backup exported — API keys & PIN excluded.");
  };

  const importDataJson = async (file) => {
    if (!file) return;
    try {
      const txt = await file.text();
      const parsed = JSON.parse(txt);
      const src = parsed && typeof parsed.data === "object" ? parsed.data : parsed;
      let count = 0;
      let ignoredSecrets = 0;
      Object.keys(src || {}).forEach((k) => {
        if (k === "gt_keys" || k === "gt_pin_hash") {
          ignoredSecrets += 1;
          return;
        }
        if (EXPORTABLE_KEYS.includes(k)) {
          saveLS(k, src[k]);
          count += 1;
        }
      });
      // Refresh in-memory views
      wallet = loadLS("gt_wallet", { cash: 100000, wins: 0, losses: 0 });
      legacyOpenPos = loadLS("gt_open_pos", null);
      positions = loadLS("gt_positions", []);
      tradeHistory = loadLS("gt_trade_history", []);
      watchlist = loadLS("gt_watchlist", watchlist);
      applyTheme(loadLS("gt_theme", theme), false);
      renderPortfolio();
      renderDeskHero();
      $("transferStatus").textContent = `Imported ${count} safe keys.${ignoredSecrets ? ` Ignored ${ignoredSecrets} sensitive key(s).` : ""}`;
      toast(`Imported ${count} items safely.`);
    } catch (e) {
      $("transferStatus").textContent = `Import failed: ${e.message}`;
      toast("Invalid JSON backup file.");
    }
  };

  const runFeedCheck = async () => {
    const out = $("feedCheckOutput");
    out.textContent = "Testing live endpoints…";
    const results = [];
    // 1. Direct Binance Vision
    try {
      const r = await fetch("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=2");
      results.push(`Binance Vision (direct): ${r.ok ? "OK" : `HTTP ${r.status}`}`);
    } catch (e) {
      results.push(`Binance Vision (direct): FAIL (${e.message})`);
    }
    // 2. Backend health
    const base = backendBase();
    if (base) {
      try {
        const h = await apiFetch("/api/health", { timeoutMs: 7000 });
        results.push(`Backend /api/health: OK (v${h.version})`);
        const g = await apiFetch("/api/proxy/global-indices", { timeoutMs: 12000 });
        results.push(`Proxy Global Indices: ${g.live_count}/${g.total} live`);
        const n = await apiFetch("/api/news/24h", { timeoutMs: 10000 });
        results.push(`24h News Engine: ${n.count} items (live=${n.live_rss_ok})`);
      } catch (e) {
        results.push(`Backend: FAIL (${e.message})`);
      }
    } else {
      results.push("Backend: Not configured (standalone mode)");
    }
    out.innerHTML = results.map((l) => `<div>${esc(l)}</div>`).join("");
  };

  const selectAsset = async (assetObj) => {
    state.activeAsset = assetObj;
    state.activeAnalysis = null;
    $("assetModal").classList.add("hidden");
    renderTickerStrip();
    renderAssetPicker();
    renderDeskHero();
    if (state.backendOnline && CORE_ASSETS.some((c) => c.id === assetObj.id)) {
      apiFetch("/api/select", {
        method: "POST",
        body: JSON.stringify({ asset_id: assetObj.id, timeframe: state.tf }),
      })
        .then((p) => {
          state.backendPayload = p;
          state.activeAnalysis = p.active;
          renderJudgeAndHive();
          renderWhySignal();
        })
        .catch(() => {});
    }
    await loadChartCandles(assetObj, state.tf);
    await loadStockFundamentals(assetObj);
  };

  const updateClock = () => {
    const el = $("istClock");
    if (!el) return;
    const str = new Date().toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
      timeZone: "Asia/Kolkata",
    });
    el.textContent = `${str} IST`;
  };

  const bindEvents = () => {
    // Navigation buttons
    document.querySelectorAll("[data-tab]").forEach((b) =>
      b.addEventListener("click", () => switchTab(b.dataset.tab))
    );
    document.querySelectorAll("[data-goto]").forEach((b) =>
      b.addEventListener("click", () => switchTab(b.dataset.goto))
    );
    $("brandBtn")?.addEventListener("click", () => switchTab("desk"));
    $("bannerActionBtn")?.addEventListener("click", () => switchTab("settings"));
    $("heroProofBtn")?.addEventListener("click", () => {
      const aid = CORE_ASSETS.some((c) => c.id === state.activeAsset.id) ? state.activeAsset.id : "NIFTY";
      $("wfAsset").value = aid;
      switchTab("proof");
      runWalkForward(aid);
    });
    $("dockRunWfBtn")?.addEventListener("click", () => {
      const aid = CORE_ASSETS.some((c) => c.id === state.activeAsset.id) ? state.activeAsset.id : "NIFTY";
      runWalkForward(aid, "1d");
    });

    // Themes
    const cycleTheme = () => {
      const order = ["oled", "slate", "light"];
      applyTheme(order[(order.indexOf(theme) + 1) % order.length], true);
      toast(`Theme: ${theme.toUpperCase()}`);
    };
    $("topThemeBtn")?.addEventListener("click", cycleTheme);
    $("sideThemeBtn")?.addEventListener("click", cycleTheme);
    document.querySelectorAll("[data-set-theme]").forEach((b) =>
      b.addEventListener("click", () => applyTheme(b.dataset.setTheme, true))
    );

    // Asset picker modal & ticker strip delegation
    $("openAssetPickerBtn")?.addEventListener("click", () => {
      renderAssetPicker();
      $("assetModal").classList.remove("hidden");
    });
    $("closeAssetModalBtn")?.addEventListener("click", () => $("assetModal").classList.add("hidden"));
    $("assetModal")?.addEventListener("click", (e) => {
      if (e.target === $("assetModal")) $("assetModal").classList.add("hidden");
    });
    document.body.addEventListener("click", (e) => {
      const assetBtn = e.target.closest("[data-select-asset]");
      if (assetBtn) {
        const found = CORE_ASSETS.find((c) => c.id === assetBtn.dataset.selectAsset);
        if (found) {
          switchTab("desk");
          selectAsset(found);
        }
        return;
      }
      const fundBtn = e.target.closest("[data-open-fund]");
      const stockBtn = e.target.closest("[data-open-stock]");
      const targetBtn = fundBtn || stockBtn;
      if (targetBtn) {
        const sym = targetBtn.dataset.stockSym;
        const yahoo = fundBtn ? targetBtn.dataset.openFund : targetBtn.dataset.openStock;
        const fv = targetBtn.dataset.stockFv || "";
        const obj = { id: sym, name: sym, cat: "Stocks", country: "INDIA", source: "yahoo", symbol: yahoo, fv, cur: "₹", dec: 2 };
        switchTab("desk");
        selectAsset(obj).then(() => {
          if (fundBtn) $("deskFundCard")?.scrollIntoView({ behavior: "smooth", block: "start" });
        });
      }
    });

    // Watchlist toggle
    $("heroStarBtn")?.addEventListener("click", () => {
      const id = state.activeAsset.id;
      if (watchlist.includes(id)) watchlist = watchlist.filter((x) => x !== id);
      else watchlist.push(id);
      saveLS("gt_watchlist", watchlist);
      renderDeskHero();
      toast(watchlist.includes(id) ? `Added ${id} to watchlist` : `Removed ${id} from watchlist`);
    });

    // Refresh
    $("topRefreshBtn")?.addEventListener("click", async () => {
      await refreshBackendState(false);
      await loadChartCandles(state.activeAsset, state.tf);
    await loadStockFundamentals(state.activeAsset);
      toast("Refreshed live feeds");
    });
    $("quickSearchBtn")?.addEventListener("click", () => {
      switchTab("markets");
      setTimeout(() => $("stockSearchInput")?.focus(), 80);
    });

    // Timeframes & overlays
    $("tfPills")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-tf]");
      if (!btn) return;
      state.tf = btn.dataset.tf;
      document.querySelectorAll("[data-tf]").forEach((b) => b.classList.toggle("active", b.dataset.tf === state.tf));
      loadChartCandles(state.activeAsset, state.tf);
    });
    $("overlayPills")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ov]");
      if (!btn) return;
      const k = btn.dataset.ov;
      overlays[k] = !overlays[k];
      saveLS("gt_overlays", overlays);
      syncOverlayUi();
      drawMainChart();
    });
    $("chartResetZoomBtn")?.addEventListener("click", () => {
      state.viewCount = Math.min(state.candles.length || 60, window.innerWidth < 720 ? 48 : 84);
      state.viewStart = Math.max(0, state.candles.length - state.viewCount);
      drawMainChart();
    });
    ["chkEma9", "chkEma21", "chkVwap"].forEach((id) => {
      $(id)?.addEventListener("change", () => {
        overlays.ema9 = $("chkEma9").checked;
        overlays.ema21 = $("chkEma21").checked;
        overlays.vwap = $("chkVwap").checked;
        saveLS("gt_overlays", overlays);
        syncOverlayUi();
        drawMainChart();
      });
    });

    // Why tabs
    $("whyTabs")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-why]");
      if (!btn) return;
      state.whyTab = btn.dataset.why;
      document.querySelectorAll("[data-why]").forEach((b) => b.classList.toggle("active", b.dataset.why === state.whyTab));
      renderWhySignal();
    });
    $("fundTabs")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ftab]");
      if (!btn) return;
      state.fundTab = btn.dataset.ftab;
      document.querySelectorAll("[data-ftab]").forEach((b) => b.classList.toggle("active", b.dataset.ftab === state.fundTab));
      renderFundamentals();
    });

    // News filter pills
    $("newsFilterPills")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-nf]");
      if (!btn) return;
      state.newsFilter = btn.dataset.nf;
      document.querySelectorAll("[data-nf]").forEach((b) => b.classList.toggle("active", b.dataset.nf === state.newsFilter));
      renderFullNews();
    });

    // Paper trades
    $("buyCeBtn")?.addEventListener("click", () => placePaperTrade("CE"));
    $("buyPeBtn")?.addEventListener("click", () => placePaperTrade("PE"));
    $("exitPosBtn")?.addEventListener("click", () => placePaperTrade("EXIT"));

    // Markets search & IPOs
    $("stockSearchInput")?.addEventListener("input", (e) => renderStockSearch(e.target.value));
    $("stockSearchClearBtn")?.addEventListener("click", () => {
      $("stockSearchInput").value = "";
      renderStockSearch("");
    });
    $("refreshIposBtn")?.addEventListener("click", loadIpos);
    $("ipoAnalyzeBtn")?.addEventListener("click", analyzeCustomIpo);
    $("ipoSearchInput")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        analyzeCustomIpo();
      }
    });
    $("ipoFilterPills")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-if]");
      if (!btn) return;
      state.ipoFilter = btn.dataset.if;
      document.querySelectorAll("[data-if]").forEach((b) => b.classList.toggle("active", b.dataset.if === state.ipoFilter));
      renderIpos();
    });

    // Proof
    $("runWfBtn")?.addEventListener("click", () => runWalkForward());

    // CSV export
    $("exportCsvBtn")?.addEventListener("click", () => {
      const isApk = !!(window.GeckoAndroid && typeof window.GeckoAndroid.shareFile === "function");
      if (!isApk && state.backendOnline && backendBase()) {
        window.open(`${backendBase()}/api/trades/export`, "_blank");
        return;
      }
      const list = state.backendPayload?.closed_trades || tradeHistory;
      const rows = [["Time", "Asset", "Contract", "Reason", "PnL"]].concat(
        list.map((t) => [t.time, t.asset, t.contract, t.reason, t.pnl])
      );
      const csv = rows.map((r) => r.map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(",")).join("\n");
      if (isApk) {
        window.GeckoAndroid.shareFile("gecko-paper-trades.csv", "text/csv", csv);
        toast("CSV opened in share sheet.");
        return;
      }
      const blob = new Blob([csv], { type: "text/csv" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "gecko-paper-trades.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });

    // Settings
    $("saveBackendBtn")?.addEventListener("click", async () => {
      keys.backend = $("cfgBackendUrl").value.trim().replace(/\/+$/, "");
      keys.backendKey = $("cfgBackendKey").value.trim();
      saveLS("gt_keys", keys);
      $("healthLink").href = `${backendBase() || ""}/health`;
      await refreshBackendState(false);
      await loadChartCandles(state.activeAsset, state.tf);
    await loadStockFundamentals(state.activeAsset);
      toast(state.backendOnline ? "Connected to backend!" : "Could not reach backend.");
    });
    $("saveOptionalKeysBtn")?.addEventListener("click", () => {
      keys.gemini = $("cfgGeminiKey").value.trim();
      keys.angel = $("cfgAngelKey").value.trim();
      keys.client = $("cfgAngelClient").value.trim();
      saveLS("gt_keys", keys);
      toast("Optional keys saved on this device only (never exported).");
    });
    $("feedCheckBtn")?.addEventListener("click", runFeedCheck);
    $("exportJsonBtn")?.addEventListener("click", exportDataJson);
    $("importJsonInput")?.addEventListener("change", (e) => {
      importDataJson(e.target.files?.[0]);
      e.target.value = "";
    });
    $("resetPaperBtn")?.addEventListener("click", async () => {
      if (!confirm("Reset paper wallet back to ₹1,00,000 and clear local trade log?")) return;
      wallet = { cash: 100000, wins: 0, losses: 0 };
      legacyOpenPos = null;
      tradeHistory = [];
      saveLS("gt_wallet", wallet);
      saveLS("gt_open_pos", null);
      saveLS("gt_trade_history", []);
      if (state.backendOnline) {
        try {
          state.backendPayload = await apiFetch("/api/reset", { method: "POST" });
        } catch (_) {}
      }
      renderPortfolio();
      toast("Paper account reset.");
    });

    // Keyboard navigation (1-6 tabs, / search, Arrows pan chart, Esc close modal)
    document.addEventListener("keydown", (e) => {
      const tag = (e.target.tagName || "").toLowerCase();
      const typing = tag === "input" || tag === "textarea" || tag === "select";
      if (e.key === "Escape") {
        $("assetModal")?.classList.add("hidden");
        if (typing) e.target.blur();
        return;
      }
      if (typing) return;
      if (e.key === "/") {
        e.preventDefault();
        switchTab("markets");
        setTimeout(() => $("stockSearchInput")?.focus(), 40);
      } else if (["1", "2", "3", "4", "5", "6"].includes(e.key)) {
        switchTab(TAB_ORDER[Number(e.key) - 1]);
      } else if (e.key === "ArrowLeft" && state.tab === "desk" && state.candles.length) {
        state.viewStart = Math.max(0, state.viewStart - Math.max(2, Math.round(state.viewCount * 0.15)));
        drawMainChart();
      } else if (e.key === "ArrowRight" && state.tab === "desk" && state.candles.length) {
        state.viewStart = Math.min(state.candles.length - state.viewCount, state.viewStart + Math.max(2, Math.round(state.viewCount * 0.15)));
        drawMainChart();
      }
    });
  };

  const syncOverlayUi = () => {
    document.querySelectorAll("[data-ov]").forEach((b) => {
      b.classList.toggle("active", !!overlays[b.dataset.ov]);
    });
    if ($("chkEma9")) $("chkEma9").checked = !!overlays.ema9;
    if ($("chkEma21")) $("chkEma21").checked = !!overlays.ema21;
    if ($("chkVwap")) $("chkVwap").checked = !!overlays.vwap;
  };

  const init = async () => {
    // Hydrate settings fields (never display secret values in logs)
    if ($("cfgBackendUrl")) $("cfgBackendUrl").value = keys.backend || "";
    if ($("cfgBackendKey")) $("cfgBackendKey").value = keys.backendKey || "";
    if ($("cfgGeminiKey")) $("cfgGeminiKey").value = keys.gemini || "";
    if ($("cfgAngelKey")) $("cfgAngelKey").value = keys.angel || "";
    if ($("cfgAngelClient")) $("cfgAngelClient").value = keys.client || "";
    if ($("healthLink")) $("healthLink").href = `${backendBase() || ""}/health`;

    // Populate walk-forward asset select
    $("wfAsset").innerHTML = CORE_ASSETS.map((a) => `<option value="${esc(a.id)}">${esc(a.name)} (${esc(a.cat)})</option>`).join("");

    applyTheme(theme, false);
    syncOverlayUi();
    renderTickerStrip();
    renderAssetPicker();
    buildMasterStocks();
    renderPortfolio();
    renderScanner();
    initChartInteractions();
    bindEvents();
    updateClock();
    setInterval(updateClock, 1000);

    if (
      "serviceWorker" in navigator &&
      location.hostname !== "appassets.geckotrade.local" &&
      (location.protocol === "https:" || location.hostname === "127.0.0.1" || location.hostname === "localhost")
    ) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }

    await refreshBackendState(false);
    await loadChartCandles(state.activeAsset, state.tf);
    await loadStockFundamentals(state.activeAsset);

    // Gentle auto-refresh every 20s when visible
    state.refreshTimer = setInterval(() => {
      if (document.hidden) return;
      refreshBackendState(true);
    }, 20000);
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
