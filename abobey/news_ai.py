"""Yangiliklar agentining "aqlli" qismi: sarlavhalarni Claude orqali tahlil qilish (ixtiyoriy).

Kalit so'zlar usuli kontekstni tushunmaydi ("Apple beats lawsuit" ijobiy, lekin "lawsuit" so'zi
salbiy deb hisoblanadi). Claude har bir sarlavhani o'qib: qaysi kompaniyaga tegishli, ta'siri
(-2..+2), jiddiy xavf bormi va o'zbekcha qisqa mazmunini qaytaradi.

Yoqish:  pip install anthropic   va   ANTHROPIC_API_KEY ni .env ga yozing
         (yoki `ant auth login`). Kalit bo'lmasa, avtomatik kalit so'zlar usuli ishlaydi.
Narx: faqat YANGI sarlavhalar yuboriladi (avval ko'rilganlari eslab qolinadi), shuning uchun
odatda kuniga bir necha sent.
"""
from __future__ import annotations

import hashlib
import logging
from typing import List

from .news import NewsItem
from .universe import ALLOWED

log = logging.getLogger("abobey.news_ai")

SYSTEM = (
    "You are the news analyst of a cautious, long-only stock trading assistant that only trades large, "
    "reliable companies. For each numbered headline decide: which of the allowed tickers it is about "
    "(empty list if none; use ['MACRO'] for market-wide news such as Fed decisions, inflation, recession, "
    "major geopolitical events), the likely short-term price impact on those tickers from -2 (strongly "
    "negative) to +2 (strongly positive), and whether it is a critical red flag that should stop new "
    "purchases (fraud, accounting problems, bankruptcy, trading halt, regulator charges, major hack, war "
    "escalation, delisting). Judge meaning, not keywords: 'Apple wins lawsuit' is positive. Be conservative: "
    "most headlines are 0. Also write a one-sentence summary in Uzbek (Latin script)."
)


def _schema_models():
    from pydantic import BaseModel

    class HeadlineView(BaseModel):
        index: int
        tickers: List[str]
        impact: int
        critical: bool
        summary_uz: str

    class Batch(BaseModel):
        items: List[HeadlineView]

    return Batch


def _key(title: str) -> str:
    return hashlib.sha1(title.strip().lower().encode()).hexdigest()


class ClaudeNewsAnalyst:
    def __init__(self, model: str = "claude-opus-5-5", batch_size: int = 40, client=None):
        self.model, self.batch_size = model, batch_size
        self.cache: dict[str, dict] = {}
        self.enabled = False
        self.reason = ""
        try:
            import anthropic
            self.anthropic = anthropic
            self.client = client or anthropic.Anthropic()
            self.Batch = _schema_models()
            self.enabled = True
        except Exception as e:  # kutubxona yoki kalit yo'q -> kalit so'zlar usuli
            self.reason = f"Claude tahlili o'chiq ({type(e).__name__}): kalit so'zlar usuli ishlatiladi"

    def _ask(self, titles: list[str]) -> list:
        numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(titles))
        tickers = ", ".join(sorted(ALLOWED))
        resp = self.client.messages.parse(
            model=self.model,
            max_tokens=16000,
            output_config={"effort": "low"},
            system=SYSTEM,
            messages=[{"role": "user", "content": f"Allowed tickers: {tickers}\n\nHeadlines:\n{numbered}"}],
            output_format=self.Batch,
        )
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            raise RuntimeError(f"Claude javob bermadi (stop_reason={resp.stop_reason})")
        return resp.parsed_output.items

    def enrich(self, items: list[NewsItem]) -> list[NewsItem]:
        """Har bir sarlavhaga Claude bahosini qo'shadi. Xato bo'lsa, kalit so'zlar bahosi qoladi."""
        if not self.enabled:
            return items
        new = list({_key(i.title): i.title for i in items if _key(i.title) not in self.cache}.values())
        for start in range(0, len(new), self.batch_size):
            chunk = new[start:start + self.batch_size]
            try:
                for v in self._ask(chunk):
                    if 0 <= v.index < len(chunk):
                        self.cache[_key(chunk[v.index])] = {
                            "tickers": [t.upper() for t in v.tickers if t.upper() in ALLOWED or t.upper() == "MACRO"],
                            "impact": max(-2, min(2, v.impact)),
                            "critical": bool(v.critical),
                            "summary_uz": v.summary_uz,
                        }
            except self.anthropic.AuthenticationError:
                self.enabled, self.reason = False, "ANTHROPIC_API_KEY noto'g'ri: kalit so'zlar usuliga o'tildi"
                log.warning(self.reason)
                return items
            except self.anthropic.RateLimitError:
                log.warning("Claude limiti: bu safar kalit so'zlar usuli")
                break
            except self.anthropic.APIConnectionError:
                log.warning("Claude'ga ulanib bo'lmadi: bu safar kalit so'zlar usuli")
                break
            except Exception as e:  # APIStatusError, refusal va b.
                log.warning("Claude tahlili xatosi: %s", e)
                break
        for it in items:
            v = self.cache.get(_key(it.title))
            if v:
                it.score, it.critical = float(v["impact"]), v["critical"]
                it.tickers, it.summary_uz = v["tickers"], v["summary_uz"]
        return items


def digest(items: list[NewsItem], limit: int = 5) -> str:
    """Ertalabki hisobot uchun eng muhim yangiliklar (o'zbekcha)."""
    scored = [i for i in items if getattr(i, "summary_uz", "") and (i.score != 0 or i.critical)]
    scored.sort(key=lambda i: (not i.critical, -abs(i.score) * i.weight))
    if not scored:
        return "Muhim yangilik yo'q."
    lines = ["Muhim yangiliklar:"]
    for i in scored[:limit]:
        mark = "XAVF" if i.critical else ("+" if i.score > 0 else "-")
        lines.append(f"[{mark}] {', '.join(i.tickers) or '—'}: {i.summary_uz} ({i.source})")
    return "\n".join(lines)
