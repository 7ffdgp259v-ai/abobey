"""Aksiyalar uchun ommaviy tarixiy narxlar (Yahoo Finance chart API, kalitsiz, faqat o'qish).

Narxlar dividend va bo'linishlarga (split) moslashtirilgan. Real savdo uchun keyinchalik
broker API (masalan, Korea Investment & Securities yoki Interactive Brokers) ulanadi.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

from .market import Candle

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"


def parse_chart(payload: dict) -> list[Candle]:
    res = payload["chart"]["result"][0]
    ts = res.get("timestamp") or []
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    out = []
    for i, t in enumerate(ts):
        o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
        if None in (o, h, l, c):
            continue
        k = (adj[i] / c) if adj and adj[i] and c else 1.0  # dividend/split moslashtirish
        out.append(Candle(int(t) * 1000, o * k, h * k, l * k, c * k, float(v or 0)))
    return out


class StockMarketData:
    def __init__(self, timeout: int = 15):
        self.timeout = timeout

    def candles(self, symbol: str, timeframe: str = "1d", limit: int = 1500) -> list[Candle]:
        years = max(1, min(25, limit // 250 + 1))
        params = {"range": f"{years}y", "interval": timeframe, "events": "div,split", "includeAdjustedClose": "true"}
        req = urllib.request.Request(URL.format(sym=urllib.parse.quote(symbol)) + "?" + urllib.parse.urlencode(params),
                                     headers={"User-Agent": "Mozilla/5.0 abobey/0.2"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return parse_chart(json.loads(r.read()))[-limit:]


def fetch_usd_krw(timeout: int = 10) -> float | None:
    """Joriy dollar/won kursi (Yahoo "KRW=X"). Xato bo'lsa None."""
    try:
        c = StockMarketData(timeout).candles("KRW=X", "1d", 10)
        return c[-1].close if c else None
    except Exception:
        return None
