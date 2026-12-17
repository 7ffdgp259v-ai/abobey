"""Upbit (Janubiy Koreya, KRW bozori) uchun ommaviy ma'lumot adapteri.

Faqat ommaviy (quotation) API ishlatiladi: API kalit kerak emas, buyurtma berib bo'lmaydi.
Hujjat: https://global-docs.upbit.com/reference/list-candles-minutes
Belgi formati: "BTC/KRW" (abobey) <-> "KRW-BTC" (Upbit).
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from .market import Candle

BASE = "https://api.upbit.com/v1"
_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "10m": 10, "15m": 15, "30m": 30, "1h": 60, "4h": 240}
UPBIT_MIN_ORDER_KRW = 5000  # Upbit KRW bozorida minimal buyurtma


def to_market(symbol: str) -> str:
    base, quote = symbol.upper().split("/")
    return f"{quote}-{base}"


def _endpoint(timeframe: str) -> str:
    if timeframe in _MINUTES:
        return f"{BASE}/candles/minutes/{_MINUTES[timeframe]}"
    if timeframe == "1d":
        return f"{BASE}/candles/days"
    raise ValueError(f"Upbit bu vaqt oralig'ini qo'llamaydi: {timeframe}")


def parse_candles(rows: list[dict]) -> list[Candle]:
    out = []
    for r in rows:
        ts = int(datetime.fromisoformat(r["candle_date_time_utc"]).replace(tzinfo=timezone.utc).timestamp() * 1000)
        out.append(Candle(ts, float(r["opening_price"]), float(r["high_price"]), float(r["low_price"]),
                          float(r["trade_price"]), float(r["candle_acc_trade_volume"])))
    out.sort(key=lambda c: c.ts)
    return out


class UpbitMarketData:
    def __init__(self, pause: float = 0.15, timeout: int = 10):
        self.pause = pause      # Upbit ommaviy API: soniyasiga ~10 so'rov limiti
        self.timeout = timeout

    def _get(self, url: str, params: dict) -> list[dict]:
        req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                     headers={"Accept": "application/json", "User-Agent": "abobey/0.1"})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 3:
                    time.sleep(1 + attempt)
                    continue
                raise
        return []

    def candles(self, symbol: str, timeframe: str = "1h", limit: int = 200) -> list[Candle]:
        """Oxirgi `limit` ta yopilgan shamni qaytaradi (200 tadan ortig'i sahifalab olinadi)."""
        url, market = _endpoint(timeframe), to_market(symbol)
        rows: list[dict] = []
        to: str | None = None
        while len(rows) < limit:
            params = {"market": market, "count": min(200, limit - len(rows))}
            if to:
                params["to"] = to
            batch = self._get(url, params)
            if not batch:
                break
            rows += batch
            to = batch[-1]["candle_date_time_utc"].replace("T", " ")
            time.sleep(self.pause)
        candles = parse_candles(rows)
        # takrorlarni olib tashlash
        uniq = {c.ts: c for c in candles}
        return [uniq[k] for k in sorted(uniq)]
