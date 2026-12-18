"""Abobey agentlari — "100 kishilik kompaniya", lekin xodimlar o'rniga agentlar.

Har bir agentning bitta vazifasi bor va ular faqat xabar shinasi (Bus) orqali gaplashadi:

  MarketDataAgent  -> "bar"              yangi sham (narx) keldi
  NewsAgent        -> "news"             yangiliklar bahosi (aksiya bo'yicha)
  AnalystAgent     -> "proposal"         savdo taklifi (sotib olish / chiqish)
  SecurityAgent    -> "proposal.vetted"  ruxsat etilgan aksiyami, rejim xavfsizmi
  RiskAgent        -> "order"            pozitsiya hajmi va limitlar
  ExecutionAgent   -> "trade.closed"     virtual (paper) ijro, stop-loss / take-profit
  PerformanceAgent -> "risk.adjust"      o'z-o'zini tahlil, riskni moslash
  SupervisorAgent  — hammasini boshqaradi, kill switch, kunlik hisobot

Yangi agent qo'shish: `Agent` dan meros olib, kerakli mavzularga obuna bo'ling va
`Supervisor.add()` orqali ro'yxatdan o'tkazing.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from .analyzer import adapt_risk_multiplier
from .broker import PaperBroker
from .bus import Agent, Bus, Message
from .commands import HELP, MODES, Command, Controls, parse
from .config import Config
from .journal import Journal, Trade
from .market import Candle
from .risk import RiskManager
from .strategy import TrendStrategy
from .universe import ALLOWED


class AnalystAgent(Agent):
    name, role = "analyst", "Texnik tahlil: trend, RSI, ATR asosida savdo taklifi"

    def __init__(self, bus: Bus, cfg: Config, broker: PaperBroker, controls: Controls | None = None):
        super().__init__(bus)
        self.strategy, self.broker = TrendStrategy(cfg.strategy), broker
        self.controls = controls or Controls()
        bus.subscribe("bar", self.on_bar)

    def on_bar(self, m: Message) -> None:
        sym, hist = m.data["symbol"], m.data["history"]
        in_pos = sym in self.broker.positions
        sig = self.strategy.evaluate(hist, in_pos)
        if sig.action == "buy" and not in_pos:
            self.say("proposal", m.ts, symbol=sym, side="buy", price=sig.price, stop=sig.stop,
                     target=sig.target, reason=sig.reason)
        elif sig.action == "exit" and in_pos and self.controls.allows_strategy_exit():
            self.say("order", m.ts, symbol=sym, side="sell", price=sig.price, reason=sig.reason)


class SecurityAgent(Agent):
    """Xavfsizlik: faqat ruxsat etilgan yirik kompaniyalar, faqat paper rejim, faqat long, penny stock yo'q."""

    name, role = "security", "Xavfsizlik va qoidalarga muvofiqlik nazorati"

    def __init__(self, bus: Bus, cfg: Config, allowed: dict[str, str] = ALLOWED, controls: Controls | None = None):
        super().__init__(bus)
        self.cfg, self.allowed = cfg, allowed
        self.controls = controls or Controls()
        self.gates: list = []
        bus.subscribe("proposal", self.on_proposal)

    def check(self, d: dict, ts: int = 0) -> str | None:
        problem = self._base_check(d)
        if problem:
            return problem
        for _aid, label, gate in self.gates:   # qo'shimcha agentlar (hisobot kalendari, makro, tanqidchi)
            why = gate(d, ts)
            if why:
                return f"{label}: {why}"
        return None

    def blocker(self, d: dict, ts: int = 0) -> str:
        """Qaysi agent rad etganini qaytaradi (ofisda to'g'ri agentni ko'rsatish uchun)."""
        if self._base_check(d):
            return self.name
        for aid, _label, gate in self.gates:
            if gate(d, ts):
                return aid
        return self.name

    def _base_check(self, d: dict) -> str | None:
        if self.cfg.mode != "paper":
            return "faqat paper rejim ruxsat etilgan"
        if d["side"] == "buy" and not self.controls.allows_buy():
            return f"foydalanuvchi buyrug'i: {MODES[self.controls.mode]}"
        if d["symbol"] not in self.allowed:
            return f"{d['symbol']} ishonchli kompaniyalar ro'yxatida yo'q"
        if d["side"] != "buy":
            return "faqat long (short va leverage taqiqlangan)"
        if d["price"] < self.cfg.risk.min_price:
            return f"narx {d['price']:.2f} < {self.cfg.risk.min_price} (penny stock)"
        if not d.get("stop") or d["stop"] >= d["price"]:
            return "stop-loss yo'q yoki noto'g'ri"
        return None

    def on_proposal(self, m: Message) -> None:
        problem = self.check(m.data, m.ts)
        if problem:
            self.say("rejected", m.ts, symbol=m.data["symbol"], by=self.blocker(m.data, m.ts), reason=problem)
        else:
            self.say("proposal.vetted", m.ts, **m.data)


class RiskAgent(Agent):
    name, role = "risk", "Pozitsiya hajmi, kunlik/umumiy zarar limitlari, kill switch"

    def __init__(self, bus: Bus, cfg: Config, broker: PaperBroker, controls: Controls | None = None):
        super().__init__(bus)
        self.cfg, self.broker = cfg, broker
        self.controls = controls or Controls()
        self.perf_mult = 1.0
        self.size_fn = None   # Makro agent: qo'rquv yuqori bo'lsa hajmni kamaytiradi
        self.news_state: dict[str, dict] = {}
        self.rm = RiskManager(cfg.risk, cfg.starting_cash)
        bus.subscribe("proposal.vetted", self.on_proposal)
        bus.subscribe("news", self.on_news)
        bus.subscribe("trade.closed", lambda m: self.rm.on_trade_closed(m.data["pnl"]))
        bus.subscribe("risk.adjust", self.on_adjust)
        self._news_blocks: dict[str, str] = {}

    def on_news(self, m: Message) -> None:
        self.news_state[m.data["symbol"]] = m.data
        if m.data["block"]:
            self._news_blocks[m.data["symbol"]] = m.data["reason"]
        else:
            self._news_blocks.pop(m.data["symbol"], None)

    def on_adjust(self, m: Message) -> None:
        self.perf_mult = m.data["multiplier"]

    def new_bar(self, ts: int) -> None:
        day = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        was = self.rm.state.halted
        self.rm.on_new_bar(day, self.broker.equity())
        if self.rm.state.halted and not was:
            self.say("halt", ts, reason=self.rm.state.halt_reason)

    def on_proposal(self, m: Message) -> None:
        d = m.data
        block = self._news_blocks.get(d["symbol"])
        self.rm.set_news_block(bool(block), block or "")
        self.rm.state.risk_multiplier = self.perf_mult * self.controls.risk_scale * (self.size_fn(m.ts) if self.size_fn else 1.0)
        dec = self.rm.check_entry(self.broker.equity(), self.broker.cash, len(self.broker.positions), d["price"], d["stop"])
        qty = dec.qty
        if dec.allowed and not self.cfg.risk.allow_fractional:
            qty = math.floor(qty)
            if qty < 1:
                self.rm.state.trades_today -= 1
                self.say("rejected", m.ts, symbol=d["symbol"], by=self.name,
                         reason="kapital 1 ta aksiya uchun risk limitiga sig'maydi")
                return
        if not dec.allowed:
            self.say("rejected", m.ts, symbol=d["symbol"], by=self.name, reason=dec.reason)
            return
        self.say("order", m.ts, **{**d, "qty": qty, "reason": f"{d['reason']}; {dec.reason}"})


