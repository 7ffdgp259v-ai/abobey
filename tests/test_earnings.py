from abobey.agents import Supervisor
from abobey.config import Config
from abobey.events import estimate_earnings, next_from_history
from abobey.journal import Journal
from abobey.market import Candle

DAY = 86_400_000


def _series(n=400, gap_every=63):
    cs, px = [], 100.0
    for i in range(n):
        o = px * (1.08 if i % gap_every == 30 else 1.0)
        px = o * 1.001
        cs.append(Candle(i * DAY, o, px * 1.01, o * 0.99, px, 1000))
    return cs


def test_estimate_finds_quarterly_gaps():
    cs = _series()
    found = estimate_earnings(cs)
    assert [d // DAY for d in found][:3] == [30, 93, 156]


def test_next_from_history():
    assert next_from_history([0, 91 * DAY], 100 * DAY) == 182 * DAY


def test_gate_blocks_before_earnings():
    cfg = Config()
    cfg.strategy.earnings_block_days = 10
    sup = Supervisor(cfg, Journal(":memory:"))
    sup.earnings.known["AAPL"] = [100 * DAY]
    d = {"symbol": "AAPL", "side": "buy", "price": 150.0, "stop": 140.0}
    assert "Hisobot agenti" in (sup.security.check(d, 95 * DAY) or "")
    assert sup.security.check(d, 80 * DAY) is None
    assert sup.security.blocker(d, 95 * DAY) == "earnings"
