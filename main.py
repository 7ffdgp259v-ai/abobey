"""Abobey CLI — ko'p agentli, xavfsiz savdo yordamchisi (faqat paper trading).

  python main.py team                      # agentlar jamoasi va vazifalari
  python main.py backtest                  # oflayn sintetik ma'lumotda sinov
  python main.py backtest --live-data      # aksiyalarning haqiqiy tarixida sinov (Yahoo, kalitsiz)
  python main.py news                      # ishonchli manbalardan yangiliklar va xavf bahosi
  python main.py paper                     # jonli paper trading (virtual pul)
  python main.py report --db abobey.db     # jurnal bo'yicha hisobot
  python main.py chat                      # terminalda Abobey bilan gaplashish
  python main.py paper --telegram          # paper trading + Telegram orqali buyruq va hisobot
  python main.py telegram-id               # Telegram chat ID ni aniqlash
"""
from __future__ import annotations

import argparse
import sys
import time

from abobey import news as newsmod
from abobey.agents import Supervisor, advice_text, backtest, handle_command, status_text
from abobey.analyzer import compute_stats, report
from abobey.config import Config
from abobey.journal import Journal
from abobey.market import SyntheticMarketData


def data_source(cfg: Config):
    if cfg.market == "stocks":
        from abobey.stocks import StockMarketData
        return StockMarketData()
    if cfg.market == "upbit":
        from abobey.upbit import UpbitMarketData
        return UpbitMarketData()
    from abobey.market import CcxtMarketData
    return CcxtMarketData(cfg.market)


def cmd_team(cfg: Config, args) -> None:
    for name, role in Supervisor(cfg).team():
        print(f"{name:12} {role}")


def cmd_backtest(cfg: Config, args) -> None:
    src = data_source(cfg) if args.live_data else SyntheticMarketData(seed=args.seed)
    data = {s: src.candles(s, cfg.timeframe, limit=args.bars) for s in cfg.symbols}
    journal = Journal(args.db or ":memory:")
    sup = backtest(cfg, data, journal)
    st = compute_stats(journal.trades(), journal.equity_curve())
    notes = [m for _, _, m in journal.events("adapt")][-3:]
    print(report(st, cfg.starting_cash, sup.broker.equity(), notes, cfg.currency))
    print("Wonda:", cfg.money(cfg.starting_cash), "->", cfg.money(sup.broker.equity()))
    rejects = journal.events("rejected")
    if rejects:
        print(f"\nAgentlar {len(rejects)} ta taklifni rad etdi. Masalan: {rejects[0][2]}")


def cmd_news(cfg: Config, args) -> None:
    from abobey.news_ai import ClaudeNewsAnalyst, digest
    items, errors = newsmod.fetch_all()
    ai = ClaudeNewsAnalyst(model=cfg.news_ai_model)
    items = ai.enrich(items)
    print("Tahlil usuli:", f"Claude ({cfg.news_ai_model})" if ai.enabled else ai.reason)
    print(f"{len(items)} ta sarlavha olindi. Xato bergan manbalar: {len(errors)}")
    for e in errors:
        print("  !", e)
    for sym in cfg.symbols:
        a = newsmod.assess(items, sym, cfg.news_lookback_hours)
        print(f"\n[{'BLOK' if a.block_trading else 'OK'}] {sym}: kayfiyat={a.sentiment:+.2f}, tegishli={a.relevant}, {a.reason}")
        for h in sorted(a.headlines, key=lambda x: x.score)[:3]:
            print(f"   {h.score:+.1f} {h.source}: {h.title}" + (f"\n        -> {h.summary_uz}" if h.summary_uz else ""))
    print("\n" + digest(items))


