"""Ruxsat etilgan aksiyalar: faqat yirik, ishonchli, likvid kompaniyalar.

Ro'yxatni foydalanuvchi o'zi tahrirlaydi. Ro'yxatda yo'q aksiya bilan savdo xavfsizlik agenti
tomonidan rad etiladi (penny stock, noma'lum kompaniya, "pump" aksiyalar kirmaydi).
"""

US_LARGE_CAPS: dict[str, str] = {
    "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "NVIDIA", "GOOGL": "Alphabet (Google)",
    "AMZN": "Amazon", "META": "Meta Platforms", "BRK-B": "Berkshire Hathaway", "JPM": "JPMorgan Chase",
    "V": "Visa", "MA": "Mastercard", "JNJ": "Johnson & Johnson", "PG": "Procter & Gamble",
    "KO": "Coca-Cola", "PEP": "PepsiCo", "WMT": "Walmart", "COST": "Costco", "UNH": "UnitedHealth",
    "XOM": "ExxonMobil", "HD": "Home Depot", "AVGO": "Broadcom",
}

KR_LARGE_CAPS: dict[str, str] = {
    "005930.KS": "Samsung Electronics", "000660.KS": "SK hynix", "005380.KS": "Hyundai Motor",
    "035420.KS": "NAVER", "051910.KS": "LG Chem",
}

# Fond indekslari (ETF) — eng diversifikatsiyalangan, xavfi kamroq variant
ETFS: dict[str, str] = {"SPY": "S&P 500 ETF", "QQQ": "Nasdaq-100 ETF"}

# Aksiya bo'lmagan aktivlar: faqat yirik, likvid ETF'lar orqali (to'g'ridan-to'g'ri kripto yoki forex yo'q, leverage yo'q).
# Bozor tushganda ular ko'pincha boshqacha harakat qiladi, shuning uchun Makro agentning aksiya filtri ularga qo'llanmaydi.
ALT_ETFS: dict[str, str] = {
    "GLD": "Oltin (SPDR Gold Shares)",
    "SLV": "Kumush (iShares Silver Trust)",
    "TLT": "AQSh 20+ yillik davlat obligatsiyalari",
    "IEF": "AQSh 7-10 yillik davlat obligatsiyalari",
    "UUP": "AQSh dollari indeksi (valyuta)",
    "IBIT": "Bitkoin ETF (BlackRock iShares)",
}
NON_EQUITY = set(ALT_ETFS)

ALLOWED: dict[str, str] = {**US_LARGE_CAPS, **KR_LARGE_CAPS, **ETFS, **ALT_ETFS}

# Kompaniya nomini yangiliklarda topish uchun
NEWS_ALIASES: dict[str, list[str]] = {
    "AAPL": ["apple", "iphone"], "MSFT": ["microsoft"], "NVDA": ["nvidia"], "GOOGL": ["alphabet", "google"],
    "AMZN": ["amazon"], "META": ["meta", "facebook"], "BRK-B": ["berkshire"], "JPM": ["jpmorgan"],
    "V": ["visa"], "MA": ["mastercard"], "JNJ": ["johnson & johnson"], "PG": ["procter"],
    "KO": ["coca-cola"], "PEP": ["pepsico"], "WMT": ["walmart"], "COST": ["costco"],
    "UNH": ["unitedhealth"], "XOM": ["exxon"], "HD": ["home depot"], "AVGO": ["broadcom"],
    "005930.KS": ["samsung"], "000660.KS": ["sk hynix"], "005380.KS": ["hyundai"], "035420.KS": ["naver"],
    "051910.KS": ["lg chem"], "SPY": ["s&p 500", "wall street"], "QQQ": ["nasdaq"],
    "GLD": ["gold", "oltin"], "SLV": ["silver", "kumush"], "TLT": ["treasury", "bond yields", "obligatsiya"],
    "IEF": ["treasury"], "UUP": ["dollar index", "us dollar"], "IBIT": ["bitcoin", "bitkoin", "crypto"],
}
