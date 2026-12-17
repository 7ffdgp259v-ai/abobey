"""Foydalanuvchi buyruqlari: Abobey bilan oddiy tilda (o'zbek yoki ingliz) gaplashish.

Misollar:
  "bugun faqat sot"        -> faqat sotish rejimi (yangi xarid yo'q, chiqish signallari ishlaydi)
  "faqat kuzat"            -> kuzatish rejimi (hech qanday buyurtma yo'q; stop-loss himoyasi baribir ishlaydi)
  "savdo qil" / "buy"      -> oddiy rejim (xarid va sotish, barcha limitlar bilan)
  "to'xtat" / "pauza"      -> pauza
  "hammasini sot"          -> barcha virtual pozitsiyalarni yopish
  "riskni kamaytir 0.5"    -> risk hajmini 50% ga tushirish (oshirish chegaradan yuqori bo'lmaydi)
  "holat" / "status"       -> kapital, pozitsiyalar, rejim
  "maslahat" / "tahlil"    -> har bir aksiya bo'yicha tahlil hisoboti

Muhim: buyruqlar xavfsizlik qoidalarini bekor qila olmaydi. Masalan, "riskni 10 barobar oshir"
yoki "real pul bilan savdo qil" rad etiladi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MODES = {
    "normal": "oddiy rejim: xarid va sotish (barcha limitlar bilan)",
    "sell_only": "faqat sotish: yangi xarid yo'q, chiqish signallari va stop-loss ishlaydi",
    "watch_only": "faqat kuzatish: buyurtma berilmaydi, stop-loss himoyasi ishlaydi",
    "paused": "pauza: yangi savdo yo'q, stop-loss himoyasi ishlaydi",
}


@dataclass
class Controls:
    mode: str = "normal"
    risk_scale: float = 1.0      # foydalanuvchi belgilagan risk ko'paytuvchisi, 0.1..1.0

    def allows_buy(self) -> bool:
        return self.mode == "normal"

    def allows_strategy_exit(self) -> bool:
        return self.mode in ("normal", "sell_only")


@dataclass
class Command:
    action: str                   # set_mode | close_all | status | advice | risk | capital | confirm | refuse | help | unknown
    value: object = None
    note: str = ""


def _norm(text: str) -> str:
    t = text.lower().replace("‘", "'").replace("’", "'").replace("`", "'").replace("ʻ", "'")
    return re.sub(r"\s+", " ", t).strip()


def parse(text: str) -> Command:
    t = _norm(text)
    has = lambda *ws: any(w in t for w in ws)  # noqa: E731

    if has("real pul", "haqiqiy pul", "live", "real money"):
        return Command("refuse", note="Real pul bilan savdo hozircha o'chirilgan. Avval 3 oylik paper natijalari kerak.")
    if has("leverage", "kredit yelka", "marja", "margin", "short"):
        return Command("refuse", note="Leverage va short taqiqlangan: bu kichik kapitalni tez yo'qotishning eng keng tarqalgan yo'li.")
    if has("risk"):
        m = re.search(r"(\d+(?:[.,]\d+)?)", t)
        if has("oshir", "ko'paytir", "increase", "barobar", "x2", "2x"):
            return Command("refuse", note="Riskni sozlamadagi chegaradan oshirib bo'lmaydi. Kamaytirish mumkin: \"riskni kamaytir 0.5\".")
        if m:
            v = float(m.group(1).replace(",", "."))
            v = v / 100 if v > 1 else v
            return Command("risk", max(0.1, min(1.0, v)))
        if has("kamaytir", "pasaytir", "reduce", "lower"):
            return Command("risk", 0.5)
        if has("tikla", "reset", "normal"):
            return Command("risk", 1.0)
    if has("kapital", "capital", "depozit", "deposit", "boshlang'ich pul"):
        num = re.search(r"(\d[\d\s.,']*)\s*(k|ming|mln|million)?", t)
        if num:
            v = float(re.sub(r"[\s.,']", "", num.group(1)))
            mult = {"k": 1e3, "ming": 1e3, "mln": 1e6, "million": 1e6}.get(num.group(2) or "", 1)
            return Command("capital", v * mult)
    if t in ("ha", "xa", "yes", "tasdiq", "tasdiqlayman", "ok", "ha tasdiqlayman"):
        return Command("confirm")
    if has("hammasini sot", "hamma pozitsiyani yop", "hammasini yop", "close all", "sell all", "sell everything"):
        return Command("close_all")
    if has("faqat sot", "faqat sell", "only sell", "sell only", "faqat sotish", "sotishni") or t in ("sell", "sot"):
        return Command("set_mode", "sell_only")
    if has("kuzat", "watch", "faqat narx", "monitor"):
        return Command("set_mode", "watch_only")
    if has("to'xtat", "toxtat", "pauza", "pause", "stop"):
        return Command("set_mode", "paused")
    if has("davom", "resume", "savdo qil", "buy", "sotib ol", "xarid", "normal", "trade"):
        return Command("set_mode", "normal")
    if has("maslahat", "tahlil", "analiz", "advice", "analy", "hisobot", "report", "nima qilay"):
        return Command("advice")
    if has("holat", "status", "balans", "kapital", "portfel", "qancha"):
        return Command("status")
    if has("yordam", "help", "buyruq", "/start"):
        return Command("help")
    return Command("unknown")


HELP = (
    "Men Abobey. Buyruqlar:\n"
    "• faqat sot — yangi xarid yo'q\n"
    "• faqat kuzat — hech qanday savdo yo'q\n"
    "• savdo qil — oddiy rejim\n"
    "• to'xtat — pauza\n"
    "• hammasini sot — barcha pozitsiyalarni yopish\n"
    "• riskni kamaytir 0.5 — riskni yarmiga tushirish\n"
    "• holat — kapital va pozitsiyalar\n"
    "• kapital 200000 — virtual kapitalni o'zgartirish (wonda)\n"
    "• maslahat — aksiyalar bo'yicha tahlil\n"
    "• yangilan — GitHub'dagi eng so'nggi versiyaga darhol yangilanish\n"
    "Eslatma: hozir faqat virtual pul bilan ishlayman."
)
