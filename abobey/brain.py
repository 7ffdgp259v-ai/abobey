"""Abobey'ning "miyasi": erkin yozilgan gapni tushunish (ixtiyoriy, Claude bilan).

Foydalanuvchi "bugun foydaga kir", "nega hech narsa qilmayapsan?", "oltin qalay, olsakmi?" kabi
istalgan gapni yozadi. Miya:
  1. Abobey'ning hozirgi holatini (kapital, pozitsiyalar, bozor, oxirgi rad etishlar) o'qiydi;
  2. o'zbekcha javob yozadi;
  3. kerak bo'lsa, ruxsat etilgan buyruqlardan birini tanlaydi (masalan "hozir tekshir", "narx GLD").

Xavfsizlik: miya faqat ro'yxatdagi xavfsiz buyruqlarni tanlay oladi va ular odatdagi buyruqlar kabi
barcha tekshiruvlardan o'tadi. Pozitsiyalarni yopish, kapitalni o'zgartirish, riskni o'zgartirish va
"ha" tasdig'ini miya hech qachon o'zi bermaydi: bular faqat foydalanuvchi aniq yozganda bajariladi.

Yoqish: `bash start.sh --claude` (Anthropic API kaliti). Kalit bo'lmasa, qoidalar asosidagi
tushunish ishlaydi.
"""
from __future__ import annotations

import logging
from typing import List

log = logging.getLogger("abobey.brain")

# Miya tanlashi mumkin bo'lgan buyruqlar (parse() tushunadigan matn ko'rinishida)
SAFE_COMMANDS = {
    "holat": "kapital va pozitsiyalar",
    "hozir tekshir": "bozorni darhol tekshirish (signal bo'lsa, limitlar ichida savdo qiladi)",
    "nega": "nega savdo qilinmayotganini tushuntirish",
    "imkoniyatlar": "kuzatuvdagi eng kuchli aktivlar reytingi",
    "maslahat": "har bir aktiv bo'yicha tahlil",
    "yangiliklar": "muhim yangiliklar",
    "hisobot": "foyda/zarar statistikasi",
    "tarix": "oxirgi savdolar",
    "strategiya": "savdo qoidalari",
    "ro'yxat": "kuzatuv ro'yxati",
    "kompaniyalar": "ruxsat etilgan aktivlar",
    "savdo qil": "oddiy rejimga qaytish",
    "faqat sot": "yangi xarid yo'q",
    "faqat kuzat": "savdo yo'q, faqat kuzatish",
    "to'xtat": "pauza",
    "<TIKER>": "bitta aktiv tahlili, masalan: AAPL",
    "narx <TIKER>": "narx, masalan: narx GLD",
    "<TIKER> qo'sh": "kuzatuvga qo'shish (faqat ruxsat etilgan aktivlar)",
}
FORBIDDEN_ACTIONS = {"close_all", "close_one", "capital", "confirm", "risk", "refuse", "manual_buy", "watch_remove"}

SYSTEM = """You are Abobey, a friendly multi-agent paper-trading assistant for an Uzbek user in South Korea.
You trade ONLY with virtual (paper) money, long-only, no leverage, only large reliable stocks and a few
large ETFs (gold GLD, bonds TLT, dollar UUP, bitcoin IBIT). Hard risk limits cannot be raised by anyone:
1% risk per trade, max 5 positions, 3% daily loss limit, 10% drawdown kill switch.

Answer in Uzbek (Latin script), short and warm, like a smart colleague: 2-6 sentences, no markdown tables.
Use the CURRENT STATE below; never invent prices or positions. Be honest: there is no guaranteed profit,
and when the user pushes for "more profit / work harder", explain what actually limits trading right now
(e.g. the market filter, no signals) and pick "hozir tekshir" so the team scans the market immediately.
Never promise returns. Never suggest real money, leverage, or raising risk.

You may choose up to 3 commands from this list, written exactly (replace <TIKER> with a real ticker):
{commands}
Choose commands only when they help; for a simple question you can answer from the state, choose none.
Their output is appended after your reply, so don't repeat it.

CURRENT STATE:
{state}
"""


def _schema():
    from pydantic import BaseModel

    class Decision(BaseModel):
        reply_uz: str
        commands: List[str]

    return Decision


class ClaudeBrain:
    def __init__(self, model: str = "claude-opus-5-5", client=None):
        self.model = model
        self.enabled, self.reason = False, ""
        self.history: list[dict] = []   # oxirgi suhbat (kontekst uchun)
        try:
            import anthropic
            self.anthropic = anthropic
            self.client = client or anthropic.Anthropic()
            self.Decision = _schema()
            self.enabled = True
        except Exception as e:
            self.reason = f"Claude o'chiq ({type(e).__name__})"

    def decide(self, text: str, state: str) -> tuple[str, list[str]] | None:
        """(javob, buyruqlar) yoki None (xato bo'lsa: qoidalar asosidagi tushunishga qaytiladi)."""
        if not self.enabled:
            return None
        cmds = "\n".join(f"- {k}: {v}" for k, v in SAFE_COMMANDS.items())
        msgs = self.history[-8:] + [{"role": "user", "content": text}]
        try:
            resp = self.client.messages.parse(
                model=self.model,
                max_tokens=4000,
                output_config={"effort": "low"},
                system=SYSTEM.format(commands=cmds, state=state),
                messages=msgs,
                output_format=self.Decision,
            )
        except Exception as e:  # tarmoq, limit, kalit xatosi: qoidalar asosidagi tushunish ishlaydi
            if isinstance(e, self.anthropic.AuthenticationError):
                self.enabled, self.reason = False, "ANTHROPIC_API_KEY noto'g'ri"
            log.warning("Miya xatosi: %s", e)
            return None
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            return None
        d = resp.parsed_output
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": d.reply_uz}]
        self.history = self.history[-12:]
        return d.reply_uz.strip(), [c.strip() for c in d.commands[:3] if c.strip()]
