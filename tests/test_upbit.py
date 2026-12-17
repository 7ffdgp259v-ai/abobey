import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from abobey.upbit import parse_candles, to_market

ROWS = [
    {"candle_date_time_utc": "2026-12-17T10:00:00", "opening_price": 2, "high_price": 3, "low_price": 1,
     "trade_price": 2.5, "candle_acc_trade_volume": 10},
    {"candle_date_time_utc": "2026-12-17T09:00:00", "opening_price": 1, "high_price": 2, "low_price": 1,
     "trade_price": 2, "candle_acc_trade_volume": 5},
]


def test_market_symbol():
    assert to_market("BTC/KRW") == "KRW-BTC"


def test_parse_sorted_ascending():
    c = parse_candles(ROWS)
    assert c[0].close == 2 and c[1].close == 2.5 and c[0].ts < c[1].ts
