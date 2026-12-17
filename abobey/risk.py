"""Risk menejeri: har bir buyurtma shu yerdan o'tadi. Rad etish sababi har doim qaytariladi."""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import RiskConfig


@dataclass
class RiskState:
    peak_equity: float
    day: str = ""
    day_start_equity: float = 0.0
    trades_today: int = 0
    loss_streak: int = 0
    pause_left: int = 0
    halted: bool = False
    halt_reason: str = ""
    risk_multiplier: float = 1.0   # o'z-o'zini tahlil qilish natijasida o'zgaradi (0.25..1.0)
    news_block: bool = False
    news_reason: str = ""


@dataclass
class Decision:
    allowed: bool
    qty: float = 0.0
    reason: str = ""


class RiskManager:
    def __init__(self, cfg: RiskConfig, equity: float):
        self.cfg = cfg
        self.state = RiskState(peak_equity=equity, day_start_equity=equity)

    # --- holatni yangilash ---
    def on_new_bar(self, day: str, equity: float) -> None:
        st = self.state
        if day != st.day:
            st.day, st.day_start_equity, st.trades_today = day, equity, 0
        st.peak_equity = max(st.peak_equity, equity)
        dd = (st.peak_equity - equity) / st.peak_equity * 100
        if dd >= self.cfg.max_drawdown_pct and not st.halted:
            st.halted = True
            st.halt_reason = f"maksimal pasayish {dd:.1f}% ≥ {self.cfg.max_drawdown_pct}% — agent to'xtatildi"
        if st.pause_left > 0:
            st.pause_left -= 1

    def on_trade_closed(self, pnl: float) -> None:
        st = self.state
        if pnl < 0:
            st.loss_streak += 1
            if st.loss_streak >= self.cfg.loss_streak_pause:
                st.pause_left = self.cfg.pause_bars
                st.loss_streak = 0
        else:
            st.loss_streak = 0

    def set_news_block(self, block: bool, reason: str = "") -> None:
        self.state.news_block, self.state.news_reason = block, reason

    # --- asosiy tekshiruv ---
    def check_entry(self, equity: float, cash: float, open_positions: int, price: float, stop: float) -> Decision:
        c, st = self.cfg, self.state
        if st.halted:
            return Decision(False, reason=st.halt_reason)
        day_loss = (st.day_start_equity - equity) / st.day_start_equity * 100 if st.day_start_equity else 0
        if day_loss >= c.daily_loss_limit_pct:
            return Decision(False, reason=f"kunlik zarar limiti ({day_loss:.1f}%)")
        if st.pause_left > 0:
            return Decision(False, reason=f"ketma-ket zararlardan keyin tanaffus ({st.pause_left} sham)")
        if st.news_block:
            return Decision(False, reason=f"yangiliklar xavfi: {st.news_reason}")
        if open_positions >= c.max_open_positions:
            return Decision(False, reason="ochiq pozitsiyalar limiti")
        if st.trades_today >= c.max_trades_per_day:
            return Decision(False, reason="kunlik savdolar soni limiti")
        if stop <= 0 or stop >= price:
            return Decision(False, reason="stop-loss noto'g'ri")
        risk_amount = equity * c.risk_per_trade_pct / 100 * st.risk_multiplier
        qty = risk_amount / (price - stop)
        qty = min(qty, equity * c.max_position_pct / 100 / price, cash * 0.98 / price)
        if qty * price < c.min_order_value:
            return Decision(False, reason=f"buyurtma juda kichik ({qty * price:.2f} < {c.min_order_value})")
        st.trades_today += 1
        return Decision(True, qty=qty, reason=f"risk {risk_amount:.2f} USDT, multiplikator {st.risk_multiplier:.2f}")