def _market_cycle(sup: Supervisor, src, last_ts: dict[str, int]) -> list[str]:
    cfg, events = sup.cfg, []
    items, _ = newsmod.fetch_all()
    sup.news.publish_assessments(items, int(time.time() * 1000))
    before = set(sup.broker.positions)
    try:  # Makro agent: VIX va S&P 500 trendi
        sup.macro.set_vix(src.candles("^VIX", "1d", limit=300))
        sup.macro.set_spy(src.candles("SPY", "1d", limit=300))
        now_ms = int(time.time() * 1000)
        sup.office.set("macro", sup.macro.summary(now_ms), "alert" if sup.macro.gate({}, now_ms) else "work")
    except Exception:
        pass
    for sym in cfg.symbols:
        candles = src.candles(sym, cfg.timeframe, limit=300)
        if cfg.timeframe != "1d":
            candles = candles[:-1]  # yopilmagan shamni tashlaymiz
        if candles and candles[-1].ts != last_ts.get(sym):
            last_ts[sym] = candles[-1].ts
            sup.on_bar(sym, candles)
    after = set(sup.broker.positions)
    events += _earnings_notes(sup)
    for s in sorted(after - before):
        obj = sup.critic.last.get(s) or []
        events.append(f"Virtual XARID: {s}" + (("\nTanqidchi e'tirozi: " + "; ".join(obj)) if obj else ""))
    events += [f"Virtual SOTUV: {s}" for s in before - after]
    if sup.halted:
        events.append("DIQQAT: agent to'xtadi — " + sup.risk.rm.state.halt_reason)
    sup.record_equity(int(time.time() * 1000))
    sup.journal.commit()
    return events


def _earnings_notes(sup: Supervisor) -> list[str]:
    """Hisobot agenti: kalendarni kuniga bir marta yangilaydi va ochiq pozitsiya hisobotga yaqinlashsa ogohlantiradi."""
    from abobey.events import fetch_yahoo_next
    now = time.time()
    if now - getattr(sup, "_earn_refresh", 0) > 86_400:
        sup._earn_refresh = now
        for sym in sup.cfg.symbols:
            nxt = fetch_yahoo_next(sym)
            if nxt:
                sup.earnings.next_live[sym] = nxt
    notes, today = [], time.strftime("%Y-%m-%d")
    warned = getattr(sup, "_earn_warned", set())
    for sym in sup.broker.positions:
        left = sup.earnings.days_to(sym, int(now * 1000))
        if left is not None and left <= 3 and (sym, today) not in warned:
            warned.add((sym, today))
            notes.append(f"Hisobot agenti: {sym} moliyaviy hisobotiga ~{left:.0f} kun qoldi. "
                         "Narx keskin o'zgarishi mumkin, pozitsiya stop-loss bilan himoyada.")
    sup._earn_warned = warned
    return notes


