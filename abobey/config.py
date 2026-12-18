"""Sozlamalar. Barcha standart qiymatlar ehtiyotkor (konservativ) tanlangan."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass
class RiskConfig:
    risk_per_trade_pct: float = 1.0      # bitta savdoda kapitalning necha foizi xavf ostida
    max_position_pct: float = 20.0       # bitta pozitsiya kapitalning ko'pi bilan necha foizi
    max_open_positions: int = 5          # backtest: 5 ta pozitsiya ikkala davrda ham 3 tadan yaxshi
    daily_loss_limit_pct: float = 3.0    # kunlik zarar shu foizga yetsa, kun oxirigacha savdo yo'q
    max_drawdown_pct: float = 10.0       # cho'qqidan tushish shu foizga yetsa, agent to'xtaydi (kill switch)
    max_trades_per_day: int = 4
    loss_streak_pause: int = 3           # ketma-ket shuncha zarardan keyin tanaffus
    pause_bars: int = 12                 # tanaffus davomiyligi (sham soni)
    min_order_value: float = 1.0         # minimal buyurtma qiymati (hisob valyutasida)
    allow_fractional: bool = True        # kasr aksiyalar (broker qo'llasa). False = butun aksiya
    min_price: float = 1.0               # bundan arzon aksiya (penny stock) taqiqlanadi (oq ro'yxat asosiy himoya)


@dataclass
class StrategyConfig:
    fast_ema: int = 50
    slow_ema: int = 200
    rsi_period: int = 14
    rsi_max_entry: float = 70.0          # haddan tashqari qizigan bozorga kirmaslik
    rsi_min_entry: float = 45.0
    atr_period: int = 14
    atr_stop_mult: float = 3.0           # stop-loss = kirish - 3*ATR
    reward_risk: float = 3.0             # take-profit = 3R (0 = maqsad yo'q, foydani trailing stop himoya qiladi)
    entry_mode: str = "cross"            # "cross": faqat EMA kesishgan kuni; "trend": trend davomida pullback'dan keyin ham
    earnings_block_days: int = 0         # >0: hisobotgacha shuncha kun qolganda yangi xarid yo'q (Hisobot agenti)
    earnings_exit_days: int = 0          # >0: hisobotgacha shuncha kun qolganda ochiq pozitsiyadan chiqish
    macro_vix_block: float = 30.0        # >0: VIX shundan yuqori bo'lsa yangi xarid yo'q (Makro agent)
    macro_vix_half: float = 0.0          # >0: VIX shundan yuqori bo'lsa pozitsiya hajmi yarmi
    macro_spy_filter: bool = True        # True: S&P 500 (SPY) 200 kunlik o'rtachadan past bo'lsa xarid yo'q
    critic_min_objections: int = 0      # >0: Tanqidchi shuncha e'tiroz topsa xarid to'xtatiladi
    critic_max_extension_atr: float = 4.0  # narx EMA50 dan shuncha ATR yuqori bo'lsa: "quvib ketish"
    alt_only_risk_off: bool = True       # True: oltin/obligatsiya/dollar/bitkoin ETF faqat aksiya bozori tushganda olinadi
    trail_atr_mult: float = 0.0          # >0: trailing stop = eng yuqori yopilish - N*ATR (faqat yuqoriga suriladi)


@dataclass
class Config:
    mode: str = "paper"                  # faqat "paper". "live" kod ichida bloklangan
    market: str = "stocks"               # "stocks" (Yahoo, kalitsiz) | "upbit" | ccxt birja nomi
    symbols: list[str] = field(default_factory=lambda: [
        "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "JPM", "V", "JNJ", "PG", "KO", "SPY",
        "GLD", "TLT", "UUP", "IBIT"])
    timeframe: str = "1d"
    currency: str = "USD"
    starting_cash: float = 1000.0        # kichik kapital (hisob valyutasida, USD)
    deposit_krw: float = 0.0             # >0 bo'lsa: boshlang'ich kapital wonda, kurs bo'yicha USD ga aylantiriladi
    usd_krw: float = 1450.0              # dollar kursi (ishga tushganda internetdan yangilanadi)
    display_currency: str = "KRW"        # hisobotlar shu valyutada ko'rsatiladi
    fee_pct: float = 0.25                # komissiya (xorijiy aksiyalar uchun ehtiyotkor taxmin)
    slippage_pct: float = 0.05
    db_path: str = "abobey.db"
    news_lookback_hours: int = 12
    news_ai_model: str = "claude-opus-5-5"   # ANTHROPIC_API_KEY bo'lsa yangiliklarni Claude tahlil qiladi
    timezone: str = "Asia/Seoul"         # ertalabki hisobot vaqti shu zonada
    morning_report_hour: int = 7
    risk: RiskConfig = field(default_factory=RiskConfig)
    strategy: StrategyConfig = field(default_factory=StrategyConfig)

    @classmethod
    def load(cls, path: str | Path | None) -> "Config":
        cfg = cls()
        if path and Path(path).exists():
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            data.setdefault("market", data.pop("exchange", cfg.market))
            risk = data.pop("risk", {})
            strat = data.pop("strategy", {})
            for k, v in data.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
            for k, v in risk.items():
                setattr(cfg.risk, k, v)
            for k, v in strat.items():
                setattr(cfg.strategy, k, v)
        if cfg.deposit_krw > 0 and cfg.currency == "USD":
            cfg.starting_cash = cfg.deposit_krw / cfg.usd_krw
        if cfg.mode != "paper":
            raise ValueError("Xavfsizlik: hozircha faqat mode='paper' qo'llab-quvvatlanadi.")
        return cfg

    def set_fx(self, usd_krw: float) -> None:
        """Dollar kursini yangilaydi va wondagi depozitni qayta hisoblaydi."""
        if usd_krw and usd_krw > 100:
            self.usd_krw = usd_krw
            if self.deposit_krw > 0 and self.currency == "USD":
                self.starting_cash = self.deposit_krw / usd_krw

    def money(self, amount: float) -> str:
        """Summani foydalanuvchi valyutasida ko'rsatadi: 10,000 won ($6.90)."""
        if self.display_currency == "KRW" and self.currency == "USD":
            return f"{amount * self.usd_krw:,.0f} won (${amount:,.2f})"
        if self.currency == "KRW":
            return f"{amount:,.0f} won"
        return f"{amount:,.2f} {self.currency}"

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)
