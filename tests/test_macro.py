from abobey.agents import Supervisor
from abobey.config import Config
from abobey.journal import Journal
from abobey.market import Candle

DAY = 86_400_000


def _c(i, px):
    return Candle(i * DAY, px, px, px, px, 1)


def test_macro_blocks_on_high_vix_and_bear_market():
    sup = Supervisor(Config(), Journal(":memory:"))
    sup.macro.set_vix([_c(0, 15), _c(10, 35)])
    sup.macro.set_spy([_c(i, 100 + i) for i in range(260)])
    d = {"symbol": "AAPL", "side": "buy", "price": 150.0, "stop": 140.0}
    assert sup.security.check(d, 5 * DAY) is None
    assert "VIX" in sup.security.check(d, 12 * DAY)
    assert sup.security.blocker(d, 12 * DAY) == "macro"
    sup.macro.set_vix([_c(0, 15)])
    sup.macro.set_spy([_c(i, 400 - i) for i in range(260)])   # pasayish bozori
    assert "S&P 500" in sup.security.check(d, 259 * DAY)