def cmd_paper(cfg: Config, args) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    src = data_source(cfg)
    sup = Supervisor(cfg, Journal(cfg.db_path), news_ai=True)
    sup.data_source = src
    from abobey.brain import ClaudeBrain
    sup.brain = ClaudeBrain(model=cfg.news_ai_model)
    print("Suhbat:", "Claude miyasi yoqilgan" if sup.brain.enabled else "qoidalar asosida (Claude uchun: bash start.sh --claude)")
    sup.config_path = args.config
    restored = sup.load_state()
    print("Yangiliklar tahlili:", sup.news.mode_text)
    try:
        from abobey.office import serve
        serve(sup, args.port)
        url = f"http://127.0.0.1:{args.port}"
        print("Agentlar ofisi (jonli):", url)
        if not args.no_browser:
            import webbrowser
            webbrowser.open(url)
    except OSError as e:
        print("Ofis sahifasini ochib bo'lmadi:", e)
    bot = None
    if args.telegram:
        from abobey.telegram_bot import TelegramBot
        bot = TelegramBot()
        bot.drain()  # eski /start va boshqa eski xabarlarga qayta javob bermaslik uchun
        bot.send(("Abobey qayta ishga tushdi, virtual portfel saqlangan." if restored else
                  "Abobey ishga tushdi (virtual pul).") + f" Kapital: {cfg.money(sup.broker.equity())}. \"yordam\" deb yozing.")
    out = (lambda t: (print(t), bot.send(t))) if bot else print
    print("PAPER TRADING boshlandi (virtual pul). To'xtatish: Ctrl+C")
    last_ts: dict[str, int] = {}
    next_market, last_report_day = 0.0, ""
    from abobey import updater
    next_update = time.time() + updater.UPDATE_EVERY
    tz = ZoneInfo(cfg.timezone)
    errors = 0
    while True:
        try:
            now = time.time()
            if sup.scan_requested:
                sup.scan_requested, next_market = False, 0.0
            if now >= next_market and not sup.halted:
                for e in _market_cycle(sup, src, last_ts):
                    out(e)
                sup.save_state()
                next_market = now + args.interval
                sup.next_check = next_market
            if updater.enabled() and now >= next_update:
                next_update = now + updater.UPDATE_EVERY
                if updater.update_available():
                    sup.save_state()
                    out("GitHub'da yangilanish topildi. Abobey yangilanib, bir necha soniyada qayta ishga tushadi.")
                    sys.exit(updater.UPDATE_EXIT_CODE)
            local = datetime.now(tz)
            if local.hour == cfg.morning_report_hour and local.strftime("%Y-%m-%d") != last_report_day:
                last_report_day = local.strftime("%Y-%m-%d")
                out("Ertalabki hisobot\n" + status_text(sup) + "\n\n" + advice_text(sup))
            if bot:
                for _, text in bot.poll(wait=20):
                    if updater.is_update_command(text):
                        if not updater.enabled():
                            bot.send("Bu papka hali GitHub'ga ulanmagan. MacBook'da bir marta: bash setup_github.sh")
                        elif updater.update_available():
                            sup.save_state()
                            bot.send("Yangilanish topildi. Abobey yangilanib, bir necha soniyada qayta ishga tushadi.")
                            sys.exit(updater.UPDATE_EXIT_CODE)
                        else:
                            bot.send(f"Yangilanish yo'q. Hozirgi versiya: {updater.current_version()}")
                        continue
                    bot.send(handle_command(sup, text, int(time.time() * 1000)))
                    sup.save_state()
            else:
                time.sleep(5)
            errors = 0
        except KeyboardInterrupt:
            raise
        except Exception as e:  # internet uzilishi va h.k.: to'xtamasdan qayta urinadi
            errors += 1
            print(f"Vaqtinchalik xato ({type(e).__name__}): {e}. {min(300, 15 * errors)} soniyadan keyin qayta urinaman.")
            next_market = min(next_market, time.time() + 60)
            time.sleep(min(300, 15 * errors))


def cmd_chat(cfg: Config, args) -> None:
    """Terminalda gaplashish. --live-data bilan haqiqiy oxirgi narxlar yuklanadi."""
    sup = Supervisor(cfg, Journal(args.db or ":memory:"))
    if args.live_data:
        src = data_source(cfg)
        sup.data_source = src
        for sym in cfg.symbols:
            sup.history[sym] = src.candles(sym, cfg.timeframe, limit=300)
            sup.broker.mark(sym, sup.history[sym][-1].close)
    print("Abobey: Salom! \"yordam\" deb yozing. Chiqish: Ctrl+C")
    try:
        while True:
            print("Abobey:", handle_command(sup, input("Siz: ")))
    except (EOFError, KeyboardInterrupt):
        print()


def cmd_check_token(cfg: Config, args) -> None:
    """start.sh uchun: ABOBEY_CHECK_TOKEN dagi tokenni tekshiradi. Chiqish kodi 0 = to'g'ri."""
    import os
    from abobey.telegram_bot import check_token
    ok, info = check_token(os.environ.get("ABOBEY_CHECK_TOKEN", ""))
    print(f"Token to'g'ri: bot @{info}" if ok else f"Xato: {info}")
    sys.exit(0 if ok else (2 if ok is False else 3))