class ExecutionAgent(Agent):
    name, role = "execution", "Virtual (paper) ijro, stop-loss va take-profit kuzatuvi"

    def __init__(self, bus: Bus, broker: PaperBroker, trail_atr_mult: float = 0.0, atr_period: int = 14):
        super().__init__(bus)
        self.broker = broker
        self.trail, self.atr_period = trail_atr_mult, atr_period
        bus.subscribe("bar", self.on_bar)
        bus.subscribe("order", self.on_order)

    def _close(self, sym: str, price: float, ts: int, reason: str) -> None:
        pos, fill, pnl = self.broker.sell(sym, price)
        self.say("trade.closed", ts, trade=Trade(sym, pos.opened_ts, ts, pos.entry, fill, pos.qty, pnl, pos.reason, reason), pnl=pnl)

    def on_bar(self, m: Message) -> None:
        sym, bar = m.data["symbol"], m.data["history"][-1]
        self.broker.mark(sym, bar.close)
        pos = self.broker.positions.get(sym)
        if pos:
            if bar.low <= pos.stop:   # konservativ: avval stop tekshiriladi
                self._close(sym, min(pos.stop, bar.open), m.ts, "stop-loss")
            elif bar.high >= pos.target:
                self._close(sym, max(pos.target, bar.open), m.ts, "take-profit")
            elif self.trail > 0:
                self._trail(pos, m.data["history"])

    def _trail(self, pos, hist) -> None:
        """Trailing stop: narx o'sgan sari stop ham yuqoriga suriladi (hech qachon pastga emas)."""
        from .indicators import atr
        since = [c for c in hist if c.ts >= pos.opened_ts]
        if len(hist) <= self.atr_period or not since:
            return
        a = atr([c.high for c in hist], [c.low for c in hist], [c.close for c in hist], self.atr_period)[-1]
        new = max(c.close for c in since) - self.trail * a
        if new > pos.stop:
            pos.stop = new

    def on_order(self, m: Message) -> None:
        d = m.data
        if d["side"] == "sell":
            if d["symbol"] in self.broker.positions:
                self._close(d["symbol"], d["price"], m.ts, d["reason"])
            return
        try:
            self.broker.buy(d["symbol"], d["qty"], d["price"], d["stop"], d["target"], m.ts, d["reason"])
            self.say("filled", m.ts, symbol=d["symbol"], qty=d["qty"], price=d["price"])
        except ValueError as e:
            self.say("rejected", m.ts, symbol=d["symbol"], by=self.name, reason=str(e))

    def close_one(self, sym: str, ts: int, reason: str) -> bool:
        if sym not in self.broker.positions:
            return False
        self._close(sym, self.broker.last_prices.get(sym, self.broker.positions[sym].entry), ts, reason)
        return True

    def close_all(self, ts: int, reason: str) -> None:
        for sym in list(self.broker.positions):
            self._close(sym, self.broker.last_prices.get(sym, self.broker.positions[sym].entry), ts, reason)


class EarningsAgent(Agent):
    """Hisobot kalendari agenti: kompaniya hisobotidan oldin yangi xarid qilmaydi va (sozlansa) pozitsiyadan chiqadi."""

    name, role = "earnings", "Moliyaviy hisobot kalendari: hisobot oldidan ehtiyot"

    def __init__(self, bus: Bus, cfg: Config, broker: PaperBroker, controls: Controls | None = None):
        super().__init__(bus)
        self.cfg, self.broker = cfg, broker
        self.controls = controls or Controls()
        self.known: dict[str, list[int]] = {}     # tarixdagi (taxminiy) hisobot kunlari
        self.next_live: dict[str, int] = {}       # Yahoo kalendaridan keyingi sana
        bus.subscribe("bar", self.on_bar)

    def next_date(self, sym: str, now_ms: int) -> int | None:
        from .events import next_from_history
        live = self.next_live.get(sym)
        if live and live > now_ms - DAY_MS_:
            return live
        future = [d for d in self.known.get(sym, []) if d > now_ms]
        return future[0] if future else next_from_history(self.known.get(sym, []), now_ms)

    def days_to(self, sym: str, now_ms: int) -> float | None:
        d = self.next_date(sym, now_ms)
        return None if d is None else (d - now_ms) / DAY_MS_

    def gate(self, d: dict, ts: int) -> str | None:
        n = self.cfg.strategy.earnings_block_days
        left = self.days_to(d["symbol"], ts) if n > 0 else None
        if left is not None and 0 < left <= n:
            return f"{d['symbol']} hisobotiga ~{left:.0f} kun qoldi, hisobotdan keyin kiramiz"
        return None

    def on_bar(self, m: Message) -> None:
        sym, hist = m.data["symbol"], m.data["history"]
        if sym not in self.known and len(hist) > 120:
            from .events import estimate_earnings
            self.known[sym] = estimate_earnings(hist)
        left = self.days_to(sym, m.ts)
        if left is not None:
            self.say("earnings.check", m.ts, symbol=sym, days=left, held=sym in self.broker.positions)
        n = self.cfg.strategy.earnings_exit_days
        if n > 0 and sym in self.broker.positions and self.controls.allows_strategy_exit():
            left = self.days_to(sym, m.ts)
            if left is not None and 0 < left <= n:
                self.say("order", m.ts, symbol=sym, side="sell", price=hist[-1].close,
                         reason=f"hisobotdan oldin chiqish (~{left:.0f} kun qoldi)")


DAY_MS_ = 86_400_000


