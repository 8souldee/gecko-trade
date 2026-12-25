"""
Gecko Trade — Self-Learning Adaptive Factor Weight Engine.
Updates factor weights online after every closed trade (Win or Loss),
tracking factor accuracy and persisting learned state locally.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

STATE_FILE = Path(__file__).resolve().parent / "data" / "learning_state.json"

DEFAULT_WEIGHTS: Dict[str, float] = {
    "trend": 0.28,
    "momentum": 0.22,
    "mtf": 0.14,
    "flow": 0.12,
    "macro": 0.24,
}


class SelfLearner:
    def __init__(self) -> None:
        self.weights: Dict[str, float] = dict(DEFAULT_WEIGHTS)
        self.hits: Dict[str, int] = {k: 0 for k in DEFAULT_WEIGHTS}
        self.total: Dict[str, int] = {k: 0 for k in DEFAULT_WEIGHTS}
        self.updates: int = 0
        self.learning_rate: float = 0.035
        self.last_note: str = "Baseline weights active — learning starts after the first closed trade."
        self._load()

    def _load(self) -> None:
        if not STATE_FILE.exists():
            return
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data.get("weights"), dict):
                self.weights = {k: float(data["weights"].get(k, v)) for k, v in DEFAULT_WEIGHTS.items()}
                self._normalize()
            self.hits = {k: int(data.get("hits", {}).get(k, 0)) for k in DEFAULT_WEIGHTS}
            self.total = {k: int(data.get("total", {}).get(k, 0)) for k in DEFAULT_WEIGHTS}
            self.updates = int(data.get("updates", 0))
            self.last_note = str(data.get("last_note", self.last_note))
        except Exception:
            pass

    def _save(self) -> None:
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(
                json.dumps(
                    {
                        "weights": self.weights,
                        "hits": self.hits,
                        "total": self.total,
                        "updates": self.updates,
                        "last_note": self.last_note,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _normalize(self) -> None:
        # Clamp each weight so no single factor dominates or collapses to 0
        for k in self.weights:
            self.weights[k] = max(0.06, min(0.50, self.weights[k]))
        s = sum(self.weights.values()) or 1.0
        for k in self.weights:
            self.weights[k] = self.weights[k] / s

    def learn_from_trade(self, side: str, pnl: float, entry_snapshot: Dict[str, float]) -> str:
        """
        side: 'CE' (bullish bet) or 'PE' (bearish bet)
        entry_snapshot: factor scores (-100..+100) recorded when trade opened
        """
        trade_dir = 1.0 if side == "CE" else -1.0
        won = pnl >= 0
        reward = 1.0 if won else -1.0
        boosted = []
        trimmed = []

        for k in DEFAULT_WEIGHTS:
            score = float(entry_snapshot.get(k, 0.0))
            if abs(score) < 8.0:
                continue  # neutral factor at entry — skip blaming/crediting it
            aligned = (score * trade_dir) > 0
            self.total[k] += 1
            if (aligned and won) or (not aligned and not won):
                self.hits[k] += 1
                self.weights[k] += self.learning_rate * 0.5
                boosted.append(k)
            else:
                self.weights[k] -= self.learning_rate * 0.5 * (1.0 if reward < 0 else 0.7)
                trimmed.append(k)

        self._normalize()
        self.updates += 1
        outcome = "WIN" if won else "LOSS"
        parts = [f"Gen #{self.updates} ({outcome} ₹{pnl:+.0f})"]
        if boosted:
            parts.append(f"boosted {', '.join(boosted)}")
        if trimmed:
            parts.append(f"trimmed {', '.join(trimmed)}")
        self.last_note = " · ".join(parts)
        self._save()
        return self.last_note

    def summary(self) -> Dict[str, Any]:
        accuracy = {}
        for k in DEFAULT_WEIGHTS:
            accuracy[k] = round((self.hits[k] / self.total[k]) * 100.0, 1) if self.total[k] else None
        return {
            "generation": self.updates,
            "weights_pct": {k: round(v * 100.0, 1) for k, v in self.weights.items()},
            "accuracy_pct": accuracy,
            "total_samples": dict(self.total),
            "last_note": self.last_note,
        }

    def reset(self) -> None:
        self.weights = dict(DEFAULT_WEIGHTS)
        self.hits = {k: 0 for k in DEFAULT_WEIGHTS}
        self.total = {k: 0 for k in DEFAULT_WEIGHTS}
        self.updates = 0
        self.last_note = "Weights reset to baseline."
        self._save()
