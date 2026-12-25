"""
Gecko Trade — Built-in SQLite Persistent Storage.
Zero extra setup, zero cost. Saves trades, equity curve, alerts, journal,
and wallet state locally in backend/data/gecko_trade.db across restarts.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

DB_PATH = Path(__file__).resolve().parent / "data" / "gecko_trade.db"


class GeckoDatabase:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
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
                """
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
            # Keep DB compact (latest 500 points)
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

    def stats(self) -> Dict[str, Any]:
        with self._conn() as conn:
            t_count = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
            e_count = conn.execute("SELECT COUNT(*) FROM equity_points").fetchone()[0]
        return {
            "engine": "sqlite3",
            "db_file": str(self.db_path.name),
            "saved_trades": t_count,
            "equity_points": e_count,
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
                """
            )