class MacroAgent(Agent):
    """Makro agent: butun bozor kayfiyatini kuzatadi. VIX ("qo'rquv indeksi") Fed qarorlari, inflyatsiya
    (CPI) va inqiroz kunlarida ko'tariladi; S&P 500 ning 200 kunlik o'rtachasi esa umumiy trendni ko'rsatadi."""

    name, role = "macro", "Bozor rejimi: VIX va S&P 500 trendi"

    def __init__(self, bus: Bus, cfg: Config):
        super().__init__(bus)
        self.cfg = cfg
        self.vix: list = []          # (ts, close)
        self.spy: list = []          # (ts, close, ema200)

    def set_vix(self, candles) -> None:
        self.vix = [(c.ts, c.close) for c in candles]

    def set_spy(self, candles) -> None:
        from .indicators import ema
        closes = [c.close for c in candles]
        e = ema(closes, 200)
        self.spy = [(c.ts, c.close, e[i]) for i, c in enumerate(candles)]

    @staticmethod
    def _at(series, ts):
        import bisect
        i = bisect.bisect_right(series, (ts, float("inf"))) - 1
        return series[i] if i >= 0 else None

    def vix_at(self, ts: int) -> float | None:
        v = self._at(self.vix, ts)
        return v[1] if v else None

    def spy_ok(self, ts: int) -> bool | None:
        v = self._at(self.spy, ts) if self.spy else None
        if not v or v[2] is None or v[2] != v[2]:  # o'rtacha hali hisoblanmagan
            return None
        return v[1] >= v[2]

    def risk_off(self, ts: int) -> bool:
        v = self.vix_at(ts)
        return self.spy_ok(ts) is False or (v is not None and v >= self.cfg.strategy.macro_vix_block > 0)

    def size_mult(self, ts: int) -> float:
        half, v = self.cfg.strategy.macro_vix_half, self.vix_at(ts)
        return 0.5 if half > 0 and v is not None and v >= half else 1.0

    def gate(self, d: dict, ts: int) -> str | None:
        from .universe import NON_EQUITY
        c = self.cfg.strategy
        if d.get("symbol") in NON_EQUITY:   # oltin, obligatsiya, dollar, bitkoin: aksiya bozori filtri qo'llanmaydi
            if c.alt_only_risk_off and not self.risk_off(ts):
                return "aksiya bozori yaxshi, himoya aktivlari faqat bozor tushganda olinadi"
            return None
        v = self.vix_at(ts)
        if c.macro_vix_block > 0 and v is not None and v >= c.macro_vix_block:
            return f"bozorda qo'rquv yuqori (VIX {v:.0f}), xarid kutiladi"
        if c.macro_spy_filter and self.spy_ok(ts) is False:
            return "S&P 500 200 kunlik o'rtachadan past (pasayish bozori)"
        return None

    def summary(self, ts: int) -> str:
        v, ok = self.vix_at(ts), self.spy_ok(ts)
        parts = []
        if v is not None:
            mood = "xotirjam" if v < 18 else "normal" if v < 25 else "xavotirli" if v < 30 else "qo'rquv"
            parts.append(f"VIX {v:.0f} ({mood})")
        if ok is not None:
            parts.append("S&P 500 o'sish trendida" if ok else "S&P 500 pasayish trendida")
        return ", ".join(parts) or "bozor ma'lumoti hali yo'q"


class CriticAgent(Agent):
    """Tanqidchi: har bir xarid g'oyasiga qarshi dalil izlaydi. Yetarlicha e'tiroz bo'lsa, xaridni to'xtatadi."""

    name, role = "critic", "Har bir xaridga qarshi dalil izlash (ikkinchi fikr)"

    def __init__(self, bus: Bus, cfg: Config, history: dict, macro: "MacroAgent"):
        super().__init__(bus)
        self.cfg, self.history, self.macro = cfg, history, macro
        self.last: dict = {}

    def objections(self, sym: str, ts: int) -> list[str]:
        from .indicators import atr, ema
        h = self.history.get(sym) or []
        if len(h) < 70:
            return []
        c = self.cfg.strategy
        closes = [x.close for x in h]
        px = closes[-1]
        out = []
        a = atr([x.high for x in h], [x.low for x in h], closes, c.atr_period)[-1]
        e50 = ema(closes, c.fast_ema)[-1]
        if a and e50 and (px - e50) / a > c.critic_max_extension_atr:
            out.append(f"narx o'rtachadan juda uzoqlashgan ({(px - e50) / a:.1f} ATR), quvib ketish xavfi")
        r3 = px / closes[-64] - 1
        spy = [x for x in self.macro.spy if x[0] <= ts][-64:]
        if len(spy) == 64 and spy[0][1]:
            r_spy = spy[-1][1] / spy[0][1] - 1
            if r3 < r_spy:
                out.append(f"3 oyda bozordan sust ({r3 * 100:+.1f}% vs S&P {r_spy * 100:+.1f}%)")
        if min(closes[-5:]) < closes[-6] * 0.93:
            out.append("oxirgi kunlarda keskin tushish bo'lgan")
        vols = [x.volume for x in h[-21:-1] if x.volume]
        if vols and h[-1].volume and h[-1].volume < 0.6 * (sum(vols) / len(vols)):
            out.append("signal kuni savdo hajmi past (ishonch kam)")
        return out

    def gate(self, d: dict, ts: int) -> str | None:
        obj = self.objections(d["symbol"], ts)
        self.last[d["symbol"]] = obj
        n = self.cfg.strategy.critic_min_objections
        if n > 0 and len(obj) >= n:
            return "; ".join(obj)
        if obj:
            self.say("critic.note", ts, symbol=d["symbol"], objections=obj)
        return None


class PerformanceAgent(Agent):
    name, role = "performance", "Savdo jurnali va o'z-o'zini tahlil (riskni moslash)"

    def __init__(self, bus: Bus, journal: Journal, start_mult: float = 1.0):
        super().__init__(bus)
        self.journal, self.closed, self.mult = journal, [], start_mult
        bus.subscribe("trade.closed", self.on_closed)

    def on_closed(self, m: Message) -> None:
        t: Trade = m.data["trade"]
        self.journal.add_trade(t)
        self.closed.append(t)
        new, note = adapt_risk_multiplier(self.closed, self.mult)
        if new != self.mult:
            self.mult = new
            self.journal.log(m.ts, "adapt", note)
            self.say("risk.adjust", m.ts, multiplier=new, note=note)


class NewsAgent(Agent):
    name, role = "news", "Ishonchli OAV va rasmiy manbalardan yangiliklarni o'qish va baholash"

    def __init__(self, bus: Bus, cfg: Config, use_ai: bool = False):
        super().__init__(bus)
        self.cfg = cfg
        self.latest: list = []
        self.ai = None
        if use_ai:
            from .news_ai import ClaudeNewsAnalyst
            self.ai = ClaudeNewsAnalyst(model=cfg.news_ai_model)

    @property
    def mode_text(self) -> str:
        if self.ai and self.ai.enabled:
            return f"Claude ({self.cfg.news_ai_model})"
        return "kalit so'zlar" + (f" — {self.ai.reason}" if self.ai and self.ai.reason else "")

    def publish_assessments(self, items, ts: int = 0, now=None) -> None:
        from .news import assess
        if self.ai:
            items = self.ai.enrich(items)
        self.latest = items
        self.say("news.read", ts, count=len(items))
        for sym in self.cfg.symbols:
            a = assess(items, sym, self.cfg.news_lookback_hours, now=now)
            self.say("news", ts, symbol=sym, block=a.block_trading, reason=a.reason, sentiment=a.sentiment)


