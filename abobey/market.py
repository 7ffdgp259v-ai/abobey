"""Bozor ma'lumotlari: ccxt orqali ommaviy (API kalitsiz) shamlar yoki oflayn sintetik ma'lumot."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass
class Candle:
    ts: int        # millisekund
    open: float
    high: float
    low: float
    close: float
    volume: float


class CcxtMarketData:
    """Faqat o'qish. Hech qanday API kalit talab qilinmaydi va ishlatilmaydi."""

    def __init__(self, exchange_id: str):
        import ccxt  # ixtiyoriy bog'liqlik

        self.ex = getattr(ccxt, exchange_id)({"enableRateLimit": True})

    def candles(self, symbol: str, timeframe: str, limit: int = 300) -> list[Candle]:
        rows = self.ex.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
        return [Candle(int(r[0]), *map(float, r[1:6])) for r in rows]


class SyntheticMarketData:
    """Internet yo'q paytda sinov uchun: trend + shovqin + rejim almashinuvi bilan narx yo'li."""

    def __init__(self, seed: int = 42, start_price: float = 100.0):
        self.seed = seed
        self.start_price = start_price

    def candles(self, symbol: str, timeframe: str = "1h", limit: int = 1000) -> list[Candle]:
        rnd = random.Random(f"{self.seed}-{symbol}")
        price = self.start_price
        out: list[Candle] = []
        drift = 0.0
        step = 86_400_000 if timeframe == "1d" else 3_600_000
        for i in range(limit):
            if i % 150 == 0:
                drift = rnd.choice([-0.0015, -0.0005, 0.0, 0.0008, 0.0018])
            ret = drift + rnd.gauss(0, 0.008)
            o = price
            c = max(0.01, o * math.exp(ret))
            h = max(o, c) * (1 + abs(rnd.gauss(0, 0.003)))
            l = min(o, c) * (1 - abs(rnd.gauss(0, 0.003)))
            out.append(Candle(i * step, o, h, l, c, rnd.uniform(100, 1000)))
            price = c
        return out
