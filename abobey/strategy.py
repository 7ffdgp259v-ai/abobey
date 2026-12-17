"""Strategiya: trendga ergashish (EMA kesishuvi) + RSI filtri + ATR asosidagi stop. Faqat long (spot)."""
from __future__ import annotations

from dataclasses import dataclass

from .config import StrategyConfig
from .indicators import atr, ema, rsi
from .market import Candle


@dataclass
class Signal:
    action: str            # "buy" | "exit" | "hold"
    price: float
    stop: float | None = None
    target: float | None = None
    reason: str = ""


class TrendStrategy:
    def __init__(self, cfg: StrategyConfig):
        self.cfg = cfg

    @property
    def warmup(self) -> int:
        return max(self.cfg.slow_ema, self.cfg.rsi_period, self.cfg.atr_period) + 2

    def evaluate(self, candles: list[Candle], in_position: bool) -> Signal:
        c = self.cfg
        closes = [x.close for x in candles]
        price = closes[-1]
        if len(candles) < self.warmup:
            return Signal("hold", price, reason="ma'lumot yetarli emas")
        f = ema(closes, c.fast_ema)
        s = ema(closes, c.slow_ema)
        r = rsi(closes, c.rsi_period)[-1]
        a = atr([x.high for x in candles], [x.low for x in candles], closes, c.atr_period)[-1]
        trend_up = f[-1] > s[-1]
        crossed_up = f[-2] <= s[-2] and trend_up
        if in_position:
            if not trend_up:
                return Signal("exit", price, reason="trend pasayishga o'tdi (EMA)")
            return Signal("hold", price, reason="pozitsiya ushlab turiladi")
        if crossed_up and c.rsi_min_entry <= r <= c.rsi_max_entry and a:
            stop = price - c.atr_stop_mult * a
            target = price + c.reward_risk * (price - stop)
            return Signal("buy", price, stop, target, f"EMA{c.fast_ema}>EMA{c.slow_ema}, RSI={r:.0f}")
        return Signal("hold", price, reason="kirish sharti yo'q")