def cmd_telegram_id(cfg: Config, args) -> None:
    from abobey.telegram_bot import TelegramBot
    bot = TelegramBot(chat_id="")
    msgs = bot.poll(wait=0)
    if not msgs:
        print("Xabar topilmadi. Avval botingizga Telegram'da biror xabar yuboring.")
    for cid, text in msgs:
        print(f"chat ID: {cid}  (xabar: {text[:30]!r})")


def cmd_report(cfg: Config, args) -> None:
    j = Journal(args.db or cfg.db_path)
    curve = j.equity_curve()
    end = curve[-1][1] if curve else cfg.starting_cash
    print(report(compute_stats(j.trades(), curve), cfg.starting_cash, end, cur=cfg.currency))


def load_env(path: str = ".env") -> None:
    """Maxfiy sozlamalarni (.env) o'qiydi. Fayl faqat sizning kompyuteringizda turadi."""
    import os
    from pathlib import Path
    f = Path(path)
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def cmd_telegram_setup(cfg: Config, args) -> None:
    """Botga /start yozgan chatni topib, .env fayliga yozadi."""
    import os
    from pathlib import Path
    from abobey.telegram_bot import TelegramBot
    from abobey.telegram_bot import check_token
    ok, info = check_token(os.environ.get("ABOBEY_TELEGRAM_TOKEN", ""))
    if not ok:
        print("Xato:", info)
        sys.exit(2 if ok is False else 3)
    print(f"Bot topildi: @{info}")
    bot = TelegramBot(chat_id="")
    msgs = bot.poll(wait=0)
    if not msgs:
        print("Botga hali xabar kelmagan. Telegram'da botingizga /start yozing va skriptni qayta ishga tushiring.")
        sys.exit(1)
    cid = msgs[-1][0]
    env = Path(".env")
    lines = [l for l in env.read_text().splitlines() if not l.startswith("ABOBEY_TELEGRAM_CHAT_ID=")] if env.exists() else []
    lines.append(f"ABOBEY_TELEGRAM_CHAT_ID={cid}")
    env.write_text("\n".join(lines) + "\n")
    os.chmod(env, 0o600)
    os.environ["ABOBEY_TELEGRAM_CHAT_ID"] = cid
    bot.ack()
    print("Tayyor: chat ID saqlandi. Faqat shu chatdan buyruq qabul qilinadi.")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Abobey — ko'p agentli xavfsiz savdo yordamchisi (faqat paper)")
    p.add_argument("command", choices=["team", "backtest", "news", "paper", "report", "chat", "telegram-id", "telegram-setup", "check-token"])
    p.add_argument("--telegram", action="store_true", help="paper rejimda Telegram bot orqali boshqarish")
    p.add_argument("--port", type=int, default=8765, help="agentlar ofisi sahifasi porti")
    p.add_argument("--no-browser", action="store_true", help="ofis sahifasini avtomatik ochmaslik")
    p.add_argument("--config", default="config.json")
    p.add_argument("--db")
    p.add_argument("--live-data", action="store_true")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--bars", type=int, default=1500)
    p.add_argument("--interval", type=int, default=3600, help="paper rejimda tekshiruv oralig'i (soniya)")
    args = p.parse_args(argv)
    load_env()
    cfg = Config.load(args.config)
    if cfg.deposit_krw > 0 and (args.live_data or args.command in ("paper", "chat")):
        from abobey.stocks import fetch_usd_krw
        cfg.set_fx(fetch_usd_krw())
    {"team": cmd_team, "backtest": cmd_backtest, "news": cmd_news, "paper": cmd_paper, "report": cmd_report,
     "chat": cmd_chat, "telegram-id": cmd_telegram_id, "telegram-setup": cmd_telegram_setup,
     "check-token": cmd_check_token}[args.command](cfg, args)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nAbobey to'xtatildi.")
    except Exception as e:  # foydalanuvchiga tushunarli xabar
        from abobey.telegram_bot import TelegramError
        if isinstance(e, TelegramError):
            print("Xato:", e)
            sys.exit(2)
        raise
