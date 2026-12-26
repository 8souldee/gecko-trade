"""
Gecko Trade — OLED-Black HTML Health & Diagnostics Page (/health).
Zero secrets rendered; all dynamic values are HTML-escaped.
"""
from __future__ import annotations

import html
from typing import Any, Dict


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _badge(ok: bool, yes: str = "LIVE", no: str = "OFFLINE", warn: str = "") -> str:
    if warn:
        return f'<span class="pill warn">{_esc(warn)}</span>'
    cls = "ok" if ok else "bad"
    txt = yes if ok else no
    return f'<span class="pill {cls}">{_esc(txt)}</span>'


def render_health_html(data: Dict[str, Any]) -> str:
    cfg = data.get("config") or {}
    db = data.get("database") or {}
    cache = data.get("cache") or {}
    feeds = data.get("feeds") or {}
    news_sources = data.get("news_sources") or {}
    http_metrics = data.get("http_metrics") or {}
    angel = data.get("angel") or {}

    feed_rows = []
    for aid, info in feeds.items():
        mode = str(info.get("mode") or "offline")
        if mode.startswith("live"):
            b = _badge(True, yes=mode.upper())
        elif mode == "delayed":
            b = _badge(False, warn="DELAYED")
        else:
            b = _badge(False, no="OFFLINE")
        err = info.get("last_error") or "—"
        feed_rows.append(
            f"<tr><td class='sym'>{_esc(aid)}</td><td>{b}</td>"
            f"<td>{_esc(info.get('bars', 0))}</td><td class='muted'>{_esc(err)}</td></tr>"
        )

    rss_rows = []
    for src, info in news_sources.items():
        b = _badge(bool(info.get("ok")), yes="OK", no="ERR")
        rss_rows.append(
            f"<tr><td class='sym'>{_esc(src)}</td><td>{b}</td>"
            f"<td>{_esc(info.get('items', 0))}</td><td class='muted'>{_esc(info.get('error') or '—')}</td></tr>"
        )
    if not rss_rows:
        rss_rows.append("<tr><td colspan='4' class='muted'>Waiting for first RSS cycle...</td></tr>")

    http_rows = []
    for host, m in http_metrics.items():
        http_rows.append(
            f"<tr><td class='sym'>{_esc(host)}</td>"
            f"<td class='g'>{_esc(m.get('ok', 0))}</td>"
            f"<td class='r'>{_esc(m.get('errors', 0))}</td>"
            f"<td>{_esc(m.get('retries', 0))}</td>"
            f"<td>{_esc(m.get('last_ms', 0))}ms</td>"
            f"<td class='muted'>{_esc(m.get('last_error') or '—')}</td></tr>"
        )
    if not http_rows:
        http_rows.append("<tr><td colspan='6' class='muted'>No outbound proxy requests yet.</td></tr>")

    uptime_sec = int(data.get("uptime_sec") or 0)
    up_h, rem = divmod(uptime_sec, 3600)
    up_m, up_s = divmod(rem, 60)
    uptime_str = f"{up_h}h {up_m}m {up_s}s" if up_h else f"{up_m}m {up_s}s"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Gecko Trade — Backend Health</title>
