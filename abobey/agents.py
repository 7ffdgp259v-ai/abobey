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
        bus.subscribe("proposal", self.on_proposal)

    def check(self, d: dict) -> str | None:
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
        problem = self.check(m.data)
        if problem:
            self.say("rejected", m.ts, symbol=m.data["symbol"], by=self.name, reason=problem)
        else:
            self.say("proposal.vetted", m.ts, **m.data)


class RiskAgent(Agent):
    name, role = "risk", "Pozitsiya hajmi, kunlik/umumiy zarar limitlari, kill switch"

    def __init__(self, bus: Bus, cfg: Config, broker: PaperBroker, controls: Controls | None = None):
        super().__init__(bus)
        self.cfg, self.broker = cfg, broker
        self.controls = controls or Controls()
        self.perf_mult = 1.0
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
        self.rm.state.risk_multiplier = self.perf_mult * self.controls.risk_scale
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

    def __init__(self, bus: Bus, broker: PaperBroker):
        super().__init__(bus)
        self.broker = broker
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

    def close_all(self, ts: int, reason: str) -> None:
        for sym in list(self.broker.positions):
            self._close(sym, self.broker.last_prices.get(sym, self.broker.positions[sym].entry), ts, reason)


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
        self.execution = ExecutionAgent(self.bus, self.broker)
        self.analyst = AnalystAgent(self.bus, cfg, self.broker, self.controls)
        self.security = SecurityAgent(self.bus, cfg, controls=self.controls)
        self.risk = RiskAgent(self.bus, cfg, self.broker, self.controls)
        self.performance = PerformanceAgent(self.bus, self.journal)
        self.news = NewsAgent(self.bus, cfg, use_ai=news_ai)
        self.agents: list[Agent] = [self.news, self.analyst, self.security, self.risk, self.execution, self.performance]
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
        }))

    def load_state(self) -> bool:
        import json
        from .broker import Position
        raw = self.journal.get_state("portfolio")
        if not raw:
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
        return True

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
    if cmd.action == "status":
        return status_text(sup)
    if cmd.action == "advice":
        return advice_text(sup)
    if cmd.action == "refuse":
        return "Bajarilmaydi. " + cmd.note
    if cmd.action == "help":
        return HELP
    return "Tushunmadim. \"yordam\" deb yozing, buyruqlar ro'yxatini ko'rsataman."


def status_text(sup: "Supervisor") -> str:
    m = sup.cfg.money
    eq = sup.broker.equity()
    ret = (eq / sup.cfg.starting_cash - 1) * 100
    lines = [f"Kapital: {m(eq)} ({ret:+.2f}%), naqd: {m(sup.broker.cash)}",
             f"Boshlang'ich: {m(sup.cfg.starting_cash)} (virtual pul)",
             f"Rejim: {MODES[sup.controls.mode]}",
             f"Risk: savdoga {sup.cfg.risk.risk_per_trade_pct * sup.controls.risk_scale * sup.risk.perf_mult:.2f}%"]
    if sup.halted:
        lines.append("DIQQAT: agent to'xtatilgan — " + sup.risk.rm.state.halt_reason)
    if sup.broker.positions:
        lines.append("Pozitsiyalar:")
        for s, p in sup.broker.positions.items():
            px = sup.broker.last_prices.get(s, p.entry)
            lines.append(f"• {s}: {p.qty:.4g} dona ({m(p.qty * px)}), kirish {p.entry:.2f}, hozir {px:.2f} "
                         f"({(px / p.entry - 1) * 100:+.1f}%), stop {p.stop:.2f}, maqsad {p.target:.2f}")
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
            view = f"pozitsiyada; stop {p.stop:.2f}, maqsad {p.target:.2f}"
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