class Supervisor(Agent):
    """Bosh agent: boshqa agentlarni yaratadi, kuzatadi, favqulodda holatda hammasini to'xtatadi."""

    name, role = "supervisor", "Barcha agentlarni boshqarish, kill switch, hisobot"

    def __init__(self, cfg: Config, journal: Journal | None = None, news_ai: bool = False):
        self.journal = journal or Journal(":memory:")
        from .office import OfficeTracker
        self.office = OfficeTracker()
        super().__init__(Bus(audit=self._audit))
        self.cfg = cfg
        self.broker = PaperBroker(cfg.starting_cash, cfg.fee_pct, cfg.slippage_pct)
        # tartib muhim: avval ijro agenti stop-loss'ni tekshiradi, keyin tahlilchi yangi signal beradi
        self.controls = Controls()
        self.history: dict[str, list[Candle]] = {}
        self.scan_requested = False  # "hozir tekshir": main.py keyingi aylanishda bozorni darhol tekshiradi
        self.brain = None            # ClaudeBrain (ixtiyoriy): erkin gapni tushunish
        self.data_source = None  # main.py beradi: ro'yxatda yo'q aksiya so'ralganda narx yuklash uchun
        self.execution = ExecutionAgent(self.bus, self.broker, cfg.strategy.trail_atr_mult, cfg.strategy.atr_period)
        self.analyst = AnalystAgent(self.bus, cfg, self.broker, self.controls)
        self.security = SecurityAgent(self.bus, cfg, controls=self.controls)
        self.risk = RiskAgent(self.bus, cfg, self.broker, self.controls)
        self.performance = PerformanceAgent(self.bus, self.journal)
        self.news = NewsAgent(self.bus, cfg, use_ai=news_ai)
        self.earnings = EarningsAgent(self.bus, cfg, self.broker, self.controls)
        self.security.gates.append(("earnings", "Hisobot agenti", self.earnings.gate))
        self.macro = MacroAgent(self.bus, cfg)
        self.security.gates.append(("macro", "Makro agent", self.macro.gate))
        self.risk.size_fn = self.macro.size_mult
        self.critic = CriticAgent(self.bus, cfg, self.history, self.macro)
        self.security.gates.append(("critic", "Tanqidchi", self.critic.gate))
        self.agents: list[Agent] = [self.news, self.analyst, self.security, self.risk, self.execution, self.performance,
                                    self.earnings, self.macro, self.critic]
        self.halted = False
        self.pending: Command | None = None   # tasdiq kutayotgan buyruq
        self.config_path: str | None = None
        self.bus.subscribe("halt", self.on_halt)

    # ---------- holatni saqlash (qayta ishga tushganda portfel yo'qolmasligi uchun) ----------
    def save_state(self) -> None:
        import json
        from dataclasses import asdict
        st = self.risk.rm.state
        self.journal.set_state("portfolio", json.dumps({
            "cash": self.broker.cash, "starting_cash": self.cfg.starting_cash, "deposit_krw": self.cfg.deposit_krw,
            "positions": [asdict(p) for p in self.broker.positions.values()],
            "last_prices": self.broker.last_prices,
            "mode": self.controls.mode, "risk_scale": self.controls.risk_scale, "perf_mult": self.risk.perf_mult,
            "peak_equity": st.peak_equity, "halted": self.halted, "halt_reason": st.halt_reason,
            "symbols": list(self.cfg.symbols),
        }))

    def load_state(self) -> bool:
        import json
        from .broker import Position
        raw = self.journal.get_state("portfolio")
        if not raw:
            self._add_alt_etfs_once()
            return False
        d = json.loads(raw)
        self.broker.cash = d["cash"]
        self.broker.positions = {p["symbol"]: Position(**p) for p in d["positions"]}
        self.broker.last_prices.update(d.get("last_prices", {}))
        self.cfg.starting_cash, self.cfg.deposit_krw = d["starting_cash"], d.get("deposit_krw", self.cfg.deposit_krw)
        self.controls.mode, self.controls.risk_scale = d["mode"], d["risk_scale"]
        self.risk.perf_mult = d.get("perf_mult", 1.0)
        st = self.risk.rm.state
        st.peak_equity, st.halt_reason = d["peak_equity"], d.get("halt_reason", "")
        st.halted = self.halted = d.get("halted", False)
        if d.get("symbols"):
            self.cfg.symbols = list(d["symbols"])
        self._add_alt_etfs_once()
        return True

    def _add_alt_etfs_once(self) -> None:
        """Bir marta: himoya ETF'larini (oltin, obligatsiya, dollar, bitkoin) eski kuzatuv ro'yxatiga qo'shadi."""
        if self.journal.get_state("alt_etfs_v1"):
            return
        for s in ("GLD", "TLT", "UUP", "IBIT"):
            if s not in self.cfg.symbols:
                self.cfg.symbols.append(s)
        self.journal.set_state("alt_etfs_v1", "1")

    def reset_capital(self, krw: float, ts: int = 0) -> None:
        """Virtual hisobni yangi kapital bilan qaytadan boshlaydi (faqat paper)."""
        from .risk import RiskManager
        self.execution.close_all(ts, "kapital o'zgartirildi")
        self.cfg.deposit_krw = krw
        self.cfg.starting_cash = krw / self.cfg.usd_krw if self.cfg.currency == "USD" else krw
        self.broker.cash = self.cfg.starting_cash
        self.risk.rm = RiskManager(self.cfg.risk, self.cfg.starting_cash)
        self.halted = False
        self.journal.log(ts, "reset", f"yangi kapital {krw:,.0f} won")
        if self.config_path:
            import json
            from pathlib import Path
            p = Path(self.config_path)
            if p.exists():
                data = json.loads(p.read_text(encoding="utf-8"))
                data["deposit_krw"] = krw
                p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        self.save_state()

    def add(self, agent: Agent) -> None:
        """Yangi agentni jamoaga qo'shish (masalan, makroiqtisod tahlilchisi, hisobot agenti)."""
        self.agents.append(agent)

    def _audit(self, m: Message) -> None:
        try:
            self.office.on_message(m.topic, m.sender, m.data)
        except Exception:  # ofis ko'rinishi savdoga hech qachon xalaqit bermasin
            pass
        if m.topic in ("rejected", "filled", "halt", "risk.adjust", "trade.closed"):
            info = {k: v for k, v in m.data.items() if k != "trade"}
            self.journal.log(m.ts, m.topic, f"[{m.sender}] {info}")

    def on_halt(self, m: Message) -> None:
        self.halted = True
        self.execution.close_all(m.ts, "kill switch: " + m.data["reason"])

    def on_bar(self, symbol: str, history: list[Candle]) -> None:
        if self.halted:
            return
        ts = history[-1].ts
        self.history[symbol] = history
        self.broker.mark(symbol, history[-1].close)
        self.risk.new_bar(ts)
        if self.halted:
            return
        self.bus.publish(Message("bar", "market", {"symbol": symbol, "history": history}, ts))

    def record_equity(self, ts: int) -> None:
        self.journal.add_equity(ts, self.broker.equity())

    def team(self) -> list[tuple[str, str]]:
        return [(a.name, a.role) for a in [self, *self.agents]]


