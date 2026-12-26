"""
Gecko Trade — Out-of-Sample Hive Mind Weight Evaluator (Phase 3).
Strict rule: agent weights ONLY change from logged, chronologically unseen
(out-of-sample) results — NEVER blindly after a single trade.
News weight only increases above baseline when logged OOS data proves news helps.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

BASELINE_WEIGHTS: Dict[str, float] = {
    "chart": 0.50,
    "news": 0.25,
    "macro": 0.25,
}
MIN_TOTAL_RESOLVED = 30
MIN_OOS_SAMPLES = 12
MIN_WEIGHT = 0.08
MAX_WEIGHT = 0.72
FLAT_MOVE_THRESHOLD_PCT = 0.05  # Ignore micro noise <0.05% when judging direction


def _normalize(weights: Dict[str, float]) -> Dict[str, float]:
    clamped = {k: max(MIN_WEIGHT, min(MAX_WEIGHT, float(weights.get(k, BASELINE_WEIGHTS[k])))) for k in BASELINE_WEIGHTS}
    total = sum(clamped.values()) or 1.0
    return {k: round(v / total, 4) for k, v in clamped.items()}


def _directional_accuracy(rows: List[Dict[str, Any]], scores_fn) -> Tuple[Optional[float], int]:
    hits = 0
    total = 0
    for r in rows:
        ret = float(r.get("outcome_ret_pct") or 0.0)
        if abs(ret) < FLAT_MOVE_THRESHOLD_PCT:
            continue
        sc = float(scores_fn(r))
        if abs(sc) < 8.0:
            continue
        total += 1
        if (sc > 0 and ret > 0) or (sc < 0 and ret < 0):
            hits += 1
    if total == 0:
        return None, 0
    return round((hits / total) * 100.0, 2), total


def _combo_score(row: Dict[str, Any], w: Dict[str, float], include_news: bool = True) -> float:
    cw = w["chart"] * float(row.get("chart_trust") if row.get("chart_trust") is not None else 1.0)
    mw = w["macro"] * float(row.get("macro_trust") if row.get("macro_trust") is not None else 1.0)
    nw = (w["news"] * float(row.get("news_trust") if row.get("news_trust") is not None else 1.0)) if include_news else 0.0
    denom = (cw + mw + nw) or 1.0
    return (
        float(row.get("chart_score") or 0.0) * cw
        + float(row.get("macro_score") or 0.0) * mw
        + float(row.get("news_score") or 0.0) * nw
    ) / denom


def resolve_pending_outcomes(
    db: Any,
    candles_by_asset: Dict[str, List[Dict[str, Any]]],
    horizon_candles: int = 4,
) -> int:
    """
    Resolve unresolved logged agent votes strictly using FUTURE candles
    (candle_ts_ms < future_candle_ts_ms) so there is zero look-ahead bias.
    """
    pending = db.load_unresolved_votes(limit=300)
    resolved_count = 0
    for row in pending:
        aid = row["asset_id"]
        candles = candles_by_asset.get(aid) or []
        if not candles:
            continue
        vote_ts = int(row["candle_ts_ms"])
        later = [c for c in candles if int(c["t"]) > vote_ts]
        if len(later) < horizon_candles:
            continue
        target_bar = later[horizon_candles - 1]
        entry_price = float(row["price"])
        if entry_price <= 0:
            continue
        out_price = float(target_bar["c"])
        ret_pct = ((out_price - entry_price) / entry_price) * 100.0
        db.resolve_vote_outcome(int(row["id"]), int(target_bar["t"]), out_price, round(ret_pct, 4))
        resolved_count += 1
    return resolved_count


class HiveWeightManager:
    def __init__(self, db: Any = None) -> None:
        self.db = db
        self.weights: Dict[str, float] = dict(BASELINE_WEIGHTS)
        self.source: str = "baseline"
        self.oos_samples: int = 0
        self.last_eval: Dict[str, Any] = {
            "applied": False,
            "source": "baseline",
            "reason": f"Baseline active — needs {MIN_TOTAL_RESOLVED}+ resolved logged decisions ({MIN_OOS_SAMPLES}+ unseen OOS).",
        }
        self._load()

    def _load(self) -> None:
        if not self.db:
            return
        saved = self.db.load_kv("hive_weights")
        if isinstance(saved, dict) and isinstance(saved.get("weights"), dict):
            self.weights = _normalize(saved["weights"])
            self.source = str(saved.get("source") or "baseline")
            self.oos_samples = int(saved.get("oos_samples") or 0)
            if isinstance(saved.get("last_eval"), dict):
                self.last_eval = saved["last_eval"]

    def _persist(self) -> None:
        if not self.db:
            return
        self.db.save_kv(
            "hive_weights",
            {
                "weights": self.weights,
                "source": self.source,
                "oos_samples": self.oos_samples,
                "last_eval": self.last_eval,
            },
        )

    def evaluate_and_maybe_update(self) -> Dict[str, Any]:
        """
        Strict chronological 60% train / 40% unseen test split.
        Updates live weights ONLY when candidate weights beat baseline on the unseen test slice.
        """
        if not self.db:
            return self.summary()
        rows = self.db.load_resolved_votes(limit=1000)
        n = len(rows)
        if n < MIN_TOTAL_RESOLVED:
            msg = f"Insufficient logged outcomes ({n}/{MIN_TOTAL_RESOLVED}) — keeping baseline weights."
            self.last_eval = {"applied": False, "source": self.source, "train_n": 0, "oos_n": 0, "reason": msg}
            return self.summary()

        split = int(n * 0.60)
        train = rows[:split]
        oos = rows[split:]
        if len(oos) < MIN_OOS_SAMPLES:
            msg = f"Unseen OOS slice too small ({len(oos)}/{MIN_OOS_SAMPLES}) — keeping current weights."
            self.last_eval = {"applied": False, "source": self.source, "train_n": len(train), "oos_n": len(oos), "reason": msg}
            return self.summary()

        # Fit candidate weights strictly on train split using each agent's directional edge above 50%
        agent_cols = {"chart": "chart_score", "news": "news_score", "macro": "macro_score"}
        raw_cand: Dict[str, float] = {}
        train_stats: Dict[str, Any] = {}
        oos_agent_stats: Dict[str, Any] = {}
        for ag, col in agent_cols.items():
            tr_acc, tr_cnt = _directional_accuracy(train, lambda r, c=col: r[c])
            oo_acc, oo_cnt = _directional_accuracy(oos, lambda r, c=col: r[c])
            train_stats[ag] = {"acc_pct": tr_acc, "n": tr_cnt}
            oos_agent_stats[ag] = {"acc_pct": oo_acc, "n": oo_cnt}
            edge = ((tr_acc - 50.0) / 50.0) if (tr_acc is not None and tr_cnt >= 6) else 0.0
            raw_cand[ag] = max(MIN_WEIGHT, BASELINE_WEIGHTS[ag] + edge * 0.45)

        # Check specifically on UNSEEN OOS data whether adding news improves combined accuracy
        oos_with_news, _ = _directional_accuracy(oos, lambda r: _combo_score(r, BASELINE_WEIGHTS, include_news=True))
        oos_no_news, _ = _directional_accuracy(oos, lambda r: _combo_score(r, BASELINE_WEIGHTS, include_news=False))
        news_helps = bool(
            oos_with_news is not None and oos_no_news is not None and oos_with_news > oos_no_news + 1.0
        )
        if not news_helps:
            # Cap news at or below baseline when OOS does not prove it helps
            raw_cand["news"] = min(raw_cand["news"], 0.15)

        cand = _normalize(raw_cand)
        oos_base_acc, oos_base_n = _directional_accuracy(oos, lambda r: _combo_score(r, self.weights, include_news=True))
        oos_cand_acc, _ = _directional_accuracy(oos, lambda r: _combo_score(r, cand, include_news=True))

        improved = bool(
            oos_cand_acc is not None
            and oos_base_acc is not None
            and oos_cand_acc >= oos_base_acc + 2.0
            and oos_cand_acc >= 52.0
        )
        if improved:
            self.weights = cand
            self.source = "oos_calibrated"
            self.oos_samples = len(oos)
            reason = (
                f"Updated from OOS proof ({len(oos)} unseen): {oos_base_acc:.1f}% → {oos_cand_acc:.1f}%"
                + (" (news helped OOS)" if news_helps else " (news capped — not proven OOS)")
            )
        else:
            reason = (
                f"Kept {self.source} weights: candidate {oos_cand_acc}% did not beat current {oos_base_acc}% "
                f"by >=2pp on {len(oos)} unseen decisions"
                + ("" if news_helps else " (news not proven OOS)")
            )

        self.db.record_weight_audit(
            applied=improved,
            source=self.source,
            train_n=len(train),
            oos_n=len(oos),
            oos_baseline_acc=oos_base_acc,
            oos_candidate_acc=oos_cand_acc,
            news_helps=news_helps,
            weights=self.weights,
            reason=reason,
        )
        self.last_eval = {
            "applied": improved,
            "source": self.source,
            "train_n": len(train),
            "oos_n": len(oos),
            "oos_baseline_acc": oos_base_acc,
            "oos_candidate_acc": oos_cand_acc,
            "oos_directional_n": oos_base_n,
            "news_helps_oos": news_helps,
            "train_agents": train_stats,
            "oos_agents": oos_agent_stats,
            "reason": reason,
        }
        self._persist()
        return self.summary()

    def summary(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "weights": dict(self.weights),
            "weights_pct": {k: round(v * 100.0, 1) for k, v in self.weights.items()},
            "oos_samples": self.oos_samples,
            "min_total_required": MIN_TOTAL_RESOLVED,
            "min_oos_required": MIN_OOS_SAMPLES,
            "last_eval": self.last_eval,
        }
