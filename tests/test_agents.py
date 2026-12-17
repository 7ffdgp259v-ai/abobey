import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from abobey.agents import Supervisor
from abobey.bus import Message
from abobey.config import Config
from abobey.market import Candle
from abobey.stocks import parse_chart


def _sup():
    return Supervisor(Config())


def _propose(sup, **kw):
    d = dict(symbol="AAPL", side="buy", price=200.0, stop=190.0, target=220.0, reason="test")
    d.update(kw)
    sup.bus.publish(Message("proposal", "analyst", d, 1))
    return [m for _, k, m in sup.journal.events() if k in ("rejected", "filled")]


def test_unknown_company_rejected():
    ev = _propose(_sup(), symbol="PUMPCOIN")
    assert "ro'yxatida yo'q" in ev[-1]


def test_penny_stock_rejected():
    from abobey import universe
    universe.ALLOWED["CHEAP"] = "test"
    sup = _sup()
    sup.security.allowed = universe.ALLOWED
    ev = _propose(sup, symbol="CHEAP", price=0.5, stop=0.45, target=0.6)
    del universe.ALLOWED["CHEAP"]
    assert "penny" in ev[-1]


def test_whole_shares_and_risk_size():
    cfg = Config(); cfg.risk.allow_fractional = False
    sup = Supervisor(cfg)
    ev = _propose(sup)
    pos = sup.broker.positions["AAPL"]
    assert pos.qty == int(pos.qty) and pos.qty >= 1
    assert pos.qty * 10 <= 1000 * 0.01 + 1e-9  # stopgacha zarar <= 1%
    assert "filled" in " ".join(k for _, k, _ in sup.journal.events())


def test_news_block_stops_entry():
    sup = _sup()
    sup.bus.publish(Message("news", "news", {"symbol": "AAPL", "block": True, "reason": "fraud", "sentiment": -2}, 1))
    ev = _propose(sup)
    assert "yangiliklar" in ev[-1] and "AAPL" not in sup.broker.positions


def test_kill_switch_closes_everything():
    sup = _sup()
    _propose(sup)
    sup.broker.cash -= 200  # sun'iy katta zarar
    sup.on_bar("AAPL", [Candle(86_400_000 * 2, 200, 200, 200, 200, 1)])
    assert sup.halted and not sup.broker.positions


def test_team_has_supervisor_and_security():
    names = [n for n, _ in _sup().team()]
    assert {"supervisor", "security", "risk", "news", "analyst"} <= set(names)


def test_parse_yahoo_chart():
    payload = {"chart": {"result": [{"timestamp": [1, 2],
        "indicators": {"quote": [{"open": [10, None], "high": [11, 1], "low": [9, 1], "close": [10, 1], "volume": [5, 1]}],
                       "adjclose": [{"adjclose": [5, 1]}]}}]}}
    c = parse_chart(payload)
    assert len(c) == 1 and c[0].close == 5 and c[0].high == 5.5