# ---------------- foydalanuvchi bilan muloqot ----------------

def handle_command(sup: "Supervisor", text: str, ts: int = 0) -> str:
    """Foydalanuvchi matnini buyruqqa aylantiradi va bajaradi. Xavfsizlik limitlari o'zgarmaydi."""
    cmd: Command = parse(text)
    sup.office.on_message("command", "user", {"text": text})
    control = {"set_mode", "close_all", "close_one", "capital", "confirm", "risk", "refuse", "watch_add", "watch_remove"}
    free_text = cmd.action == "unknown" or cmd.note.startswith('"') or (len(text.split()) >= 4 and cmd.action not in control)
    if free_text and sup.brain is not None and sup.brain.enabled:
        smart = _brain_answer(sup, text, ts)
        if smart:
            return smart
    sup.journal.log(ts, "command", f"{text!r} -> {cmd.action} {cmd.value or ''}")
    pending, sup.pending = sup.pending, None
    if cmd.action == "confirm":
        if pending and pending.action == "capital":
            sup.reset_capital(pending.value, ts)
            return (f"Bajarildi. Virtual hisob {pending.value:,.0f} won bilan qaytadan boshlandi. "
                    "Eski virtual pozitsiyalar yopildi.")
        return "Tasdiqlanadigan buyruq yo'q."
    if cmd.action == "capital":
        if not 10_000 <= cmd.value <= 100_000_000:
            return "Kapital 10 000 va 100 000 000 won oralig'ida bo'lishi kerak."
        sup.pending = cmd
        return (f"Virtual kapitalni {cmd.value:,.0f} won qilaymi? Bu virtual hisobni noldan boshlaydi "
                f"(hozirgi virtual pozitsiyalar yopiladi). Tasdiqlash uchun \"ha\" deb yozing.")
    if cmd.action == "set_mode":
        sup.controls.mode = cmd.value
        extra = " Ochiq pozitsiyalar stop-loss bilan himoyada qoladi." if sup.broker.positions else ""
        return f"Qabul qilindi. Rejim: {MODES[cmd.value]}.{extra}"
    if cmd.action == "close_all":
        n = len(sup.broker.positions)
        sup.execution.close_all(ts, "foydalanuvchi buyrug'i: hammasini sot")
        sup.controls.mode = "sell_only"
        return f"{n} ta virtual pozitsiya yopildi. Rejim: faqat sotish (yangi xarid uchun \"savdo qil\" deb yozing)."
    if cmd.action == "risk":
        sup.controls.risk_scale = cmd.value
        pct = sup.cfg.risk.risk_per_trade_pct * cmd.value
        return f"Risk o'rnatildi: bitta savdoda kapitalning {pct:.2f}% (chegara {sup.cfg.risk.risk_per_trade_pct}%)."
    prefix = f"({cmd.note})\n" if cmd.note and cmd.action not in ("refuse", "watch_add", "watch_remove") else ""
    extra = _extra_command(sup, cmd, ts)
    if extra is not None:
        return prefix + extra
    if cmd.action == "status":
        return prefix + status_text(sup)
    if cmd.action == "advice":
        return prefix + advice_text(sup)
    if cmd.action == "refuse":
        return "Bajarilmaydi. " + cmd.note
    if cmd.action == "help":
        return prefix + HELP
    return "Tushunmadim. \"yordam\" deb yozing, buyruqlar ro'yxatini ko'rsataman."


MAX_WATCHLIST = 20


def _tgt(x: float) -> str:
    return f"{x:.2f}" if x != float("inf") else "yo'q (trailing stop)"


def _history(sup: "Supervisor", sym: str) -> list[Candle]:
    """Aksiya tarixi: avval xotiradan, bo'lmasa (ro'yxatda yo'q aksiya) internetdan yuklaydi."""
    h = sup.history.get(sym)
    if h:
        return h
    if sup.data_source is not None:
        try:
            h = sup.data_source.candles(sym, "1d", limit=300)
            if h:
                sup.history[sym] = h
                return h
        except Exception:
            pass
    return []


def _pct(a: float, b: float) -> str:
    return f"{(a / b - 1) * 100:+.1f}%" if b else "—"


def _metrics(sup: "Supervisor", sym: str) -> dict | None:
    from .indicators import atr, ema, rsi
    c = sup.cfg.strategy
    h = _history(sup, sym)
    if len(h) < c.slow_ema + 2:
        return None
    closes = [x.close for x in h]
    f, sl = ema(closes, c.fast_ema), ema(closes, c.slow_ema)
    px = closes[-1]
    m = {
        "px": px, "prev": closes[-2], "fast": f[-1], "slow": sl[-1],
        "rsi": rsi(closes, c.rsi_period)[-1],
        "atr": atr([x.high for x in h], [x.low for x in h], closes, c.atr_period)[-1],
        "m1": closes[-22] if len(closes) > 22 else closes[0],
        "m3": closes[-64] if len(closes) > 64 else closes[0],
        "y1": closes[-253] if len(closes) > 253 else closes[0],
        "hi": max(closes[-252:]),
    }
    # reyting: trend (EMA farqi), 3 oylik momentum, yuqori nuqtaga yaqinlik; RSI juda baland bo'lsa jarima
    trend = (m["fast"] / m["slow"] - 1) * 100
    mom = (px / m["m3"] - 1) * 100
    near_hi = (px / m["hi"] - 1) * 100
    m["score"] = trend * 2 + mom + near_hi - max(0.0, m["rsi"] - 72) * 1.5
    m["trend_up"] = m["fast"] > m["slow"]
    return m


