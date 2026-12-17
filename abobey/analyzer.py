"""O'z-o'zini tahlil: natijalarni o'lchaydi va risk darajasini moslashtiradi."""
from __future__ import annotations

from dataclasses import dataclass

from .journal import Trade


@dataclass
class Stats:
    trades: int
    win_rate: float
    profit_factor: float
    expectancy: float
    total_pnl: float
    max_drawdown_pct: float
    avg_win: float
    avg_loss: float


def compute_stats(trades: list[Trade], equity_curve: list[tuple[int, float]] | None = None) -> Stats:
    wins = [t.pnl for t in trades if t.pnl > 0]
    losses = [t.pnl for t in trades if t.pnl <= 0]
    gp, gl = sum(wins), -sum(losses)
    pf = gp / gl if gl > 0 else (float("inf") if gp > 0 else 0.0)
    n = len(trades)
    mdd = 0.0
    if equity_curve:
        peak = equity_curve[0][1]
        for _, e in equity_curve:
            peak = max(peak, e)
            mdd = max(mdd, (peak - e) / peak * 100)
    return Stats(
        trades=n,
        win_rate=len(wins) / n * 100 if n else 0.0,
        profit_factor=pf,
        expectancy=(gp - gl) / n if n else 0.0,
        total_pnl=gp - gl,
        max_drawdown_pct=mdd,
        avg_win=gp / len(wins) if wins else 0.0,
        avg_loss=-gl / len(losses) if losses else 0.0,
    )


def adapt_risk_multiplier(recent: list[Trade], current: float, window: int = 10) -> tuple[float, str]:
    """Oxirgi savdolar yomon bo'lsa — riskni kamaytiradi; yaxshi bo'lsa — asta-sekin tiklaydi (1.0 dan oshmaydi)."""
    last = recent[-window:]
    if len(last) < 5:
        return current, "statistika hali yetarli emas"
    st = compute_stats(last)
    if st.profit_factor < 0.8:
        new = max(0.25, current * 0.5)
        return new, f"oxirgi {len(last)} savdo PF={st.profit_factor:.2f} — risk kamaytirildi"
    if st.profit_factor > 1.3:
        new = min(1.0, current * 1.25)
        return new, f"oxirgi {len(last)} savdo PF={st.profit_factor:.2f} — risk asta tiklanmoqda"
    return current, f"PF={st.profit_factor:.2f} — risk o'zgarmadi"


def report(stats: Stats, start_equity: float, end_equity: float, notes: list[str] | None = None, cur: str = "USDT") -> str:
    pf = "∞" if stats.profit_factor == float("inf") else f"{stats.profit_factor:.2f}"
    ret = (end_equity / start_equity - 1) * 100
    lines = [
        "=== Abobey hisoboti ===",
        f"Boshlang'ich kapital : {start_equity:.2f} {cur}",
        f"Yakuniy kapital      : {end_equity:.2f} {cur} ({ret:+.2f}%)",
        f"Savdolar soni        : {stats.trades}",
        f"Yutuq foizi          : {stats.win_rate:.1f}%",
        f"Profit factor        : {pf}",
        f"O'rtacha yutuq/zarar : {stats.avg_win:.2f} / {stats.avg_loss:.2f} {cur}",
        f"Bir savdo kutilmasi  : {stats.expectancy:.3f} {cur}",
        f"Maksimal pasayish    : {stats.max_drawdown_pct:.2f}%",
    ]
    verdict = []
    if stats.trades < 30:
        verdict.append("Savdolar soni 30 tadan kam — xulosa qilish uchun erta.")
    if stats.profit_factor < 1:
        verdict.append("Strategiya hozircha zararli (PF<1). Real pulga o'tish TAVSIYA ETILMAYDI.")
    elif stats.profit_factor < 1.3:
        verdict.append("Natija chegarada (PF 1–1.3). Komissiya va slippage hisobga olinsa, foyda barqaror emas.")
    else:
        verdict.append("Natija ijobiy, lekin o'tmishdagi natija kelajakni kafolatlamaydi.")
    lines += ["", "Xulosa:"] + [f"- {v}" for v in verdict + (notes or [])]
    return "\n".join(lines)
