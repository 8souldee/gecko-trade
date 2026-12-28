"""
Gecko Trade — 24/7 Autonomous AI Trading Engine.
Manages entries, exits, trailing stop-loss, AI reversal exits, loss cooldown,
max daily loss guard, paper wallet, equity curve, and decision journal.
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from angel_one import AngelOneConnector
from database import GeckoDatabase
from hive.judge import evaluate_hive_mind
from hive.weight_optimizer import HiveWeightManager, resolve_pending_outcomes
from indicators import compute_micro_and_outlook
from learner import SelfLearner
from market_calendar import get_market_status
from market_data import ASSET_MAP, ASSETS, MarketDataStore
from news_macro import MacroNewsManager
from scheduler import AlertDispatcher, EngineScheduler, make_trade_idempotency_key
from trading.cost_model import compute_round_trip_costs, simulate_option_pnl
from trading.risk_manager import calculate_position_size, check_ist_rollover, compute_trailing_stop, today_ist


def now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


class GeckoEngine:
    def __init__(
        self,
        db_path: Optional[Path] = None,
        global_indices_fetcher: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.db = GeckoDatabase(db_path=db_path)
        self.angel = AngelOneConnector()
        self.market = MarketDataStore(db=self.db)
        self.news = MacroNewsManager(db=self.db)
        self.learner = SelfLearner()
        self.hive_weights = HiveWeightManager(db=self.db)
        self.scheduler = EngineScheduler(db=self.db)
        self.alert_dispatcher = AlertDispatcher(dedup_window_sec=600)
        self._global_indices_fetcher = global_indices_fetcher
        self.global_indices: Optional[Dict[str, Any]] = None
        self.global_indices_ts: float = 0.0
        self._last_logged_candle_ts: Dict[str, int] = {}

        self.selected_asset_id: str = "BTCUSDT"
        self.timeframe: str = "1m"
        self.cycle_count: int = self.scheduler.restored_cycle_count
        self.phase: str = "AUTONOMOUS · SCANNING"

        # Risk & Bot Config (restored from SQLite if present)
        default_config: Dict[str, Any] = {
            "auto_decide": True,
            "auto_rotate": False,
            "min_confidence": 65,
            "position_size_pct": 25,
            "risk_per_trade_pct": 1.0,
            "sim_leverage": 1.0,
            "max_daily_loss": 6000.0,
            "cooldown_cycles": 3,
            "trailing_sl": True,
            "reversal_exit": True,
        }
        saved_cfg = self.db.load_kv("config")
        self.config: Dict[str, Any] = {**default_config, **(saved_cfg if isinstance(saved_cfg, dict) else {})}

        # Paper Wallet (restored from SQLite)
        wallet_state = self.db.load_kv("wallet", {})
        self.cash: float = float(wallet_state.get("cash", 100000.0))
        self.day_ist: str = str(wallet_state.get("day_ist") or today_ist())
        self.day_start_equity: float = float(wallet_state.get("day_start_equity", self.cash))
        self.peak_equity: float = float(wallet_state.get("peak_equity", self.cash))
        self.max_drawdown_pct: float = float(wallet_state.get("max_drawdown_pct", 0.0))
        self.kill_switch: bool = bool(wallet_state.get("kill_switch", False))
        self.cooldown_left: int = int(wallet_state.get("cooldown_left", 0))
        self.wins: int = int(wallet_state.get("wins", 0))
        self.losses: int = int(wallet_state.get("losses", 0))
        self.open_pos: Optional[Dict[str, Any]] = self.db.load_open_position()
        self.closed_trades: List[Dict[str, Any]] = self.db.load_trades(40)
        self.equity_curve: List[float] = self.db.load_equity_curve(100)
        self.journal: List[Dict[str, str]] = self.db.load_journal(40)
        self.alerts: List[Dict[str, str]] = self.db.load_alerts(20)
        if self.angel.configured:
            self.angel.connect()
        if self.scheduler.recovered_from_restart:
            clean_txt = "clean restart" if self.scheduler.was_clean_shutdown else "unclean crash/sleep recovery"
            self.log("SYS", f"Recovered ({clean_txt}, downtime {self.scheduler.downtime_sec:.0f}s, resumed cycle #{self.cycle_count}).")
        else:
            self.log("SYS", "Gecko Trade v9.7 Phase 5 booted — 24h scheduler, idempotency & alerts active.")
        self.scheduler.heartbeat(self.cycle_count)

    async def refresh_global_indices_if_stale(self, ttl_sec: int = 60) -> None:
        if self.global_indices and (time.time() - self.global_indices_ts) < ttl_sec:
            return
        try:
            fetcher = self._global_indices_fetcher
            if fetcher is None:
                from proxy_routes import fetch_global_indices_live
                fetcher = fetch_global_indices_live
            self.global_indices = await fetcher()
            self.global_indices_ts = time.time()
        except Exception as exc:
            if not self.global_indices:
                self.global_indices = {"status": "offline", "live_count": 0, "total": 11, "indices": [], "error": str(exc)[:120]}
            self.global_indices_ts = time.time()

    def _save_wallet(self) -> None:
        self.db.save_kv(
            "wallet",
            {
                "cash": self.cash,
                "day_ist": self.day_ist,
                "day_start_equity": self.day_start_equity,
                "peak_equity": self.peak_equity,
                "max_drawdown_pct": self.max_drawdown_pct,
                "kill_switch": self.kill_switch,
                "cooldown_left": self.cooldown_left,
                "wins": self.wins,
                "losses": self.losses,
            },
        )

    def log(self, tag: str, msg: str) -> None:
        ts = now_hms()
        self.journal.insert(0, {"time": ts, "type": tag, "msg": msg})
        if len(self.journal) > 50:
            self.journal.pop()
        self.db.add_journal(ts, tag, msg)

    def add_alert(self, level: str, asset_name: str, msg: str) -> bool:
        if not self.alert_dispatcher.should_emit(level, asset_name, msg):
            return False
        ts = now_hms()
        self.alerts.insert(0, {"time": ts, "level": level, "asset": asset_name, "msg": msg})
        if len(self.alerts) > 25:
            self.alerts.pop()
        self.db.add_alert(ts, level, asset_name, msg)
        return True

    def mark_clean_shutdown(self) -> None:
        self.scheduler.mark_clean_shutdown(self.cycle_count)

    def engine_status(self) -> Dict[str, Any]:
        ms = get_market_status()
        st = self.scheduler.status(ms, self.cycle_count)
        return {
            **st,
            "phase": self.phase,
            "open_position": bool(self.open_pos),
            "kill_switch": self.kill_switch,
            "trade_intents_claimed": self.db.count_trade_intents(),
            "alerts_suppressed_duplicates": self.alert_dispatcher.suppressed_count,
            "alerts_push_configured": self.alert_dispatcher.push_configured,
            "alerts_push_sent": self.alert_dispatcher.push_sent_count,
            "alerts_push_failed": self.alert_dispatcher.push_failed_count,
            "is_holiday": bool(ms.get("is_holiday")),
            "banner": ms.get("banner") or "",
        }

    def analyze_asset(self, asset_id: str, now_ts: Optional[float] = None) -> Dict[str, Any]:
        asset = ASSET_MAP[asset_id]
        macro = self.news.compute_macro_score(asset)
        candles = self.market.candles[asset_id]
        mode = self.market.feed_mode[asset_id]
        err = self.market.last_error[asset_id]
        m_status = get_market_status()

        if not candles:
            offline_micro = {
                "rsi": None, "adx": None, "atr": 0.0, "atr_pct": 0.0,
                "supertrend_dir": "OFFLINE", "supertrend_flipped": False,
                "trend_score": 0, "momentum_score": 0, "mtf_score": 0, "flow_score": 0,
                "trend_quality": "OFFLINE", "taker_buy_pct": 0,
                "pivots": {"P": 0}, "support": 0, "resistance": 0, "vwap": 0, "fib": {"0.618": 0},
            }
            hive = evaluate_hive_mind(
                asset=asset,
                candles=[],
                feed_mode=mode,
                last_error=err,
                micro=offline_micro,
                news_items=self.news.items,
                live_rss_ok=self.news.live_rss_ok,
                news_error=self.news.last_error,
                global_indices=self.global_indices,
                market_status=m_status,
                weights=self.hive_weights.weights,
                weight_source=self.hive_weights.source,
                oos_samples=self.hive_weights.oos_samples,
                kill_switch=self.kill_switch,
                cooldown_left=self.cooldown_left,
                now_ts=now_ts,
            )
            return {
                "asset": asset,
                "feed_mode": mode,
                "last_error": err,
                "last": 0.0,
                "change_pct": 0.0,
                "signal": "WAIT",
                "raw_chart_signal": "WAIT",
                "grade": "OFFLINE",
                "confidence": 0,
                "atm_strike": 0,
                "micro_score": 0.0,
                "macro_score": macro["score"],
                "candles": [],
                "macro": macro,
                "micro": offline_micro,
                "outlook": {"headline": err or "Offline — waiting for live data", "vol_regime": "OFFLINE", "macro_regime": macro["regime"], "invalidation": "Retry live feed"},
                "hive_mind": hive,
            }

        flow = self.market.flow_ratio[asset_id]
        result = compute_micro_and_outlook(
            candles=candles,
            asset=asset,
            macro_score=macro["score"],
            macro_regime=macro["regime"],
            flow_ratio=flow,
            weights=self.learner.weights,
        )
        hive = evaluate_hive_mind(
            asset=asset,
            candles=candles,
            feed_mode=mode,
            last_error=err,
            micro=result["micro"],
            news_items=self.news.items,
            live_rss_ok=self.news.live_rss_ok,
            news_error=self.news.last_error,
            global_indices=self.global_indices,
            market_status=m_status,
            weights=self.hive_weights.weights,
            weight_source=self.hive_weights.source,
            oos_samples=self.hive_weights.oos_samples,
            kill_switch=self.kill_switch,
            cooldown_left=self.cooldown_left,
            now_ts=now_ts,
        )
        raw_chart_signal = result["signal"]
        # Judge decision governs live signal; unclamped conviction replaces old 52-74% clamp
        result["raw_chart_signal"] = raw_chart_signal
        result["signal"] = hive["signal"]
        result["confidence"] = int(round(hive["conviction"]))
        if hive["vetoed"] or hive["signal"] == "WAIT":
            result["grade"] = "VETO" if hive["vetoed"] else "NO-TRADE"
        elif hive["conviction"] >= 50 and hive["composite_trust"] >= 70:
            result["grade"] = "A"
        elif hive["conviction"] >= 32 and hive["composite_trust"] >= 55:
            result["grade"] = "B"
        else:
            result["grade"] = "C"

        sess_open = candles[0]["o"]
        chg_pct = ((result["last"] - sess_open) / sess_open) * 100.0 if sess_open else 0.0
        return {
            "asset": asset,
            "feed_mode": mode,
            "last_error": err,
            "change_pct": round(chg_pct, 2),
            "candles": candles[-70:],
            "macro": macro,
            "hive_mind": hive,
            **result,
        }

    def scanner_snapshot(self) -> List[Dict[str, Any]]:
        rows = []
        for a in ASSETS:
            res = self.analyze_asset(a["id"])
            hive = res.get("hive_mind") or {}
            rows.append({
                "id": a["id"],
                "name": a["name"],
                "cat": a["cat"],
                "country": a["country"],
                "cur": a["cur"],
                "dec": a["dec"],
                "feed_mode": res["feed_mode"],
                "last_error": res.get("last_error"),
                "last": res["last"],
                "change_pct": res["change_pct"],
                "signal": res["signal"],
                "hive_decision": hive.get("decision", "WAIT"),
                "composite_trust": hive.get("composite_trust", 0.0),
                "vetoed": bool(hive.get("vetoed", False)),
                "grade": res["grade"],
                "atm_strike": res["atm_strike"],
                "confidence": res["confidence"],
                "micro_score": res["micro_score"],
                "macro_score": res["macro_score"],
                "rsi": res["micro"]["rsi"],
                "adx": res["micro"]["adx"],
                "supertrend_dir": res["micro"]["supertrend_dir"],
                "vol_regime": res["outlook"]["vol_regime"],
            })
        rows.sort(key=lambda r: (0 if r["signal"] == "WAIT" else r["confidence"]), reverse=True)
        return rows

    def enter_position(self, asset_id: str, side: str, source: str = "AI Auto") -> Dict[str, Any]:
        a = self.analyze_asset(asset_id)
        if not a.get("candles") or a["last"] <= 0:
            self.log("SKIP", f"Skipped {asset_id} {side}: feed offline ({a.get('last_error') or 'no live candles'})")
            return {}
        candle_ts_ms = int(a["candles"][-1]["t"])
        if source != "Manual":
            idem_key = make_trade_idempotency_key(asset_id, side, candle_ts_ms, source)
            if not self.db.claim_trade_intent(idem_key, asset_id, side, candle_ts_ms, source):
                self.log("SKIP", f"Blocked duplicate auto-trade intent for {asset_id} {side} @ bar {candle_ts_ms}")
                return {}
        if self.open_pos is not None:
            self.exit_position("Flip")
        asset = a["asset"]
        entry = a["last"]
        atr = float(a["micro"]["atr"] or 0.0)
        risk_unit = max(atr * 1.5, entry * 0.0025)
        target = entry - risk_unit * 2.0 if side == "PE" else entry + risk_unit * 2.0
        sl = entry + risk_unit if side == "PE" else entry - risk_unit
        sizing = calculate_position_size(
            equity=self.cash,
            entry=entry,
            stop_loss=sl,
            risk_per_trade_pct=float(self.config.get("risk_per_trade_pct", 1.0)),
            max_position_pct=float(self.config.get("position_size_pct", 25.0)),
        )
        strike = f"{a['atm_strike']} {side}"
        self.open_pos = {
            "asset_id": asset_id,
            "asset_name": asset["name"],
            "cur": asset["cur"],
            "dec": asset["dec"],
            "side": side,
            "strike": strike,
            "entry": entry,
            "entry_ts_ms": int(a["candles"][-1]["t"]),
            "target": round(target, asset["dec"]),
            "sl": round(sl, asset["dec"]),
            "init_sl": round(sl, asset["dec"]),
            "trailed": False,
            "notional": sizing["notional"],
            "qty": sizing["qty"],
            "risk_amount": sizing["risk_amount"],
            "atr_pct": float(a["micro"].get("atr_pct") or 0.5),
            "unrealized": 0.0,
            "pnl_label": "SIMULATED_UNDERLYING_LINEAR (not real option premium)",
            "confidence": a["confidence"],
            "source": source,
            "time": now_hms(),
            "entry_factors": {
                "trend": a["micro"]["trend_score"],
                "momentum": a["micro"]["momentum_score"],
                "mtf": a["micro"]["mtf_score"],
                "flow": a["micro"]["flow_score"],
                "macro": a["macro_score"],
            },
        }
        est_costs = compute_round_trip_costs(sizing["notional"], asset)
        self.db.save_open_position(self.open_pos)
        self.log(
            side,
            f"[{source}] Paper {asset['name']} {strike} @ {asset['cur']}{entry} | "
            f"Notional {sizing['notional']:.0f} (risk {sizing['risk_amount']:.0f}, est cost {est_costs['total_cost']:.0f})",
        )
        if sizing["risk_amount"] > 0 and est_costs["total_cost"] >= sizing["risk_amount"] * 0.5:
            self.log(
                "RISK",
                f"Fee drag alert: round-trip cost ({est_costs['total_cost']:.0f}) is "
                f"{(est_costs['total_cost'] / sizing['risk_amount']) * 100:.0f}% of 1R risk ({sizing['risk_amount']:.0f})!",
            )
        return self.open_pos

    def exit_position(self, reason: str = "Manual") -> Optional[Dict[str, Any]]:
        if self.open_pos is None:
            return None
        pos = self.open_pos
        asset = ASSET_MAP[pos["asset_id"]]
        cs = self.market.candles[pos["asset_id"]]
        if not cs:
            self.log("SKIP", f"Cannot price exit for {pos['asset_id']} while offline")
            return None
        cur_price = cs[-1]["c"]
        move_pct = (cur_price - pos["entry"]) / pos["entry"] if pos["entry"] else 0.0
        direction = 1.0 if pos["side"] == "CE" else -1.0
        lev = float(self.config.get("sim_leverage", 1.0))
        gross_pnl = pos["notional"] * move_pct * direction * lev
        costs = compute_round_trip_costs(pos["notional"], asset)
        net_pnl = gross_pnl - costs["total_cost"]

        risk_amt = max(1.0, float(pos.get("risk_amount") or (pos["notional"] * 0.01)))
        r_mult = round(net_pnl / risk_amt, 2)
        bars_held = sum(1 for c in cs if int(c["t"]) > int(pos.get("entry_ts_ms") or 0))
        opt_sim = simulate_option_pnl(
            entry_price=float(pos["entry"]),
            exit_price=float(cur_price),
            side=pos["side"],
            bars_held=bars_held,
            bar_minutes=1 if self.timeframe == "1m" else 5 if self.timeframe == "5m" else 15 if self.timeframe == "15m" else 60,
            atr_pct=float(pos.get("atr_pct") or 0.5),
            notional_budget=float(pos["notional"]),
        )
        opt_costs = compute_round_trip_costs(pos["notional"], asset, is_option_premium=True)
        opt_net = round(opt_sim["gross_pnl"] - opt_costs["total_cost"], 2)

        self.cash += net_pnl
        if net_pnl >= 0:
            self.wins += 1
        else:
            self.losses += 1
            self.cooldown_left = int(self.config["cooldown_cycles"])

        self.log("LEARN", "Trade recorded — Hive Mind weights update ONLY from >=30 logged out-of-sample outcomes.")

        trade = {
            "time": now_hms(),
            "asset": pos["asset_name"],
            "contract": pos["strike"],
            "reason": reason,
            "pnl": round(net_pnl, 2),
            "gross_pnl": round(gross_pnl, 2),
            "fees_taxes": round(costs["brokerage"] + costs["taxes"], 2),
            "slippage": round(costs["slippage"], 2),
            "r_multiple": r_mult,
            "pnl_label": f"SIMULATED_UNDERLYING_{lev:.1f}x (not real option chain)",
            "sim_option_net_pnl": opt_net,
            "sim_option_label": "SIMULATED_OPTIONS_MODEL",
        }
        self.closed_trades.insert(0, trade)
        self.closed_trades = self.closed_trades[:40]
        self.db.add_trade(trade)
        self.db.save_open_position(None)
        self._save_wallet()
        self.log(
            "WIN" if net_pnl >= 0 else "LOSS",
            f"Closed {pos['asset_name']} {pos['strike']} ({reason}) | "
            f"Gross {gross_pnl:+.0f} - Costs {costs['total_cost']:.0f} = Net {net_pnl:+.0f} ({r_mult:+.2f}R) | "
            f"SimOpt {opt_net:+.0f}",
        )
        self.open_pos = None
        return trade

    async def step(self) -> Dict[str, Any]:
        self.cycle_count += 1
        rolled, new_day, new_start_eq, reset_ks = check_ist_rollover(self.day_ist, self.cash)
        if rolled:
            self.day_ist = new_day
            self.day_start_equity = new_start_eq
            if reset_ks:
                self.kill_switch = False
            self._save_wallet()
            self.log("SYS", f"New IST day ({new_day}) — daily loss counter reset.")

        ms_now = get_market_status()
        plan = self.scheduler.plan_cycle(
            selected_asset_id=self.selected_asset_id,
            assets=ASSETS,
            market_status=ms_now,
            cycle_count=self.cycle_count,
        )
        if plan["poll_news"]:
            await self.news.refresh_if_stale(ttl_sec=180)
        if plan["poll_global_indices"]:
            await self.refresh_global_indices_if_stale(ttl_sec=60)
        targets = list(plan["targets"])
        empty_aids = [a["id"] for a in ASSETS if len(self.market.candles[a["id"]]) == 0 and a["id"] not in targets]
        if empty_aids:
            targets.extend(empty_aids[:2])
        for aid in targets:
            await self.market.refresh_asset(aid, interval=self.timeframe)

        # Resolve previously logged Hive votes strictly using future candles (zero look-ahead)
        resolve_pending_outcomes(self.db, self.market.candles, horizon_candles=4)

        # Manage open position (skip pricing if asset has no real candles yet)
        if self.open_pos is not None and self.market.candles[self.open_pos["asset_id"]]:
            pos = self.open_pos
            asset = ASSET_MAP[pos["asset_id"]]
            cur_price = self.market.candles[pos["asset_id"]][-1]["c"]
            move_pct = (cur_price - pos["entry"]) / pos["entry"] if pos["entry"] else 0.0
            direction = 1.0 if pos["side"] == "CE" else -1.0
            lev = float(self.config.get("sim_leverage", 1.0))
            pos["unrealized"] = round(pos["notional"] * move_pct * direction * lev, 2)

            # Trailing Stop-Loss (tightens only, persisted to SQLite)
            if self.config["trailing_sl"]:
                new_sl, changed = compute_trailing_stop(
                    side=pos["side"],
                    entry=float(pos["entry"]),
                    init_sl=float(pos["init_sl"]),
                    current_sl=float(pos["sl"]),
                    cur_price=float(cur_price),
                    dec=asset["dec"],
                )
                if changed:
                    pos["sl"] = new_sl
                    pos["trailed"] = True
                    self.db.save_open_position(pos)
                    self.log("TRAIL", f"Trailed {pos['asset_name']} {pos['strike']} SL to {asset['cur']}{pos['sl']}")

            self.phase = f"MANAGING {pos['strike']}"
            p_analysis = self.analyze_asset(pos["asset_id"])
            if pos["side"] == "CE" and cur_price >= pos["target"]:
                self.exit_position("TP Hit")
            elif pos["side"] == "PE" and cur_price <= pos["target"]:
                self.exit_position("TP Hit")
            elif pos["side"] == "CE" and cur_price <= pos["sl"]:
                self.exit_position("Trail SL" if pos["trailed"] else "SL Hit")
            elif pos["side"] == "PE" and cur_price >= pos["sl"]:
                self.exit_position("Trail SL" if pos["trailed"] else "SL Hit")
            elif (
                self.config["auto_decide"]
                and self.config["reversal_exit"]
                and p_analysis["signal"] != "WAIT"
                and p_analysis["signal"] != pos["side"]
                and p_analysis["confidence"] >= self.config["min_confidence"] + 4
            ):
                self.exit_position("AI Reversal")
        else:
            if self.kill_switch:
                self.phase = "RISK GUARD PAUSED"
            elif self.cooldown_left > 0:
                self.cooldown_left -= 1
                self.phase = f"COOLDOWN ({self.cooldown_left})"
            elif self.config["auto_decide"]:
                cand_id = self.selected_asset_id
                if self.config["auto_rotate"]:
                    snap = self.scanner_snapshot()
                    if snap and snap[0]["signal"] != "WAIT" and snap[0]["confidence"] >= self.config["min_confidence"]:
                        cand_id = snap[0]["id"]
                        if cand_id != self.selected_asset_id:
                            self.selected_asset_id = cand_id
                            self.log("SCAN", f"Auto-switched focus to {ASSET_MAP[cand_id]['name']}")
                a = self.analyze_asset(cand_id)
                if a["signal"] != "WAIT" and a["confidence"] >= self.config["min_confidence"]:
                    self.enter_position(cand_id, a["signal"], source="AI Auto")
                else:
                    self.phase = "AUTONOMOUS · SCANNING"
            else:
                self.phase = "MANUAL WATCH MODE"

        # Track Equity & Drawdown
        eq = self.cash + (self.open_pos["unrealized"] if self.open_pos else 0.0)
        self.equity_curve.append(round(eq, 2))
        if len(self.equity_curve) > 100:
            self.equity_curve.pop(0)
        if self.cycle_count % 3 == 0:
            self.db.add_equity_point(eq)
        if eq > self.peak_equity:
            self.peak_equity = eq
        dd = ((self.peak_equity - eq) / self.peak_equity) * 100.0 if self.peak_equity else 0.0
        if dd > self.max_drawdown_pct:
            self.max_drawdown_pct = dd

        if not self.kill_switch and (self.day_start_equity - self.cash) >= float(self.config["max_daily_loss"]):
            self.kill_switch = True
            if self.open_pos:
                self.exit_position("Max Loss Guard")
            self.log("RISK", f"Daily max loss guard hit (₹{self.config['max_daily_loss']:.0f}) — auto-entries paused.")

        # Fire live alerts (deduplicated + optional external push), log Hive Mind votes, & checkpoint heartbeat
        sel_a = self.analyze_asset(self.selected_asset_id)
        if sel_a["micro"].get("supertrend_flipped"):
            msg = f"Supertrend flipped {sel_a['micro']['supertrend_dir']} @ {sel_a['asset']['cur']}{sel_a['last']}"
            if self.add_alert("FLIP", sel_a["asset"]["name"], msg):
                await self.alert_dispatcher.push_external("FLIP", sel_a["asset"]["name"], msg)
        if sel_a["grade"] == "A" and self.cycle_count % 4 == 0:
            msg = f"High-conviction {sel_a['atm_strike']} {sel_a['signal']} ({sel_a['confidence']})"
            if self.add_alert("A", sel_a["asset"]["name"], msg):
                await self.alert_dispatcher.push_external("A", sel_a["asset"]["name"], msg)

        if sel_a.get("candles") and sel_a["grade"] != "OFFLINE":
            candle_ts_ms = int(sel_a["candles"][-1]["t"])
            if self._last_logged_candle_ts.get(self.selected_asset_id) != candle_ts_ms:
                self._last_logged_candle_ts[self.selected_asset_id] = candle_ts_ms
                self.db.log_agent_votes(
                    asset_id=self.selected_asset_id,
                    timeframe=self.timeframe,
                    candle_ts_ms=candle_ts_ms,
                    price=sel_a["last"],
                    hive_result=sel_a["hive_mind"],
                )
            if self.cycle_count % 5 == 0:
                self.db.log_signal(
                    asset_id=self.selected_asset_id,
                    timeframe=self.timeframe,
                    signal=sel_a["signal"],
                    grade=sel_a["grade"],
                    confidence=sel_a["confidence"],
                    micro_score=sel_a["micro_score"],
                    macro_score=sel_a["macro_score"],
                    price=sel_a["last"],
                    feed_mode=sel_a["feed_mode"],
                    details={"rsi": sel_a["micro"].get("rsi"), "adx": sel_a["micro"].get("adx"), "trust": sel_a["hive_mind"]["composite_trust"]},
                )

        if self.cycle_count % 20 == 0:
            self.hive_weights.evaluate_and_maybe_update()

        self.scheduler.heartbeat(self.cycle_count)
        return self.build_payload()

    def build_payload(self) -> Dict[str, Any]:
        eq = self.cash + (self.open_pos["unrealized"] if self.open_pos else 0.0)
        return {
            "cycle": self.cycle_count,
            "phase": self.phase,
            "selected_asset_id": self.selected_asset_id,
            "timeframe": self.timeframe,
            "live_rss_ok": self.news.live_rss_ok,
            "gemini_enabled": self.news.gemini_enabled,
            "config": self.config,
            "wallet": {
                "equity": round(eq, 2),
                "cash": round(self.cash, 2),
                "pnl": round(eq - 100000.0, 2),
                "wins": self.wins,
                "losses": self.losses,
                "max_dd_pct": round(self.max_drawdown_pct, 2),
                "kill_switch": self.kill_switch,
                "cooldown_left": self.cooldown_left,
                "equity_curve": self.equity_curve,
            },
            "open_pos": self.open_pos,
            "active": self.analyze_asset(self.selected_asset_id),
            "scanner": self.scanner_snapshot(),
            "country_pulse": self.news.country_pulse(),
            "closed_trades": self.closed_trades[:30],
            "journal": self.journal[:30],
            "alerts": self.alerts[:15],
            "market_status": get_market_status(),
            "learning": {
                **self.learner.summary(),
                "mode": "read_only_legacy — live weights governed by hive_weights (OOS only)",
            },
            "hive_weights": self.hive_weights.summary(),
            "engine_24h": self.engine_status(),
            "db_stats": self.db.stats(),
            "broker_status": self.angel.status(),
        }

    def reset_account(self) -> None:
        self.db.clear_all()
        self.cash = 100000.0
        self.day_start_equity = 100000.0
        self.peak_equity = 100000.0
        self.max_drawdown_pct = 0.0
        self.kill_switch = False
        self.cooldown_left = 0
        self.wins = 0
        self.losses = 0
        self.open_pos = None
        self.closed_trades = []
        self.equity_curve = [100000.0]
        self._save_wallet()
        self.db.add_equity_point(100000.0)
        self.log("SYS", "Paper account & SQLite history reset to ₹1,00,000.")