def _symbol_text(sup: "Supervisor", sym: str) -> str:
    from .universe import ALLOWED
    c = sup.cfg.strategy
    m = _metrics(sup, sym)
    name = ALLOWED.get(sym, sym)
    if not m:
        return f"{sym} ({name}): ma'lumot yuklab bo'lmadi yoki hali yetarli emas."
    lines = [f"{sym} — {name}",
             f"Narx: {m['px']:.2f} (kun {_pct(m['px'], m['prev'])}, oy {_pct(m['px'], m['m1'])}, "
             f"3 oy {_pct(m['px'], m['m3'])}, yil {_pct(m['px'], m['y1'])})",
             f"Yillik eng yuqori narxdan: {_pct(m['px'], m['hi'])}",
             f"Trend: {'o' + chr(39) + 'sish' if m['trend_up'] else 'pasayish'} (EMA{c.fast_ema} {m['fast']:.2f} / EMA{c.slow_ema} {m['slow']:.2f}), RSI {m['rsi']:.0f}"]
    if sym in sup.broker.positions:
        p = sup.broker.positions[sym]
        lines.append(f"Pozitsiyada: kirish {p.entry:.2f}, natija {_pct(m['px'], p.entry)}, stop {p.stop:.2f}, maqsad {_tgt(p.target)}")
    elif m["trend_up"] and m["rsi"] > c.rsi_max_entry:
        lines.append("Ko'rinish: trend kuchli, lekin narx qizib ketgan (RSI yuqori) — tushishini kutish ma'qul.")
    elif m["trend_up"]:
        lines.append(f"Ko'rinish: trend ijobiy. Kirsa, stop taxminan {m['px'] - c.atr_stop_mult * m['atr']:.2f} bo'lardi.")
    else:
        lines.append("Ko'rinish: trend salbiy — Abobey bu yerda xarid qilmaydi.")
    news = sup.risk.news_state.get(sym)
    if news and news.get("block"):
        lines.append("Yangiliklar: XAVF — " + news["reason"])
    left = sup.earnings.days_to(sym, int(datetime.now(timezone.utc).timestamp() * 1000))
    if left is not None:
        lines.append(f"Keyingi moliyaviy hisobot: ~{left:.0f} kundan keyin" + (" (narx keskin o'zgarishi mumkin)" if left <= 7 else ""))
    if sym not in sup.cfg.symbols:
        lines.append(f"Kuzatuv ro'yxatida yo'q. Qo'shish: \"{sym} qo'sh\"")
    lines.append("(Moliyaviy maslahat emas, virtual savdo uchun tahlil.)")
    return "\n".join(lines)


def why_text(sup: "Supervisor") -> str:
    """Nega savdo qilinmayapti (yoki nima qilinyapti): agentlarning hozirgi to'siqlari."""
    now = int(datetime.now(timezone.utc).timestamp() * 1000)
    r, m = sup.cfg.risk, sup.cfg.money
    out = []
    eq = sup.broker.equity()
    chg = eq - sup.cfg.starting_cash
    if sup.broker.positions:
        out.append(f"Ochiq pozitsiyalar: {', '.join(sup.broker.positions)}. Kapital o'zgarishi ({m(chg)}) shu pozitsiyalar narxidan.")
    else:
        out.append(f"Hozir ochiq pozitsiya yo'q, pul naqd turibdi. Kapitaldagi kichik farq ({m(chg)}) "
                   "oldingi savdolar komissiyasi yoki dollar/won kursi o'zgarishidan.")
    if sup.halted:
        out.append("Agent favqulodda to'xtatilgan: " + sup.risk.rm.state.halt_reason)
    if sup.controls.mode != "normal":
        out.append(f"Siz rejimni o'zgartirgansiz: {MODES[sup.controls.mode]}. Qaytarish: \"savdo qil\".")
    block = sup.macro.gate({"symbol": "SPY"}, now)
    if block:
        out.append(f"Makro agent aksiya xaridini to'xtatib turibdi: {block}. Shu paytda faqat oltin, "
                   "obligatsiya, dollar va bitkoin ETF'lari ko'riladi.")
    if len(sup.broker.positions) >= r.max_open_positions:
        out.append(f"Pozitsiyalar soni chegarada ({r.max_open_positions}).")
    up, near = [], []
    for s_ in sup.cfg.symbols:
        mt = _metrics(sup, s_)
        if mt and mt["trend_up"]:
            up.append(s_)
        elif mt and mt["fast"] > mt["slow"] * 0.97:
            near.append(s_)
    if up:
        out.append(f"O'sish trendidagi aktivlar: {', '.join(up[:8])}. Lekin Abobey faqat yangi trend boshlanganda "
                   "(EMA kesishuvi) kiradi: kech kirish 10 yillik sinovda foydani kamaytirgan.")
    if near:
        out.append(f"Signalga yaqinlari: {', '.join(near[:6])} (trend burilishiga oz qoldi).")
    rej = [msg for _, _, msg in sup.journal.events("rejected")][-3:]
    if rej:
        out.append("Oxirgi rad etilgan takliflar: " + " | ".join(x[:110] for x in rej))
    out.append("Abobey signal bo'lmasa majburan savdo qilmaydi: bu kapitalni himoya qiladi.")
    return "\n".join(out)


def _brain_state(sup: "Supervisor") -> str:
    return (status_text(sup) + "\n\nWHY NOT TRADING / BLOCKERS:\n" + why_text(sup) +
            "\n\nWatchlist: " + ", ".join(sup.cfg.symbols))


def _brain_answer(sup: "Supervisor", text: str, ts: int) -> str | None:
    """Claude miyasi: erkin gapga javob + xavfsiz buyruqlar. Xato bo'lsa None (oddiy tushunishga qaytiladi)."""
    from .brain import FORBIDDEN_ACTIONS
    res = sup.brain.decide(text, _brain_state(sup))
    if not res:
        return None
    reply, cmds = res
    parts = [reply]
    for c in cmds:
        sub = parse(c)
        if sub.action in FORBIDDEN_ACTIONS or sub.action in ("unknown", "help"):
            continue
        out = _extra_command(sup, sub, ts)
        if out is None:
            if sub.action == "set_mode":
                sup.controls.mode = sub.value
                out = f"Rejim: {MODES[sub.value]}."
            elif sub.action == "status":
                out = status_text(sup)
            elif sub.action == "advice":
                out = advice_text(sup)
        if out and out not in parts:
            parts.append(out)
    return "\n\n".join(parts)


