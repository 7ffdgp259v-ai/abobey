"""Telegram orqali Abobey bilan gaplashish (faqat standart kutubxona).

Sozlash:
  1. Telegram'da @BotFather ga yozing -> /newbot -> token oling.
  2. Botingizga istalgan xabar yuboring, so'ng `python main.py telegram-id` buyrug'i chat ID ni ko'rsatadi.
  3. Muhit o'zgaruvchilari:  ABOBEY_TELEGRAM_TOKEN=...   ABOBEY_TELEGRAM_CHAT_ID=...
Token va chat ID ni hech kimga bermang va kodga yozmang.
Bot faqat sizning chat ID'ingizdan kelgan xabarlarga javob beradi; boshqalar e'tiborsiz qoldiriladi.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN_RE = re.compile(r"^[0-9]{5,}:[A-Za-z0-9_-]{30,}$")


class TelegramError(RuntimeError):
    pass


def clean_token(raw: str) -> str:
    t = re.sub(r"\s+", "", raw or "")
    if t.lower().startswith("bot") and TOKEN_RE.match(t[3:]):
        t = t[3:]
    return t


def check_token(token: str) -> tuple[bool | None, str]:
    """Tokenni tekshiradi: (True, bot_nomi), (False, sabab) — token yaroqsiz, (None, sabab) — tarmoq muammosi."""
    token = clean_token(token)
    if not TOKEN_RE.match(token):
        return False, "token formati noto'g'ri (u 123456789:ABC... ko'rinishida bo'lishi kerak)"
    try:
        req = urllib.request.Request(API.format(token=token, method="getMe"))
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read())
        return True, data["result"].get("username", "")
    except urllib.error.HTTPError as e:
        if e.code in (401, 404):
            return False, "Telegram bu tokenni tanimadi (noto'g'ri nusxalangan yoki bekor qilingan)"
        return None, f"Telegram xatosi {e.code}"
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            return None, ("SSL sertifikat xatosi. Finder > Applications > Python papkasidagi "
                           "'Install Certificates.command' faylini ikki marta bosing")
        return None, f"internetga ulanib bo'lmadi: {e.reason}"

API = "https://api.telegram.org/bot{token}/{method}"


class TelegramBot:
    def __init__(self, token: str | None = None, chat_id: str | None = None, timeout: int = 20):
        self.token = clean_token(token or os.environ.get("ABOBEY_TELEGRAM_TOKEN", ""))
        self.chat_id = str(chat_id or os.environ.get("ABOBEY_TELEGRAM_CHAT_ID", ""))
        self.timeout = timeout
        self.offset = 0
        if not self.token:
            raise RuntimeError("ABOBEY_TELEGRAM_TOKEN o'rnatilmagan (README ga qarang).")

    def _call(self, method: str, params: dict, timeout: int | None = None) -> dict:
        data = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(API.format(token=self.token, method=method), data=data)
        try:
            with urllib.request.urlopen(req, timeout=(timeout or self.timeout) + 5) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (401, 404):
                raise TelegramError("Telegram tokenni tanimadi. 'bash start.sh' ni qayta ishga tushiring, yangi token so'raladi.") from None
            raise TelegramError(f"Telegram xatosi {e.code}") from None

    def send(self, text: str) -> None:
        if not self.chat_id:
            return
        for i in range(0, len(text), 3900):  # Telegram xabar chegarasi ~4096 belgi
            self._call("sendMessage", {"chat_id": self.chat_id, "text": text[i:i + 3900]})

    def poll(self, wait: int = 0, since: float = 0) -> list[tuple[str, str]]:
        """Yangi xabarlar: [(chat_id, matn)]. Faqat ruxsat etilgan chatdan kelganlari qaytariladi.

        `since` dan oldin yuborilgan eski xabarlar o'tkazib yuboriladi; bir partiyadagi bir xil
        matnlar (masalan, ikki marta bosilgan /start) bir marta qaytariladi.
        """
        res = self._call("getUpdates", {"offset": self.offset, "timeout": wait}, timeout=wait)
        out: list[tuple[str, str]] = []
        for u in res.get("result", []):
            self.offset = u["update_id"] + 1
            msg = u.get("message") or {}
            cid, text = str(msg.get("chat", {}).get("id", "")), (msg.get("text") or "").strip()
            if not text or msg.get("date", 0) < since:
                continue
            if (not self.chat_id or cid == self.chat_id) and (cid, text) not in out:
                out.append((cid, text))
        return out

    def ack(self) -> None:
        """Hozirgacha olingan xabarlarni Telegram'da "o'qilgan" deb belgilaydi (qayta kelmaydi)."""
        if self.offset:
            self._call("getUpdates", {"offset": self.offset, "timeout": 0})

    def drain(self) -> None:
        """Ishga tushishdan oldingi eski xabarlarni javobsiz o'tkazib yuboradi."""
        self.poll(wait=0, since=time.time() + 1)
        self.ack()
