from abobey.agents import Supervisor
from abobey.config import Config
from abobey.journal import Journal
from abobey.market import Candle

DAY = 86_400_000


def test_critic_objects_to_laggard_and_blocks_when_enabled():
    cfg = Config()
    sup = Supervisor(cfg, Journal(":memory:"))
    sup.history["AAPL"] = [Candle(i * DAY, 100, 101, 99, 100 + i * 0.01, 1000) for i in range(100)]
    sup.macro.set_spy([Candle(i * DAY, 100, 101, 99, 100 + i, 1000) for i in range(100)])
    obj = sup.critic.objections("AAPL", 99 * DAY)
    assert any("bozordan sust" in o for o in obj)
    d = {"symbol": "AAPL", "side": "buy", "price": 101.0, "stop": 95.0}
    sup.macro.set_vix([])
    sup.macro.spy = [(t, c, None) for t, c, _ in sup.macro.spy]  # makro filtr bu testga aralashmasin
    assert sup.security.check(d, 99 * DAY) is None          # standart: faqat maslahat beradi
    cfg.strategy.critic_min_objections = 1
    assert "Tanqidchi" in sup.security.check(d, 99 * DAY)