def _extra_command(sup: "Supervisor", cmd: Command, ts: int) -> str | None:
    """Ma'lumot va kuzatuv ro'yxati buyruqlari. None — bu yerda ishlanmaydigan buyruq."""
    from .universe import ALLOWED, ALT_ETFS, ETFS, KR_LARGE_CAPS, US_LARGE_CAPS
    a, sym = cmd.action, cmd.value
    if a == "why":
        return why_text(sup)
    if a == "scan":
        sup.scan_requested = True
        return "Jamoa bozorni hozir qayta tekshiradi (20 soniya ichida). Signal bo'lsa, limitlar ichida savdo qiladi va sizga yozadi."
    if a == "push":
        sup.scan_requested = True
        if sup.controls.mode in ("watch_only", "paused", "sell_only"):
            sup.controls.mode = "normal"
        return ("Tushundim, ishga kirishdim: jamoa bozorni hozir qayta tekshiradi va signal bo'lsa darhol kiradi.\n"
                "Halol aytsam, foydani majburlab bo'lmaydi. Hozir nima to'sib turibdi:\n\n" + why_text(sup))
    if a == "symbol":
        return _symbol_text(sup, sym)
    if a == "price":
        h = _history(sup, sym)
        if len(h) < 2:
            return f"{sym}: narxni olib bo'lmadi."
        return (f"{sym} ({ALLOWED.get(sym, sym)}): {h[-1].close:.2f}, kunlik o'zgarish {_pct(h[-1].close, h[-2].close)} "
                "(oxirgi yopilgan kun narxi)")
    if a == "close_one":
        if sup.execution.close_one(sym, ts, "foydalanuvchi buyrug'i"):
            return f"{sym} virtual pozitsiyasi yopildi."
        return f"{sym} bo'yicha ochiq pozitsiya yo'q."
    if a == "manual_buy":
        added = ""
        if sym not in sup.cfg.symbols and len(sup.cfg.symbols) < MAX_WATCHLIST:
            sup.cfg.symbols.append(sym)
            added = f" {sym} kuzatuv ro'yxatiga qo'shildi: signal chiqishi bilan Abobey o'zi xarid qiladi."
        return ("Qo'lda xarid qilmayman: har bir xarid faqat strategiya signali va risk limitlari bilan bo'ladi, "
                "aks holda his-tuyg'u bilan savdo boshlanadi." + added + "\n\n" + _symbol_text(sup, sym))
    if a == "watchlist":
        return "Kuzatuv ro'yxati (" + str(len(sup.cfg.symbols)) + f"/{MAX_WATCHLIST}):\n" + "\n".join(
            f"• {s} — {ALLOWED.get(s, s)}" for s in sup.cfg.symbols) + "\nQo'shish: \"AMZN qo'sh\", olib tashlash: \"AMZN olib tashla\""
    if a == "watch_add":
        if not sym:
            return "Qaysi aksiyani qo'shay? Masalan: \"AMZN qo'sh\". Ro'yxat: \"kompaniyalar\"."
        if sym in sup.cfg.symbols:
            return f"{sym} allaqachon ro'yxatda."
        if len(sup.cfg.symbols) >= MAX_WATCHLIST:
            return f"Ro'yxat to'la ({MAX_WATCHLIST} ta). Avval birini olib tashlang."
        sup.cfg.symbols.append(sym)
        return f"{sym} ({ALLOWED[sym]}) kuzatuv ro'yxatiga qo'shildi. Keyingi tekshiruvda tahlil qilinadi."
    if a == "watch_remove":
        if not sym or sym not in sup.cfg.symbols:
            return "Bu aksiya ro'yxatda yo'q. Ro'yxatni ko'rish: \"ro'yxat\"."
        if len(sup.cfg.symbols) <= 1:
            return "Ro'yxatda kamida bitta aksiya qolishi kerak."
        sup.cfg.symbols.remove(sym)
        note = " Ochiq pozitsiyasi stop-loss bilan himoyada qoladi." if sym in sup.broker.positions else ""
        return f"{sym} ro'yxatdan olib tashlandi.{note}"
    if a == "top":
        rows = []
        for s_ in sup.cfg.symbols:
            m = _metrics(sup, s_)
            if m:
                rows.append((m["score"], s_, m))
        if not rows:
            return "Hali yetarli ma'lumot yo'q. Birinchi tekshiruvdan keyin qayta so'rang."
        rows.sort(reverse=True)
        out = ["Eng kuchli aksiyalar (trend + momentum reytingi):"]
        for i, (sc, s_, m) in enumerate(rows[:7], 1):
            state = "pozitsiyada" if s_ in sup.broker.positions else ("trend +" if m["trend_up"] else "trend −")
            out.append(f"{i}. {s_}: 3 oy {_pct(m['px'], m['m3'])}, RSI {m['rsi']:.0f}, {state}")
        out.append("Abobey faqat trend ijobiy va signal chiqqanda xarid qiladi. (Moliyaviy maslahat emas.)")
        return "\n".join(out)
    if a == "news":
        items = sup.news.latest or []
        if sym:
            from .universe import NEWS_ALIASES
            keys = [k.lower() for k in NEWS_ALIASES.get(sym, [])] + [sym.lower()]
            items = [i for i in items if sym in (getattr(i, "tickers", None) or [])
                     or any(k in i.title.lower() for k in keys)]
        if not items:
            return "Hozircha mos yangilik yo'q (yangiliklar har tekshiruvda yangilanadi)."
        items = sorted(items, key=lambda i: -abs(getattr(i, "score", 0.0)))[:6]
        out = ["Muhim yangiliklar" + (f" ({sym})" if sym else "") + ":"]
        for i in items:
            out.append(f"• [{i.source}] {getattr(i, 'summary_uz', '') or i.title}")
        return "\n".join(out)
    if a == "trades":
        trades = sup.journal.trades()[-10:]
        if not trades:
            return "Hali yopilgan savdo yo'q."
        m = sup.cfg.money
        out = ["Oxirgi savdolar:"]
        for t in reversed(trades):
            day = datetime.fromtimestamp(t.exit_ts / 1000, timezone.utc).strftime("%m-%d")
            out.append(f"• {day} {t.symbol}: {t.entry:.2f} → {t.exit:.2f}, {m(t.pnl)} ({t.exit_reason})")
        return "\n".join(out)
    if a == "report":
        from .analyzer import compute_stats
        trades = sup.journal.trades()
        st = compute_stats(trades, sup.journal.equity_curve())
        eq, m = sup.broker.equity(), sup.cfg.money
        pf = "∞" if st.profit_factor == float("inf") else f"{st.profit_factor:.2f}"
        lines = [f"Hisobot (virtual):",
                 f"Kapital: {m(eq)} ({(eq / sup.cfg.starting_cash - 1) * 100:+.2f}%)",
                 f"Savdolar: {st.trades}, yutuq foizi {st.win_rate:.0f}%, profit factor {pf}",
                 f"Maksimal pasayish: {st.max_drawdown_pct:.1f}%"]
        if st.trades < 30:
            lines.append("Savdolar hali kam (30 dan kam) — xulosa uchun erta.")
        return "\n".join(lines)
    if a == "strategy":
        c, r = sup.cfg.strategy, sup.cfg.risk
        return ("Strategiya: trendga ergashish (faqat xarid, leverage yo'q).\n"
                f"• Kirish: EMA{c.fast_ema} EMA{c.slow_ema} dan yuqoriga kesib o'tganda, RSI {c.rsi_min_entry:.0f}–{c.rsi_max_entry:.0f}\n"
                f"• Stop-loss: kirish − {c.atr_stop_mult:g}×ATR; maqsad: {c.reward_risk:g}R\n"
                f"• Bitta savdoda risk: {r.risk_per_trade_pct}%, kunlik zarar chegarasi {r.daily_loss_limit_pct}%, "
                f"umumiy pasayish {r.max_drawdown_pct}% bo'lsa to'xtaydi\n"
                "• Faqat yirik ishonchli kompaniyalar, yomon yangilikda kirmaydi.\n"
                "• Aksiya bozori tushganda (S&P 500 pasayishda yoki VIX>30) aksiya olmaydi, oltin (GLD), "
                "obligatsiya (TLT), dollar (UUP) va bitkoin (IBIT) ETF'larida signal izlaydi.\n"
                "Maqsad: kichik, barqaror o'sish. Kunlik katta foyda va'da qilinmaydi.")
    if a == "universe":
        fmt = lambda d: ", ".join(d)  # noqa: E731
        return ("Ruxsat etilgan kompaniyalar:\nAQSh: " + fmt(US_LARGE_CAPS) + "\nKoreya: " +
                ", ".join(f"{k} ({v})" for k, v in KR_LARGE_CAPS.items()) + "\nETF: " + fmt(ETFS) +
                "\nHimoya ETF'lari: " + ", ".join(f"{k} ({v})" for k, v in ALT_ETFS.items()) +
                "\nKuzatuvga qo'shish: \"AMZN qo'sh\"")
    return None


