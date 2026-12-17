"""Yangiliklar monitoringi: ishonchli ommaviy axborot vositalarining RSS lentalari.

Faqat standart kutubxona. Har bir manbaga ishonch vazni beriladi; sarlavhalar kalit so'zlar
orqali baholanadi. Kuchli salbiy voqealar (buzib kirish, taqiq, bankrotlik va h.k.) aniqlansa,
risk menejeri yangi pozitsiya ochishni vaqtincha bloklaydi.
"""
from __future__ import annotations

import re
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

# (nom, URL, ishonch vazni 0..1). URL'larni vaqti-vaqti bilan tekshirib turing: nashrlar ularni o'zgartiradi.
SOURCES: list[tuple[str, str, float]] = [
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", 1.0),
    ("SEC", "https://www.sec.gov/news/pressreleases.rss", 1.0),
    ("CNBC Markets", "https://www.cnbc.com/id/100003114/device/rss/rss.html", 0.85),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", 0.85),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml", 0.85),
    ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex", 0.7),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", 0.75),
    ("The Block", "https://www.theblock.co/rss.xml", 0.7),
]

POSITIVE = {
    "approve": 1, "approval": 1, "approved": 1, "rally": 1, "surge": 1, "record high": 1.5,
    "inflows": 1, "rate cut": 1, "beats": 1, "upgrade": 1, "adoption": 0.8, "etf": 0.5,
    "growth": 0.5, "rebound": 0.8, "bullish": 1,
}
NEGATIVE = {
    "crash": 1.5, "plunge": 1.2, "selloff": 1.2, "sell-off": 1.2, "lawsuit": 1, "sues": 1,
    "ban": 1.2, "bans": 1.2, "outflows": 1, "rate hike": 1, "recession": 1.2, "downgrade": 1,
    "fraud": 1.5, "bearish": 1, "liquidation": 1, "default": 1.2, "tariff": 0.6, "inflation": 0.4, "misses": 1, "guidance cut": 1.2, "probe": 0.8, "recall": 0.8,
}
# Bunday so'zlar ishonchli manbada chiqsa — yangi savdo ochilmaydi
CRITICAL = {"hack", "hacked", "exploit", "bankruptcy", "insolvent", "halts withdrawals",
            "suspends withdrawals", "emergency", "war", "delisting", "delist", "collapse",
            "accounting fraud", "trading halted", "chapter 11", "sec charges"}

SYMBOL_KEYWORDS = {
    "BTC": ["bitcoin", "btc"],
    "ETH": ["ethereum", "ether", "eth"],
    "SOL": ["solana", "sol"],
}
MACRO_WORDS = ["fed", "federal reserve", "inflation", "cpi", "interest rate", "sec", "crypto", "market", "stocks"]


@dataclass
class NewsItem:
    source: str
    title: str
    link: str
    published: datetime | None
    weight: float
    score: float = 0.0
    critical: bool = False
    tickers: list = None          # Claude belgilagan aksiyalar (bo'lmasa kalit so'z bo'yicha)
    summary_uz: str = ""


def _has(text: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", text) is not None


def score_title(title: str) -> tuple[float, bool]:
    t = title.lower()
    s = sum(w for k, w in POSITIVE.items() if _has(t, k)) - sum(w for k, w in NEGATIVE.items() if _has(t, k))
    return s, any(_has(t, k) for k in CRITICAL)


def _parse_date(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_feed(xml_text: str, source: str, weight: float) -> list[NewsItem]:
    root = ET.fromstring(xml_text)
    items: list[NewsItem] = []
    atom = "{http://www.w3.org/2005/Atom}"
    nodes = root.findall(".//item") or root.findall(f".//{atom}entry")
    for n in nodes:
        title = (n.findtext("title") or n.findtext(f"{atom}title") or "").strip()
        link = n.findtext("link") or ""
        if not link:
            el = n.find(f"{atom}link")
            link = el.get("href", "") if el is not None else ""
        date = _parse_date(n.findtext("pubDate") or n.findtext(f"{atom}updated") or n.findtext(f"{atom}published"))
        s, crit = score_title(title)
        items.append(NewsItem(source, title, link.strip(), date, weight, s, crit))
    return items


def fetch_all(sources=SOURCES, timeout: int = 10) -> tuple[list[NewsItem], list[str]]:
    items, errors = [], []
    for name, url, w in sources:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "abobey-news-monitor/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                items += parse_feed(r.read().decode("utf-8", "replace"), name, w)
        except Exception as e:  # bitta manba ishlamasa, qolganlari davom etadi
            errors.append(f"{name}: {e}")
    return items, errors


@dataclass
class NewsAssessment:
    symbol: str
    sentiment: float          # og'irlikli o'rtacha ball
    relevant: int
    block_trading: bool
    reason: str
    headlines: list[NewsItem]


def assess(items: list[NewsItem], symbol: str, lookback_hours: int = 12, now: datetime | None = None) -> NewsAssessment:
    now = now or datetime.now(timezone.utc)
    from .universe import NEWS_ALIASES
    base = symbol.split("/")[0].upper()
    words = SYMBOL_KEYWORDS.get(base) or NEWS_ALIASES.get(base) or [base.lower()]
    words = words + MACRO_WORDS
    cutoff = now - timedelta(hours=lookback_hours)
    def relevant(i: NewsItem) -> bool:
        if i.tickers is not None:  # Claude tahlili bor: uning xulosasiga ishonamiz
            return base in i.tickers or "MACRO" in i.tickers
        return any(_has(i.title.lower(), w) for w in words)

    rel = [i for i in items if (i.published is None or i.published >= cutoff) and relevant(i)]
    total_w = sum(i.weight for i in rel)
    sent = sum(i.score * i.weight for i in rel) / total_w if total_w else 0.0
    crit = [i for i in rel if i.critical and i.weight >= 0.7]
    if crit:
        return NewsAssessment(symbol, sent, len(rel), True, f"muhim salbiy xabar: «{crit[0].title}» ({crit[0].source})", rel)
    if sent <= -1.0 and len(rel) >= 3:
        return NewsAssessment(symbol, sent, len(rel), True, f"yangiliklar foni salbiy ({sent:.2f})", rel)
    return NewsAssessment(symbol, sent, len(rel), False, "normal", rel)
