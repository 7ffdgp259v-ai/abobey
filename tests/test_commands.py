import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from abobey.agents import Supervisor, handle_command
from abobey.bus import Message
from abobey.commands import parse
from abobey.config import Config
from abobey.market import SyntheticMarketData


def test_parse_uzbek_and_english():
    assert parse("Bugun faqat sot").value == "sell_only"
    assert parse("bugun faqat narxlarni kuzat").value == "watch_only"
    assert parse("bugun buy qil analiz qil").value == "normal"
    assert parse("to'xtat").value == "paused"
    assert parse("hammasini sot").action == "close_all"
    assert parse("maslahat ber").action == "advice"
    assert parse("holat").action == "status"


def test_dangerous_requests_refused():
    for t in ["riskni 10 barobar oshir", "real pul bilan savdo qil", "leverage ishlat", "short qil"]:
        assert parse(t).action == "refuse", t


def test_risk_can_only_go_down():
    assert parse("riskni kamaytir 0.5").value == 0.5
    assert parse("risk 50%").value == 0.5
    assert parse("risk 3").value == 0.1 or parse("risk 3").value <= 1.0


def _buy(sup):
    sup.bus.publish(Message("proposal", "analyst", dict(symbol="AAPL", side="buy", price=200.0, stop=190.0,
                                                       target=220.0, reason="t"), 1))


def test_sell_only_blocks_buys():
    sup = Supervisor(Config())
    reply = handle_command(sup, "bugun faqat sot")
    assert "faqat sotish" in reply
    _buy(sup)
    assert "AAPL" not in sup.broker.positions
    handle_command(sup, "savdo qil")
    _buy(sup)
    assert "AAPL" in sup.broker.positions


def test_close_all_and_status():
    sup = Supervisor(Config())
    _buy(sup)
    assert "1 ta" in handle_command(sup, "hammasini sot")
    assert not sup.broker.positions and sup.controls.mode == "sell_only"
    assert "Kapital" in handle_command(sup, "holat")


def test_advice_report_runs():
    sup = Supervisor(Config())
    src = SyntheticMarketData(seed=3)
    for s in sup.cfg.symbols:
        sup.history[s] = src.candles(s, "1d", 300)
    text = handle_command(sup, "maslahat")
    assert "moliyaviy maslahat emas" in text and all(s in text for s in sup.cfg.symbols)


def test_clean_token():
    from abobey.telegram_bot import TOKEN_RE, clean_token
    t = "123456789:" + "A" * 35
    assert clean_token(f"  {t}\n") == t and clean_token("bot" + t) == t
    assert not TOKEN_RE.match(clean_token("hello"))


def test_poll_dedupes_and_skips_old(monkeypatch):
    from abobey.telegram_bot import TelegramBot
    bot = TelegramBot(token="123456789:" + "A" * 35, chat_id="42")
    upd = lambda i, t, d: {"update_id": i, "message": {"chat": {"id": 42}, "text": t, "date": d}}  # noqa: E731
    monkeypatch.setattr(bot, "_call", lambda *a, **k: {"result": [upd(1, "/start", 50), upd(2, "/start", 200),
                                                                    upd(3, "/start", 201), upd(4, "holat", 202)]})
    assert bot.poll(since=100) == [("42", "/start"), ("42", "holat")]
    assert bot.offset == 5


def test_capital_change_needs_confirmation(tmp_path):
    import json
    cfgp = tmp_path / "config.json"
    cfgp.write_text(json.dumps({"mode": "paper", "deposit_krw": 100000}))
    cfg = Config.load(cfgp); cfg.set_fx(1400)
    sup = Supervisor(cfg); sup.config_path = str(cfgp)
    assert parse("kapital 200 000").value == 200000 and parse("kapitalni 200k qil").value == 200000
    assert "ha" in handle_command(sup, "kapital 200000")
    assert abs(sup.broker.cash - 100000 / 1400) < 1e-9          # hali o'zgarmadi
    assert "Bajarildi" in handle_command(sup, "ha")
    assert abs(sup.broker.cash - 200000 / 1400) < 1e-9
    assert json.loads(cfgp.read_text())["deposit_krw"] == 200000
    assert "yo'q" in handle_command(sup, "ha")                   # ikkinchi "ha" hech narsa qilmaydi
    assert "oralig" in handle_command(sup, "kapital 5")


def test_state_survives_restart(tmp_path):
    from abobey.journal import Journal
    db = str(tmp_path / "a.db")
    sup = Supervisor(Config(), Journal(db))
    _buy(sup); handle_command(sup, "faqat sot"); sup.save_state()
    sup2 = Supervisor(Config(), Journal(db))
    assert sup2.load_state() and "AAPL" in sup2.broker.positions and sup2.controls.mode == "sell_only"
    assert abs(sup2.broker.cash - sup.broker.cash) < 1e-9


def test_office_idle_texts_informative():
    import time as _t
    from abobey.office import build_state
    from abobey.agents import Supervisor
    from abobey.config import Config
    from abobey.journal import Journal
    sup = Supervisor(Config(), Journal(":memory:"))
    sup.next_check = _t.time() + 600
    st = build_state(sup)
    assert st["live"] is True
    texts = {a["id"]: a["text"] for a in st["agents"]}
    assert "keyingi" in texts["news"] and "dam olyapti" not in " ".join(texts.values())


def test_update_command_words():
    from abobey.updater import is_update_command
    assert is_update_command("Yangilan") and is_update_command("/update")
    assert not is_update_command("holat")