def status_text(sup: "Supervisor") -> str:
    m = sup.cfg.money
    eq = sup.broker.equity()
    ret = (eq / sup.cfg.starting_cash - 1) * 100
    lines = [f"Kapital: {m(eq)} ({ret:+.2f}%), naqd: {m(sup.broker.cash)}",
             f"Boshlang'ich: {m(sup.cfg.starting_cash)} (virtual pul)",
             f"Rejim: {MODES[sup.controls.mode]}",
             "Bozor (Makro agent): " + sup.macro.summary(int(datetime.now(timezone.utc).timestamp() * 1000)),
             f"Risk: savdoga {sup.cfg.risk.risk_per_trade_pct * sup.controls.risk_scale * sup.risk.perf_mult:.2f}%"]
    if sup.halted:
        lines.append("DIQQAT: agent to'xtatilgan — " + sup.risk.rm.state.halt_reason)
    if sup.broker.positions:
        lines.append("Pozitsiyalar:")
        for s, p in sup.broker.positions.items():
            px = sup.broker.last_prices.get(s, p.entry)
            left = sup.earnings.days_to(s, int(datetime.now(timezone.utc).timestamp() * 1000))
            ewarn = f" ⚠️ hisobotga ~{left:.0f} kun" if left is not None and left <= 7 else ""
            lines.append(f"• {s}: {p.qty:.4g} dona ({m(p.qty * px)}), kirish {p.entry:.2f}, hozir {px:.2f} "
                         f"({(px / p.entry - 1) * 100:+.1f}%), stop {p.stop:.2f}, maqsad {_tgt(p.target)}{ewarn}")
    else:
        lines.append("Ochiq pozitsiya yo'q.")
    return "\n".join(lines)


def advice_text(sup: "Supervisor") -> str:
    """Har bir aksiya bo'yicha qisqa tahlil. Bu moliyaviy maslahat emas, agentlarning ko'rinishi."""
    from .indicators import atr, ema, rsi
    c = sup.cfg.strategy
    out = ["Abobey tahlili (moliyaviy maslahat emas):"]
    for sym in sup.cfg.symbols:
        h = sup.history.get(sym)
        if not h or len(h) < c.slow_ema + 2:
            out.append(f"• {sym}: ma'lumot hali yetarli emas")
            continue
        closes = [x.close for x in h]
        f, s_ = ema(closes, c.fast_ema)[-1], ema(closes, c.slow_ema)[-1]
        r = rsi(closes, c.rsi_period)[-1]
        a = atr([x.high for x in h], [x.low for x in h], closes, c.atr_period)[-1]
        px = closes[-1]
        trend = "o'sish trendi" if f > s_ else "pasayish trendi"
        news = sup.risk.news_state.get(sym)
        news_txt = ("yangiliklar: XAVF — " + news["reason"]) if news and news["block"] else "yangiliklar: normal"
        if sym in sup.broker.positions:
            p = sup.broker.positions[sym]
            view = f"pozitsiyada; stop {p.stop:.2f}, maqsad {_tgt(p.target)}"
        elif f > s_ and c.rsi_min_entry <= r <= c.rsi_max_entry:
            view = f"trend ijobiy, lekin kirish faqat yangi kesishuvda; taxminiy stop {px - c.atr_stop_mult * a:.2f}"
        elif f > s_ and r > c.rsi_max_entry:
            view = "trend ijobiy, lekin haddan tashqari qizigan (RSI yuqori) — kutish"
        else:
            view = "kirish sharti yo'q — kutish"
        out.append(f"• {sym} {px:.2f}: {trend}, RSI {r:.0f}; {view}; {news_txt}")
    if sup.news.latest:
        from .news_ai import digest
        out.append("")
        out.append(digest(sup.news.latest))
    out.append(f"Rejim: {MODES[sup.controls.mode]}. Yangiliklar tahlili: {sup.news.mode_text}.")
    return "\n".join(out)


def backtest(cfg: Config, data: dict[str, list[Candle]], journal: Journal | None = None) -> Supervisor:
    sup = Supervisor(cfg, journal)
    from .events import estimate_earnings
    data = dict(data)
    macro = {k: data.pop(k) for k in ("^VIX",) if k in data}
    if "^VIX" in macro:
        sup.macro.set_vix(macro["^VIX"])
    if "SPY" in data:
        sup.macro.set_spy(data["SPY"])
    for sym, cs in data.items():  # hisobot sanalari oldindan ma'lum bo'ladi (kalendar), shuning uchun butun tarixdan
        sup.earnings.known[sym] = estimate_earnings(cs)
    warm = sup.analyst.strategy.warmup
    # sanalar bo'yicha birlashtirish (turli birjalarda dam olish kunlari farq qiladi)
    by_ts: dict[int, dict[str, int]] = {}
    for sym, cs in data.items():
        for i, c in enumerate(cs):
            by_ts.setdefault(c.ts // 86_400_000 if cfg.timeframe == "1d" else c.ts, {})[sym] = i
    last_ts = 0
    for key in sorted(by_ts):
        for sym, i in by_ts[key].items():
            if i >= warm:
                sup.on_bar(sym, data[sym][: i + 1])
                last_ts = data[sym][i].ts
        if last_ts:
            sup.record_equity(last_ts)
    sup.execution.close_all(last_ts + 1, "backtest oxiri")
    sup.record_equity(last_ts + 1)
    sup.journal.commit()
    return sup
