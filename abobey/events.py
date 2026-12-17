"""Kompaniya moliyaviy hisobotlari (earnings) kalendari.

Hisobot kunlari narx keskin sakraydi (±5-15%), stop-loss ham himoya qilmaydi: narx ertalab
stopdan pastda ochilishi mumkin. Shuning uchun hisobotdan oldin yangi xarid qilinmaydi.

Sanalar manbai:
  1. Yahoo Finance kalendari (internet bo'lsa, keyingi hisobot sanasi).
  2. Zaxira: narx tarixidan taxmin. Hisobotdan keyingi kun odatda chorakdagi eng katta
     "gap" (kechagi yopilish va bugungi ochilish farqi) bo'ladi; keyingisi ~91 kundan keyin.
"""
from __future__ import annotations

import json
import time
import urllib.request
from http.cookiejar import CookieJar

DAY_MS = 86_400_000
QUARTER_DAYS = 91


def estimate_earnings(candles, min_gap_bars: int = 45) -> list[int]:
    """Tarixdagi hisobot kunlarini taxmin qiladi: chorakda bitta eng katta ochilish gap'i.
    Qaytaradi: gap kuni (hisobotdan keyingi birinchi savdo kuni) ts lari, o'sish tartibida."""
    if len(candles) < 30:
        return []
    gaps = [(abs(candles[i].open / candles[i - 1].close - 1), i) for i in range(1, len(candles)) if candles[i - 1].close]
    gaps.sort(reverse=True)
    want = max(1, len(candles) // 63)
    chosen: list[int] = []
    for g, i in gaps:
        if g < 0.015:
            break
        if all(abs(i - j) >= min_gap_bars for j in chosen):
            chosen.append(i)
            if len(chosen) >= want:
                break
    return sorted(candles[i].ts for i in chosen)


def next_from_history(dates: list[int], now_ms: int) -> int | None:
    """Oxirgi ma'lum hisobotdan ~91 kun qo'shib, keyingisini taxmin qiladi."""
    past = [d for d in dates if d <= now_ms]
    if not past:
        return None
    nxt = past[-1]
    while nxt <= now_ms:
        nxt += QUARTER_DAYS * DAY_MS
    return nxt


def fetch_yahoo_next(symbol: str, timeout: int = 10) -> int | None:
    """Yahoo kalendaridan keyingi hisobot sanasi (ms). Xato bo'lsa None (zaxira taxmin ishlatiladi)."""
    try:
        jar = CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        op.addheaders = [("User-Agent", "Mozilla/5.0 (Macintosh) Abobey/0.7")]
        try:
            op.open("https://fc.yahoo.com", timeout=timeout)
        except Exception:
            pass  # 404 qaytaradi, lekin cookie beradi
        crumb = op.open("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=timeout).read().decode().strip()
        url = (f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{symbol}"
               f"?modules=calendarEvents&crumb={urllib.request.quote(crumb)}")
        d = json.loads(op.open(url, timeout=timeout).read())
        ev = d["quoteSummary"]["result"][0]["calendarEvents"]["earnings"]["earningsDate"]
        ts = [int(x["raw"]) * 1000 for x in ev if x.get("raw")]
        future = [t for t in ts if t > time.time() * 1000 - DAY_MS]
        return min(future) if future else None
    except Exception:
        return None
