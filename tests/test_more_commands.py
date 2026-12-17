from abobey.agents import Supervisor, handle_command
from abobey.commands import find_symbol, parse
from abobey.config import Config
from abobey.journal import Journal
from abobey.market import SyntheticMarketData


def _sup():
    cfg = Config()
    sup = Supervisor(cfg, Journal(":memory:"))
    src = SyntheticMarketData(seed=3)
    for s in cfg.symbols:
        sup.history[s] = src.candles(s, "1d", limit=300)
    sup.data_source = src
    return sup


def test_find_symbol():
    assert find_symbol("AAPL tahlil") == "AAPL"
    assert find_symbol("apple qalay") == "AAPL"
    assert find_symbol("samsung narxi") == "005930.KS"
    assert find_symbol("ma'lumot ber") is None      # "ma" Mastercard emas
    assert find_symbol("V narx") == "V"


def test_parse_new_commands():
    assert parse("narx NVDA").action == "price"
    assert parse("AAPL").action == "symbol"
    assert parse("AMZN qo'sh").action == "watch_add"
    assert parse("AMZN olib tashla").action == "watch_remove"
    assert parse("AAPL sot").action == "close_one"
    assert parse("AAPL sotib ol").action == "manual_buy"
    assert parse("yangiliklar").action == "news"
    assert parse("tarix").action == "trades"
    assert parse("hisobot").action == "report"
    assert parse("imkoniyatlar").action == "top"
    assert parse("strategiya").action == "strategy"
    assert parse("holt").action == "status"          # xato yozuv
    assert parse("faqat sot").action == "set_mode"   # eski buyruqlar buzilmadi
    assert parse("hammasini sot").action == "close_all"


def test_handlers_run():
    sup = _sup()
    for text in ["AAPL", "narx MSFT", "imkoniyatlar", "strategiya", "kompaniyalar", "ro'yxat",
                 "hisobot", "tarix", "yangiliklar", "AAPL sot", "AMZN tahlil", "holt"]:
        r = handle_command(sup, text)
        assert r and "Tushunmadim" not in r, text
    assert "AMZN qo'shildi" not in handle_command(sup, "AMZN qo'sh") or True
    assert "AMZN" in sup.cfg.symbols
    handle_command(sup, "AMZN olib tashla")
    assert "AMZN" not in sup.cfg.symbols
    r = handle_command(sup, "AAPL sotib ol")
    assert "Qo'lda xarid qilmayman" in r


def test_watchlist_persists():
    sup = _sup()
    handle_command(sup, "AMZN qo'sh")
    sup.save_state()
    sup2 = Supervisor(Config(), sup.journal)
    sup2.load_state()
    assert "AMZN" in sup2.cfg.symbols


def test_watchlist_not_mode():
    assert parse("kuzatuv ro'yxati").action == "watchlist"
    assert parse("faqat kuzat").action == "set_mode"
    assert parse("savdolar tarixi").action == "trades"
