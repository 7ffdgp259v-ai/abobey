import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from abobey.config import Config, RiskConfig
from abobey.agents import backtest
from abobey.indicators import ema, rsi
from abobey.journal import Trade
from abobey.analyzer import adapt_risk_multiplier, compute_stats
from abobey.market import SyntheticMarketData
from abobey.news import assess, parse_feed
from abobey.risk import RiskManager

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Major exchange hacked, halts withdrawals for bitcoin</title><link>http://x/1</link>
<pubDate>Thu, 17 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>Bitcoin ETF inflows hit record high</title><link>http://x/2</link>
<pubDate>Thu, 17 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>Ethereum developers schedule upgrade</title><link>http://x/3</link>
<pubDate>Thu, 17 Dec 2026 07:00:00 GMT</pubDate></item>
</channel></rss>"""
NOW = datetime(2026, 12, 17, 11, 0, tzinfo=timezone.utc)


def test_live_mode_refused(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"mode": "live"}')
    with pytest.raises(ValueError):
        Config.load(p)


def test_indicators_basic():
    vals = list(range(1, 31))
    assert ema(vals, 5)[-1] == pytest.approx(28.0, rel=1e-3)
    assert rsi(vals, 14)[-1] == 100.0


def test_position_size_respects_risk():
    rm = RiskManager(RiskConfig(risk_per_trade_pct=1.0, max_position_pct=100), 1000)
    d = rm.check_entry(1000, 1000, 0, price=100, stop=95)
    assert d.allowed
    assert d.qty * 5 == pytest.approx(10.0)  # 1% of 1000 lost at stop


def test_daily_loss_limit_blocks():
    rm = RiskManager(RiskConfig(daily_loss_limit_pct=3), 100)
    rm.on_new_bar("2026-12-17", 100)
    d = rm.check_entry(96.9, 96.9, 0, 100, 95)
    assert not d.allowed and "kunlik" in d.reason


def test_drawdown_kill_switch():
    rm = RiskManager(RiskConfig(max_drawdown_pct=10), 100)
    rm.on_new_bar("d1", 100)
    rm.on_new_bar("d2", 89)
    assert rm.state.halted
    assert not rm.check_entry(89, 89, 0, 100, 95).allowed


def test_loss_streak_pause():
    rm = RiskManager(RiskConfig(loss_streak_pause=3, pause_bars=5), 100)
    for _ in range(3):
        rm.on_trade_closed(-1)
    assert not rm.check_entry(100, 100, 0, 100, 95).allowed


def test_news_critical_blocks_trading():
    items = parse_feed(RSS, "CNBC", 0.85)
    assert len(items) == 3
    a = assess(items, "BTC/USDT", 12, now=NOW)
    assert a.block_trading and "hacked" in a.reason.lower()


def test_news_low_trust_source_does_not_block():
    items = parse_feed(RSS, "random blog", 0.3)
    assert not assess(items, "BTC/USDT", 12, now=NOW).block_trading


def test_adaptive_risk_reduces_after_losses():
    losers = [Trade("X", 0, 0, 100, 99, 1, -1, "", "") for _ in range(8)]
    mult, _ = adapt_risk_multiplier(losers, 1.0)
    assert mult == 0.5


def test_backtest_never_exceeds_drawdown_much():
    cfg = Config()
    for seed in range(5):
        src = SyntheticMarketData(seed=seed)
        data = {s: src.candles(s, limit=1500) for s in cfg.symbols}
        sup = backtest(cfg, data)
        st = compute_stats(sup.journal.trades(), sup.journal.equity_curve())
        assert st.max_drawdown_pct < cfg.risk.max_drawdown_pct + 3
        assert sup.broker.cash >= 0