<style>
  :root {{
    --bg:#000000; --card:#0b0f12; --line:#1b262c;
    --fg:#f8fafc; --muted:#94a3b8;
    --green:#22c55e; --red:#ef4444; --teal:#14b8a6; --amber:#f59e0b;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--fg); padding:18px; }}
  .wrap {{ max-width:980px; margin:0 auto; }}
  header {{ display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; border-bottom:1px solid var(--line); padding-bottom:14px; margin-bottom:18px; }}
  h1 {{ margin:0; font-size:20px; letter-spacing:0.3px; }}
  h1 span {{ color:var(--green); }}
  .sub {{ color:var(--muted); font-size:13px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(175px,1fr)); gap:12px; margin-bottom:18px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px; }}
  .lbl {{ color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:0.8px; }}
  .val {{ font-size:20px; font-weight:700; margin-top:4px; }}
  .g {{ color:var(--green); }} .r {{ color:var(--red); }} .t {{ color:var(--teal); }} .muted {{ color:var(--muted); font-size:12px; }}
  h2 {{ font-size:14px; text-transform:uppercase; letter-spacing:0.8px; color:var(--teal); margin:20px 0 8px; }}
  .tbl-wrap {{ overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:12px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ text-align:left; padding:9px 12px; border-bottom:1px solid var(--line); }}
  th {{ color:var(--muted); font-size:11px; text-transform:uppercase; }}
  tr:last-child td {{ border-bottom:none; }}
  .sym {{ font-weight:600; white-space:nowrap; }}
  .pill {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:700; }}
  .pill.ok {{ background:rgba(34,197,94,0.16); color:var(--green); border:1px solid rgba(34,197,94,0.35); }}
  .pill.bad {{ background:rgba(239,68,68,0.16); color:var(--red); border:1px solid rgba(239,68,68,0.35); }}
  .pill.warn {{ background:rgba(245,158,11,0.16); color:var(--amber); border:1px solid rgba(245,158,11,0.35); }}
  footer {{ margin-top:20px; color:var(--muted); font-size:12px; border-top:1px solid var(--line); padding-top:12px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1><span>GECKO TRADE</span> Backend Health</h1>
      <div class="sub">v{_esc(data.get('version'))} · env: {_esc(cfg.get('env'))} · uptime: {_esc(uptime_str)} · JSON: <a href="/api/health" style="color:var(--teal)">/api/health</a></div>
    </div>
    <div>{_badge(True, yes="RUNNING")}</div>
  </header>

  <div class="grid">
    <div class="card"><div class="lbl">API Auth Guard</div><div class="val {'g' if cfg.get('auth_required') else 't'}">{'ON' if cfg.get('auth_required') else 'DEV OPEN'}</div><div class="muted">GECKO_API_KEY: {'set' if cfg.get('api_key_configured') else 'unset'}</div></div>
    <div class="card"><div class="lbl">SQLite DB</div><div class="val t">v{_esc(db.get('schema_version'))} · {_esc(db.get('journal_mode', '').upper())}</div><div class="muted">trades {_esc(db.get('saved_trades', 0))} · news {_esc(db.get('news_items', 0))} · candles {_esc(db.get('candles_cached', 0))}</div></div>
    <div class="card"><div class="lbl">Proxy Cache</div><div class="val g">{_esc(cache.get('hit_rate_pct', 0))}% hit</div><div class="muted">hits {_esc(cache.get('hits', 0))} · miss {_esc(cache.get('misses', 0))} · active {_esc(cache.get('active_entries', 0))}</div></div>
    <div class="card"><div class="lbl">Gemini / Angel One</div><div class="val" style="font-size:15px;">Gemini: {'ON' if cfg.get('gemini_configured') else 'OFF'}<br/>Angel: {'OK' if angel.get('connected') else ('SET' if angel.get('configured') else 'OFF')}</div><div class="muted">No secret values ever shown</div></div>
  </div>

  <h2>Engine Market Feeds</h2>
  <div class="tbl-wrap"><table><thead><tr><th>Asset</th><th>Status</th><th>Bars</th><th>Last Error</th></tr></thead><tbody>{''.join(feed_rows)}</tbody></table></div>

  <h2>RSS News Sources</h2>
  <div class="tbl-wrap"><table><thead><tr><th>Region</th><th>Status</th><th>Items</th><th>Last Error</th></tr></thead><tbody>{''.join(rss_rows)}</tbody></table></div>

  <h2>Outbound HTTP Metrics &amp; Retries</h2>
  <div class="tbl-wrap"><table><thead><tr><th>Host</th><th>OK</th><th>Errors</th><th>Retries</th><th>Last</th><th>Last Error</th></tr></thead><tbody>{''.join(http_rows)}</tbody></table></div>

  <footer>
    Free-tier hosting reminder: Render Free sleeps after ~15 min idle (30–60s cold start) and wipes local SQLite disk on restart/redeploy.
    Never commit API keys, PINs, TOTP secrets, or keystores.
  </footer>
</div>
</body>
</html>"""
