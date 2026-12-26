"""
Gecko Trade — Built-in SQLite Persistent Storage (Schema v2).
Zero extra setup, zero cost. Enables WAL mode, foreign keys, busy timeout,
and stores trades, equity curve, journal, alerts, kv_state, cached real candles,
deduplicated 24h news items, signal logs, and open paper positions.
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

SCHEMA_VERSION = 2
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
                    time_label TEXT NOT NULL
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
                """
            )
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
        out = [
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
        return out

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
                hid = news_hash_id(text, country)
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO news_items
                    (hash_id, text, country, tags_json, score, impact, source, fetched_ts, time_label)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        hid,
                        text,
                        country,
                        json.dumps(item.get("tags") or []),
                        float(item.get("score") or 0.0),
                        str(item.get("impact") or "MED"),
                        str(item.get("source") or "live-rss"),
                        float(item.get("fetched_ts") or now_ts),
                        str(item.get("time") or ""),
                    ),
                )
                if cur.rowcount:
                    inserted += 1
            # Prune items older than 72h to keep SQLite compact
            cutoff = now_ts - 72 * 3600
            conn.execute("DELETE FROM news_items WHERE fetched_ts < ?", (cutoff,))
        return inserted

    def load_recent_news(self, max_age_sec: int = 86400, limit: int = 80) -> List[Dict[str, Any]]:
        cutoff = time.time() - max_age_sec
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT hash_id, text, country, tags_json, score, impact, source, fetched_ts, time_label
                FROM news_items
                WHERE fetched_ts >= ?
                ORDER BY fetched_ts DESC LIMIT ?
                """,
                (cutoff, limit),
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            try:
                tags = json.loads(r["tags_json"])
            except Exception:
                tags = []
            out.append({
                "hash_id": r["hash_id"],
                "text": r["text"],
                "country": r["country"],
                "tags": tags,
                "score": float(r["score"]),
                "impact": r["impact"],
                "source": r["source"],
                "fetched_ts": float(r["fetched_ts"]),
                "time": r["time_label"],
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

    def stats(self) -> Dict[str, Any]:
        with self._conn() as conn:
            ver_row = conn.execute("SELECT version FROM schema_meta WHERE id = 1").fetchone()
            tables = ("trades", "equity_points", "journal", "alerts", "candles_cache", "news_items", "signal_log", "positions")
            counts = {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in tables}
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
                """
            )
