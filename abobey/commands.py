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
    action: str                   # set_mode | close_all | close_one | status | advice | risk | capital | confirm | refuse
                                  # | help | symbol | price | news | trades | report | watchlist | watch_add | watch_remove
                                  # | strategy | top | universe | manual_buy | unknown
    value: object = None
    note: str = ""


def _norm(text: str) -> str:
    t = text.lower().replace("‘", "'").replace("’", "'").replace("`", "'").replace("ʻ", "'")
    return re.sub(r"\s+", " ", t).strip()


def find_symbol(text: str) -> str | None:
    """Matndan ruxsat etilgan aksiyani topadi: tiker (AAPL, aapl, 005930) yoki kompaniya nomi (apple, samsung).
    1-2 harfli tikerlar (V, MA, KO) faqat katta harf bilan yozilganda olinadi, oddiy so'zlar bilan adashmasligi uchun."""
    from .universe import ALLOWED, NEWS_ALIASES
    for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*", text):
        tok = raw.upper().rstrip(".")
        cands = [tok, tok + ".KS"] if tok.isdigit() else [tok]
        for c in cands:
            if c in ALLOWED and (len(c) > 2 or raw.isupper()):
                return c
    low = _norm(text)
    for sym, names in NEWS_ALIASES.items():
        if sym in ("SPY", "QQQ"):
            continue
        if any(re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", low) for n in names):
            return sym
    for sym, name in ALLOWED.items():
        if re.search(r"(?<![a-z])" + re.escape(name.lower().split(" (")[0]) + r"(?![a-z])", low):
            return sym
    return None


# Bir so'zli buyruqlar: xato yozilganda ham taxmin qilish uchun (masalan "holt" -> "holat")
KEYWORDS = {
    "holat": "status", "status": "status", "balans": "status", "portfel": "status",
    "maslahat": "advice", "tahlil": "advice", "analiz": "advice",
    "yangiliklar": "news", "xabarlar": "news", "news": "news",
    "tarix": "trades", "savdolar": "trades", "history": "trades",
    "hisobot": "report", "natija": "report", "natijalar": "report", "report": "report",
    "ro'yxat": "watchlist", "kuzatuv": "watchlist", "watchlist": "watchlist",
    "strategiya": "strategy", "strategy": "strategy", "qoidalar": "strategy",
    "imkoniyat": "top", "imkoniyatlar": "top", "top": "top", "reyting": "top",
    "kompaniyalar": "universe", "aksiyalar": "universe",
    "yordam": "help", "help": "help", "buyruqlar": "help",
}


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
    # "Ko'proq ishla", "nega turibsan", "hozir tekshir"
    if has("hozir tekshir", "darhol tekshir", "qayta tekshir", "scan", "bozorni tekshir"):
        return Command("scan")
    if has("foydaga kir", "foyda qil", "foyda ol", "ko'proq ishla", "koproq ishla", "pul ishla", "pul top",
           "faolroq", "faol bo'l", "harakat qil", "tezroq", "daromad qil", "ishlab ber", "work harder"):
        return Command("push")
    if not find_symbol(text) and has("nega", "nima uchun", "why", "qilmayapsan", "qilmayapti", "turibdi", "turibsan", "o'zgarmayapti",
           "ozgarmayapti", "bo'sh tur", "nima bo'lyapti", "nima qilyapsan"):
        return Command("why")
    # Kuzatuv ro'yxati: qo'shish / olib tashlash
    sym = find_symbol(text)
    if has("qo'sh", "qosh", "add") and (sym or has("ro'yxat", "kuzatuv")):
        return Command("watch_add", sym, note=text)
    if has("olib tashla", "o'chir", "ochir", "remove", "chiqar") and (sym or has("ro'yxat", "kuzatuv")):
        return Command("watch_remove", sym, note=text)
    if sym:
        if has("sotib ol", "xarid", "buy", "ol ") or t.endswith(" ol"):
            return Command("manual_buy", sym)
        if has("sot", "sell", "yop", "close"):
            return Command("close_one", sym)
        if has("narx", "price", "qancha", "necha"):
            return Command("price", sym)
        if has("yangilik", "news", "xabar"):
            return Command("news", sym)
        return Command("symbol", sym)
    if has("hammasini sot", "hamma pozitsiyani yop", "hammasini yop", "close all", "sell all", "sell everything"):
        return Command("close_all")
    if has("faqat sot", "faqat sell", "only sell", "sell only", "faqat sotish", "sotishni") or t in ("sell", "sot"):
        return Command("set_mode", "sell_only")
    if has("ro'yxat", "royxat", "kuzatuv", "watchlist"):
        return Command("watchlist")
    if has("kuzat", "watch", "faqat narx", "monitor"):
        return Command("set_mode", "watch_only")
    if has("to'xtat", "toxtat", "pauza", "pause", "stop"):
        return Command("set_mode", "paused")
    if has("davom", "resume", "savdo qil", "buy", "sotib ol", "xarid", "normal", "trade"):
        return Command("set_mode", "normal")
    if has("yangilik", "xabarlar", "news"):
        return Command("news")
    if has("tarix", "savdolar", "history", "oxirgi savdo"):
        return Command("trades")
    if has("hisobot", "report", "natija", "foyda", "zarar", "statistik"):
        return Command("report")
    if has("strategiya", "strategy", "qoida", "qanday ishlaysan"):
        return Command("strategy")
    if has("imkoniyat", "eng yaxshi", "top", "reyting", "qaysi aksiya", "nimani ol"):
        return Command("top")
    if has("kompaniyalar", "ruxsat etilgan", "qaysi kompaniya", "universe"):
        return Command("universe")
    if has("maslahat", "tahlil", "analiz", "advice", "analy", "nima qilay"):
        return Command("advice")
    if has("holat", "status", "balans", "kapital", "portfel", "qancha"):
        return Command("status")
    if has("yordam", "help", "buyruq", "/start"):
        return Command("help")
    # Xato yozilgan bir so'zli buyruqni taxmin qilish
    import difflib
    for tok in t.split():
        m = difflib.get_close_matches(tok, list(KEYWORDS), n=1, cutoff=0.75)
        if m:
            return Command(KEYWORDS[m[0]], note=f"\"{tok}\" ni \"{m[0]}\" deb tushundim")
    return Command("unknown")


HELP = (
    "Men Abobey. Buyruqlar (erkin yozsangiz ham tushunaman):\n"
    "Ma'lumot:\n"
    "• holat — kapital va pozitsiyalar\n"
    "• AAPL (yoki apple, samsung) — bitta aksiya tahlili\n"
    "• narx NVDA — oxirgi narx va o'zgarish\n"
    "• imkoniyatlar — ro'yxatdagi eng kuchli aksiyalar reytingi\n"
    "• yangiliklar / yangiliklar AAPL — muhim xabarlar\n"
    "• hisobot — foyda/zarar statistikasi\n"
    "• tarix — oxirgi savdolar\n"
    "• strategiya — qanday savdo qilaman va limitlar\n"
    "• ro'yxat — kuzatuv ro'yxati;  AMZN qo'sh / AMZN olib tashla\n"
    "• kompaniyalar — ruxsat etilgan yirik kompaniyalar\n"
    "Boshqaruv:\n"
    "• faqat sot — yangi xarid yo'q\n"
    "• faqat kuzat — hech qanday savdo yo'q\n"
    "• savdo qil — oddiy rejim\n"
    "• to'xtat — pauza\n"
    "• hammasini sot — barcha pozitsiyalarni yopish\n"
    "• riskni kamaytir 0.5 — riskni yarmiga tushirish\n"
    "• AAPL sot — bitta pozitsiyani yopish\n"
    "• kapital 200000 — virtual kapitalni o'zgartirish (wonda)\n"
    "• maslahat — aksiyalar bo'yicha tahlil\n"
    "• foydaga kir / ko'proq ishla — bozorni darhol tekshirish va nima to'sib turganini aytish\n"
    "• nega? — nega savdo qilinmayotganini tushuntirish\n"
    "• hozir tekshir — bozorni darhol qayta tekshirish\n"
    "Istalgan savolni oddiy gap bilan ham yozishingiz mumkin (Claude yoqilgan bo'lsa yanada aqlli javob beraman).\n"
    "• yangilan — GitHub'dagi eng so'nggi versiyaga darhol yangilanish\n"
    "Eslatma: hozir faqat virtual pul bilan ishlayman."
)
