"""Brokerlar. PaperBroker — virtual pul bilan savdo. Real savdo ataylab amalga oshirilmagan."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Position:
    symbol: str
    qty: float
    entry: float
    stop: float
    target: float
    opened_ts: int
    reason: str = ""


class PaperBroker:
    def __init__(self, cash: float, fee_pct: float = 0.1, slippage_pct: float = 0.05):
        self.cash = cash
        self.fee = fee_pct / 100
        self.slip = slippage_pct / 100
        self.positions: dict[str, Position] = {}
        self.last_prices: dict[str, float] = {}

    def equity(self) -> float:
        return self.cash + sum(p.qty * self.last_prices.get(s, p.entry) for s, p in self.positions.items())

    def mark(self, symbol: str, price: float) -> None:
        self.last_prices[symbol] = price

    def buy(self, symbol: str, qty: float, price: float, stop: float, target: float, ts: int, reason: str = "") -> Position:
        fill = price * (1 + self.slip)
        cost = qty * fill * (1 + self.fee)
        if cost > self.cash:
            raise ValueError("pul yetarli emas")
        self.cash -= cost
        pos = Position(symbol, qty, fill, stop, target, ts, reason)
        self.positions[symbol] = pos
        self.last_prices[symbol] = price
        return pos

    def sell(self, symbol: str, price: float) -> tuple[Position, float, float]:
        pos = self.positions.pop(symbol)
        fill = price * (1 - self.slip)
        proceeds = pos.qty * fill * (1 - self.fee)
        self.cash += proceeds
        pnl = proceeds - pos.qty * pos.entry * (1 + self.fee)
        return pos, fill, pnl


class LiveBroker:  # pragma: no cover
    """Real pul bilan savdo. Prototipda ataylab o'chirilgan."""

    def __init__(self, *_, **__):
        raise RuntimeError(
            "Real savdo o'chirilgan. Avval kamida 1-3 oy paper trading natijalarini tahlil qiling, "
            "keyin alohida xavfsizlik tekshiruvi bilan yoqiladi."
        )
