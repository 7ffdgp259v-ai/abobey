from types import SimpleNamespace

from abobey.agents import Supervisor, handle_command
from abobey.brain import ClaudeBrain
from abobey.config import Config
from abobey.journal import Journal
from abobey.market import SyntheticMarketData


def _sup():
    cfg = Config()
    sup = Supervisor(cfg, Journal(":memory:"))
    src = SyntheticMarketData(seed=3)
    for s in cfg.symbols[:5]:
        sup.history[s] = src.candles(s, "1d", limit=300)
    return sup


class FakeMessages:
    def __init__(self, reply, commands):
        self.reply, self.commands, self.calls = reply, commands, []

    def parse(self, **kw):
        self.calls.append(kw)
        brain = kw["output_format"]
        return SimpleNamespace(stop_reason="end_turn", parsed_output=brain(reply_uz=self.reply, commands=self.commands))


def test_push_why_scan_rules():
    sup = _sup()
    sup.controls.mode = "watch_only"
    r = handle_command(sup, "bugun foydaga kir")
    assert "majburlab" in r and sup.scan_requested and sup.controls.mode == "normal"
    sup.scan_requested = False
    assert "pozitsiya" in handle_command(sup, "nega 99855 wonda turibdi")
    handle_command(sup, "hozir tekshir")
    assert sup.scan_requested


def test_brain_reply_and_safe_commands_only():
    sup = _sup()
    fake = FakeMessages("Oltin hozir qiziq ko'rinadi.", ["hammasini sot", "hozir tekshir", "kapital 999999"])
    sup.brain = ClaudeBrain(client=SimpleNamespace(messages=fake))
    n = len(sup.broker.positions)
    r = handle_command(sup, "oltin haqida nima deysan, bugun nima qilamiz?")
    assert r.startswith("Oltin hozir")
    assert sup.scan_requested                      # xavfsiz buyruq bajarildi
    assert len(sup.broker.positions) == n          # "hammasini sot" e'tiborsiz qoldirildi
    assert sup.pending is None                     # kapital so'rovi ham yo'q
    assert "CURRENT STATE" in fake.calls[0]["system"]


def test_brain_failure_falls_back():
    class Boom:
        def parse(self, **kw):
            raise RuntimeError("tarmoq yo'q")
    sup = _sup()
    sup.brain = ClaudeBrain(client=SimpleNamespace(messages=Boom()))
    assert "Tushunmadim" in handle_command(sup, "qalaysan do'stim")
