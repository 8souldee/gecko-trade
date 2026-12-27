"""
Gecko Trade — Built-in SQLite Persistent Storage (Schema v3).
Zero extra setup, zero cost. Enables WAL mode, foreign keys, busy timeout,
and stores trades, equity curve, journal, alerts, kv_state, cached real candles,
deduplicated 24h news items (with real pub_ts & event flags), signal logs,
open paper positions, Hive Mind agent vote logs, and out-of-sample weight audits.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from core.config import get_settings

SCHEMA_VERSION = 4
DB_PATH = Path(__file__).resolve().parent / "data" / "gecko_trade.db"


def news_hash_id(title: str, country: str = "") -> str:
    norm = " ".join((title or "").lower().strip().split())
    payload = f"{country.upper()}|{norm}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


class GeckoDatabase:
    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else get_settings().db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.journal_mode = "unknown"
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_column(self, conn: sqlite3.Connection, table: str, col: str, ddl: str) -> None:
        cols = {str(r["name"]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    def _init_schema(self) -> None:
        with self._conn() as conn:
            row = conn.execute("PRAGMA journal_mode=WAL;").fetchone()
            self.journal_mode = str(row[0]).lower() if row else "unknown"
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_meta (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    version INTEGER NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    time TEXT NOT NULL,
                    asset TEXT NOT NULL,
                    contract TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    pnl REAL NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS equity_points (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    equity REAL NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS journal (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    time TEXT NOT NULL,
                    type TEXT NOT NULL,
                    msg TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    time TEXT NOT NULL,
                    level TEXT NOT NULL,
                    asset TEXT NOT NULL,
                    msg TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS kv_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS candles_cache (
                    asset_id TEXT NOT NULL,
                    interval TEXT NOT NULL,
                    ts_ms INTEGER NOT NULL,
                    o REAL NOT NULL,
                    h REAL NOT NULL,
                    l REAL NOT NULL,
                    c REAL NOT NULL,
                    v REAL NOT NULL,
                    tbv REAL,
                    source TEXT NOT NULL,
                    PRIMARY KEY (asset_id, interval, ts_ms)
                );
                CREATE INDEX IF NOT EXISTS idx_candles_lookup
                    ON candles_cache (asset_id, interval, ts_ms DESC);
                CREATE TABLE IF NOT EXISTS news_items (
                    hash_id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    country TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    score REAL NOT NULL,
                    impact TEXT NOT NULL,
                    source TEXT NOT NULL,
                    fetched_ts REAL NOT NULL,
                    time_label TEXT NOT NULL,
                    pub_ts REAL,
                    event_flags_json TEXT DEFAULT '[]',
                    assets_json TEXT DEFAULT '[]',
                    direction TEXT DEFAULT 'NEUTRAL',
                    strength REAL DEFAULT 0.0
                );
                CREATE INDEX IF NOT EXISTS idx_news_fetched
                    ON news_items (fetched_ts DESC);
                CREATE TABLE IF NOT EXISTS signal_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    asset_id TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    signal TEXT NOT NULL,
                    grade TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    micro_score REAL NOT NULL,
                    macro_score REAL NOT NULL,
                    price REAL NOT NULL,
                    feed_mode TEXT NOT NULL,
                    details_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_signal_asset_ts
                    ON signal_log (asset_id, ts DESC);
                CREATE TABLE IF NOT EXISTS positions (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    asset_id TEXT NOT NULL,
                    side TEXT NOT NULL,
                    strike TEXT NOT NULL,
                    entry REAL NOT NULL,
                    target REAL NOT NULL,
                    sl REAL NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_votes_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    candle_ts_ms INTEGER NOT NULL,
                    asset_id TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    price REAL NOT NULL,
                    chart_score REAL NOT NULL,
                    news_score REAL NOT NULL,
                    macro_score REAL NOT NULL,
                    risk_vetoed INTEGER NOT NULL,
                    chart_trust REAL NOT NULL,
                    news_trust REAL NOT NULL,
                    macro_trust REAL NOT NULL,
                    judge_signal TEXT NOT NULL,
                    judge_score REAL NOT NULL,
                    composite_trust REAL NOT NULL,
                    outcome_known INTEGER NOT NULL DEFAULT 0,
                    outcome_ts_ms INTEGER,
                    outcome_price REAL,
                    outcome_ret_pct REAL,
                    votes_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_votes_asset_ts
                    ON agent_votes_log (asset_id, ts ASC);
                CREATE INDEX IF NOT EXISTS idx_agent_votes_outcome
                    ON agent_votes_log (outcome_known, asset_id, candle_ts_ms ASC);
                CREATE TABLE IF NOT EXISTS weight_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    applied INTEGER NOT NULL,
                    source NOT NULL,
                    train_n INTEGER NOT NULL,
                    oos_n INTEGER NOT NULL,
                    oos_baseline_acc REAL,
                    oos_candidate_acc REAL,
                    news_helps INTEGER NOT NULL DEFAULT 0,
                    weights_json TEXT NOT NULL,
                    reason TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trade_intents (
                    idempotency_key TEXT PRIMARY KEY,
                    asset_id TEXT NOT NULL,
                    side TEXT NOT NULL,
                    candle_ts_ms INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS engine_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    started_ts REAL NOT NULL,
                    last_heartbeat_ts REAL NOT NULL,
                    last_news_ts REAL NOT NULL DEFAULT 0,
                    last_crypto_ts REAL NOT NULL DEFAULT 0,
                    last_india_ts REAL NOT NULL DEFAULT 0,
                    last_us_ts REAL NOT NULL DEFAULT 0,
                    cycle_count INTEGER NOT NULL DEFAULT 0,
                    last_shutdown_clean INTEGER NOT NULL DEFAULT 0,
                    updated_ts REAL NOT NULL
                );
                """
            )
            # Safe forward migration for existing v2 SQLite files
            self._ensure_column(conn, "news_items", "pub_ts", "REAL")
            self._ensure_column(conn, "news_items", "event_flags_json", "TEXT DEFAULT '[]'")
            self._ensure_column(conn, "news_items", "assets_json", "TEXT DEFAULT '[]'")
            self._ensure_column(conn, "news_items", "direction", "TEXT DEFAULT 'NEUTRAL'")
            self._ensure_column(conn, "news_items", "strength", "REAL DEFAULT 0.0")
            conn.execute(
                "INSERT INTO schema_meta (id, version, updated_at) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET version = excluded.version, updated_at = excluded.updated_at",
                (SCHEMA_VERSION, time.time()),
            )

    def save_kv(self, key: str, value: Any) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO kv_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )

    def load_kv(self, key: str, default: Any = None) -> Any:
        with self._conn() as conn:
            row = conn.execute("SELECT value FROM kv_state WHERE key = ?", (key,)).fetchone()
            if not row:
                return default
            try:
                return json.loads(row["value"])
            except Exception:
                return default

    def add_trade(self, trade: Dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO trades (time, asset, contract, reason, pnl) VALUES (?, ?, ?, ?, ?)",
                (trade["time"], trade["asset"], trade["contract"], trade["reason"], float(trade["pnl"])),
            )

    def load_trades(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT time, asset, contract, reason, pnl FROM trades ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_equity_point(self, equity: float) -> None:
        with self._conn() as conn:
            conn.execute("INSERT INTO equity_points (equity) VALUES (?)", (float(equity),))
            conn.execute(
                "DELETE FROM equity_points WHERE id NOT IN ("
                "SELECT id FROM equity_points ORDER BY id DESC LIMIT 500)"
            )

    def load_equity_curve(self, limit: int = 100) -> List[float]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT equity FROM equity_points ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            pts = [float(r["equity"]) for r in reversed(rows)]
            return pts if pts else [100000.0]

    def add_journal(self, time_str: str, tag: str, msg: str) -> None:
        with self._conn() as conn:
            conn.execute("INSERT INTO journal (time, type, msg) VALUES (?, ?, ?)", (time_str, tag, msg))

    def load_journal(self, limit: int = 40) -> List[Dict[str, str]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT time, type, msg FROM journal ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_alert(self, time_str: str, level: str, asset: str, msg: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO alerts (time, level, asset, msg) VALUES (?, ?, ?, ?)",
                (time_str, level, asset, msg),
            )

    def load_alerts(self, limit: int = 20) -> List[Dict[str, str]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT time, level, asset, msg FROM alerts ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def save_candles_cache(
        self,
        asset_id: str,
        interval: str,
        candles: List[Dict[str, Any]],
        source: str,
        max_keep: int = 500,
    ) -> int:
        if not candles:
            return 0
        rows = [
            (
                asset_id,
                interval,
                int(c["t"]),
                float(c["o"]),
                float(c["h"]),
                float(c["l"]),
                float(c["c"]),
                float(c.get("v") or 0.0),
                float(c["tbv"]) if c.get("tbv") is not None else None,
                source,
            )
            for c in candles
        ]
        with self._conn() as conn:
            conn.executemany(
                """
                INSERT INTO candles_cache (asset_id, interval, ts_ms, o, h, l, c, v, tbv, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(asset_id, interval, ts_ms) DO UPDATE SET
                    o = excluded.o,
                    h = excluded.h,
                    l = excluded.l,
                    c = excluded.c,
                    v = excluded.v,
                    tbv = excluded.tbv,
                    source = excluded.source
                """,
                rows,
            )
            conn.execute(
                """
                DELETE FROM candles_cache
                WHERE asset_id = ? AND interval = ? AND ts_ms NOT IN (
                    SELECT ts_ms FROM candles_cache
                    WHERE asset_id = ? AND interval = ?
                    ORDER BY ts_ms DESC LIMIT ?
                )
                """,
                (asset_id, interval, asset_id, interval, max_keep),
            )
        return len(rows)

    def load_candles_cache(self, asset_id: str, interval: str, limit: int = 200) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT ts_ms, o, h, l, c, v, tbv, source
                FROM candles_cache
                WHERE asset_id = ? AND interval = ?
                ORDER BY ts_ms DESC LIMIT ?
                """,
                (asset_id, interval, limit),
            ).fetchall()
        return [
            {
                "t": int(r["ts_ms"]),
                "o": float(r["o"]),
                "h": float(r["h"]),
                "l": float(r["l"]),
                "c": float(r["c"]),
                "v": float(r["v"]),
                "tbv": float(r["tbv"]) if r["tbv"] is not None else None,
            }
            for r in reversed(rows)
        ]

    def upsert_news_items(self, items: List[Dict[str, Any]]) -> int:
        if not items:
            return 0
        now_ts = time.time()
        inserted = 0
        with self._conn() as conn:
            for item in items:
                text = (item.get("text") or "").strip()[:240]
                if not text:
                    continue
                country = (item.get("country") or "GLOBAL").upper()
                hid = item.get("hash_id") or news_hash_id(text, country)
                fetched_ts = float(item.get("fetched_ts") or now_ts)
                pub_ts = float(item["pub_ts"]) if item.get("pub_ts") is not None else fetched_ts
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO news_items
                    (hash_id, text, country, tags_json, score, impact, source, fetched_ts, time_label,
                     pub_ts, event_flags_json, assets_json, direction, strength)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        hid,
                        text,
                        country,
                        json.dumps(item.get("tags") or []),
                        float(item.get("score") or 0.0),
                        str(item.get("impact") or "MED"),
                        str(item.get("source") or "live-rss"),
                        fetched_ts,
                        str(item.get("time") or ""),
                        pub_ts,
                        json.dumps(item.get("event_flags") or []),
                        json.dumps(item.get("assets_affected") or []),
                        str(item.get("direction") or "NEUTRAL"),
                        float(item.get("strength") or 0.0),
                    ),
                )
                if cur.rowcount:
                    inserted += 1
            cutoff = now_ts - 72 * 3600
            conn.execute("DELETE FROM news_items WHERE COALESCE(pub_ts, fetched_ts) < ?", (cutoff,))
        return inserted

    def load_recent_news(self, max_age_sec: int = 86400, limit: int = 120) -> List[Dict[str, Any]]:
        cutoff = time.time() - max_age_sec
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT hash_id, text, country, tags_json, score, impact, source, fetched_ts, time_label,
                       pub_ts, event_flags_json, assets_json, direction, strength
                FROM news_items
                WHERE COALESCE(pub_ts, fetched_ts) >= ?
                ORDER BY COALESCE(pub_ts, fetched_ts) DESC LIMIT ?
                """,
                (cutoff, limit),
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            try:
                tags = json.loads(r["tags_json"])
            except Exception:
                tags = []
            try:
                event_flags = json.loads(r["event_flags_json"] or "[]")
            except Exception:
                event_flags = []
            try:
                assets = json.loads(r["assets_json"] or "[]")
            except Exception:
                assets = []
            out.append({
                "hash_id": r["hash_id"],
                "text": r["text"],
                "country": r["country"],
                "tags": tags,
                "score": float(r["score"]),
                "impact": r["impact"],
                "source": r["source"],
                "fetched_ts": float(r["fetched_ts"]),
                "pub_ts": float(r["pub_ts"]) if r["pub_ts"] is not None else float(r["fetched_ts"]),
                "time": r["time_label"],
                "event_flags": event_flags,
                "assets_affected": assets,
                "direction": r["direction"] or "NEUTRAL",
                "strength": float(r["strength"] or 0.0),
            })
        return out

    def log_signal(
        self,
        asset_id: str,
        timeframe: str,
        signal: str,
        grade: str,
        confidence: float,
        micro_score: float,
        macro_score: float,
        price: float,
        feed_mode: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO signal_log
                (ts, asset_id, timeframe, signal, grade, confidence, micro_score, macro_score, price, feed_mode, details_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    asset_id,
                    timeframe,
                    signal,
                    grade,
                    float(confidence),
                    float(micro_score),
                    float(macro_score),
                    float(price),
                    feed_mode,
                    json.dumps(details or {}),
                ),
            )
            conn.execute(
                "DELETE FROM signal_log WHERE id NOT IN ("
                "SELECT id FROM signal_log ORDER BY id DESC LIMIT 2000)"
            )

    def log_agent_votes(
        self,
        *,
        asset_id: str,
        timeframe: str,
        candle_ts_ms: int,
        price: float,
        hive_result: Dict[str, Any],
        ts: Optional[float] = None,
    ) -> int:
        votes_by_name = {v["agent"]: v for v in hive_result.get("votes", [])}
        cv = votes_by_name.get("chart", {})
        nv = votes_by_name.get("news", {})
        mv = votes_by_name.get("macro", {})
        rv = votes_by_name.get("risk", {})
        now_ts = float(ts if ts is not None else time.time())
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO agent_votes_log
                (ts, candle_ts_ms, asset_id, timeframe, price,
                 chart_score, news_score, macro_score, risk_vetoed,
                 chart_trust, news_trust, macro_trust,
                 judge_signal, judge_score, composite_trust, votes_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_ts,
                    int(candle_ts_ms),
                    asset_id,
                    timeframe,
                    float(price),
                    float(cv.get("signed_score") or 0.0),
                    float(nv.get("signed_score") or 0.0),
                    float(mv.get("signed_score") or 0.0),
                    1 if rv.get("direction") == "VETO" else 0,
                    float(cv.get("trust") or 0.0),
                    float(nv.get("trust") or 0.0),
                    float(mv.get("trust") or 0.0),
                    str(hive_result.get("signal") or "WAIT"),
                    float(hive_result.get("net_score") or 0.0),
                    float(hive_result.get("composite_trust") or 0.0),
                    json.dumps(hive_result.get("votes") or []),
                ),
            )
            conn.execute(
                "DELETE FROM agent_votes_log WHERE id NOT IN ("
                "SELECT id FROM agent_votes_log ORDER BY id DESC LIMIT 3000)"
            )
            return int(cur.lastrowid or 0)

    def load_unresolved_votes(self, asset_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            if asset_id:
                rows = conn.execute(
                    "SELECT * FROM agent_votes_log WHERE outcome_known = 0 AND asset_id = ? ORDER BY candle_ts_ms ASC LIMIT ?",
                    (asset_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_votes_log WHERE outcome_known = 0 ORDER BY candle_ts_ms ASC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def resolve_vote_outcome(self, vote_id: int, outcome_ts_ms: int, outcome_price: float, outcome_ret_pct: float) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE agent_votes_log
                SET outcome_known = 1, outcome_ts_ms = ?, outcome_price = ?, outcome_ret_pct = ?
                WHERE id = ? AND outcome_known = 0
                """,
                (int(outcome_ts_ms), float(outcome_price), float(outcome_ret_pct), int(vote_id)),
            )

    def load_resolved_votes(self, limit: int = 1000) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_votes_log WHERE outcome_known = 1 ORDER BY ts ASC, id ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_weight_audit(
        self,
        *,
        applied: bool,
        source: str,
        train_n: int,
        oos_n: int,
        oos_baseline_acc: Optional[float],
        oos_candidate_acc: Optional[float],
        news_helps: bool,
        weights: Dict[str, float],
        reason: str,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO weight_history
                (ts, applied, source, train_n, oos_n, oos_baseline_acc, oos_candidate_acc, news_helps, weights_json, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    1 if applied else 0,
                    source,
                    int(train_n),
                    int(oos_n),
                    float(oos_baseline_acc) if oos_baseline_acc is not None else None,
                    float(oos_candidate_acc) if oos_candidate_acc is not None else None,
                    1 if news_helps else 0,
                    json.dumps(weights),
                    reason[:400],
                ),
            )
            conn.execute(
                "DELETE FROM weight_history WHERE id NOT IN ("
                "SELECT id FROM weight_history ORDER BY id DESC LIMIT 200)"
            )

    def load_weight_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM weight_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["weights"] = json.loads(d.pop("weights_json"))
            except Exception:
                d["weights"] = {}
            d["applied"] = bool(d["applied"])
            d["news_helps"] = bool(d["news_helps"])
            out.append(d)
        return out

    def save_open_position(self, pos: Optional[Dict[str, Any]]) -> None:
        with self._conn() as conn:
            if pos is None:
                conn.execute("DELETE FROM positions WHERE id = 1")
                return
            conn.execute(
                """
                INSERT INTO positions (id, asset_id, side, strike, entry, target, sl, payload_json, updated_at)
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    asset_id = excluded.asset_id,
                    side = excluded.side,
                    strike = excluded.strike,
                    entry = excluded.entry,
                    target = excluded.target,
                    sl = excluded.sl,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    pos["asset_id"],
                    pos["side"],
                    pos["strike"],
                    float(pos["entry"]),
                    float(pos["target"]),
                    float(pos["sl"]),
                    json.dumps(pos),
                    time.time(),
                ),
            )

    def load_open_position(self) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT payload_json FROM positions WHERE id = 1").fetchone()
            if not row:
                return None
            try:
                val = json.loads(row["payload_json"])
                return val if isinstance(val, dict) else None
            except Exception:
                return None

    def claim_trade_intent(
        self,
        idempotency_key: str,
        asset_id: str,
        side: str,
        candle_ts_ms: int,
        source: str,
        status: str = "CLAIMED",
    ) -> bool:
        """Atomically claim a trade intent. Returns False if this exact intent already exists (prevents double-trades)."""
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO trade_intents
                (idempotency_key, asset_id, side, candle_ts_ms, source, status, created_ts)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (idempotency_key, asset_id, side, int(candle_ts_ms), source, status, time.time()),
            )
            return cur.rowcount == 1

    def count_trade_intents(self) -> int:
        with self._conn() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM trade_intents").fetchone()[0])

    def save_engine_state(
        self,
        *,
        started_ts: float,
        last_heartbeat_ts: float,
        last_news_ts: float,
        last_crypto_ts: float,
        last_india_ts: float,
        last_us_ts: float,
        cycle_count: int,
        last_shutdown_clean: bool = False,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO engine_state
                (id, started_ts, last_heartbeat_ts, last_news_ts, last_crypto_ts, last_india_ts, last_us_ts, cycle_count, last_shutdown_clean, updated_ts)
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    started_ts = excluded.started_ts,
                    last_heartbeat_ts = excluded.last_heartbeat_ts,
                    last_news_ts = excluded.last_news_ts,
                    last_crypto_ts = excluded.last_crypto_ts,
                    last_india_ts = excluded.last_india_ts,
                    last_us_ts = excluded.last_us_ts,
                    cycle_count = excluded.cycle_count,
                    last_shutdown_clean = excluded.last_shutdown_clean,
                    updated_ts = excluded.updated_ts
                """,
                (
                    float(started_ts),
                    float(last_heartbeat_ts),
                    float(last_news_ts),
                    float(last_crypto_ts),
                    float(last_india_ts),
                    float(last_us_ts),
                    int(cycle_count),
                    1 if last_shutdown_clean else 0,
                    time.time(),
                ),
            )

    def load_engine_state(self) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM engine_state WHERE id = 1").fetchone()
            return dict(row) if row else None

    def stats(self) -> Dict[str, Any]:
        with self._conn() as conn:
            ver_row = conn.execute("SELECT version FROM schema_meta WHERE id = 1").fetchone()
            tables = (
                "trades", "equity_points", "journal", "alerts",
                "candles_cache", "news_items", "signal_log", "positions",
                "agent_votes_log", "weight_history", "trade_intents", "engine_state",
            )
            counts = {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in tables}
            resolved = int(conn.execute("SELECT COUNT(*) FROM agent_votes_log WHERE outcome_known = 1").fetchone()[0])
        return {
            "engine": "sqlite3",
            "db_file": str(self.db_path.name),
            "schema_version": int(ver_row["version"]) if ver_row else 0,
            "journal_mode": self.journal_mode,
            "saved_trades": counts["trades"],
            "equity_points": counts["equity_points"],
            "journal_entries": counts["journal"],
            "alerts": counts["alerts"],
            "candles_cached": counts["candles_cache"],
            "news_items": counts["news_items"],
            "signal_logs": counts["signal_log"],
            "open_positions": counts["positions"],
            "agent_votes_logged": counts["agent_votes_log"],
            "agent_votes_resolved": resolved,
            "weight_audits": counts["weight_history"],
            "trade_intents": counts["trade_intents"],
            "engine_state_saved": bool(counts["engine_state"]),
        }

    def clear_all(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                DELETE FROM trades;
                DELETE FROM equity_points;
                DELETE FROM journal;
                DELETE FROM alerts;
                DELETE FROM kv_state;
                DELETE FROM positions;
                DELETE FROM trade_intents;
                """
            )
