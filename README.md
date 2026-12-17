# Abobey — ko'p agentli xavfsiz savdo yordamchisi (v0.5)

> **Muhim:** faqat **paper trading** (virtual pul). Real savdo kod ichida bloklangan, API kalit kerak emas.
> Faqat yirik, ishonchli kompaniyalar aksiyalari. Daromad **kafolatlanmaydi**.

## Agentlar jamoasi
| Agent | Vazifasi |
|---|---|
| supervisor | Bosh agent: jamoani boshqaradi, kill switch, hisobot |
| news | Fed, SEC, CNBC, MarketWatch, BBC va b. yangiliklarini o'qib, aksiya bo'yicha xavfni baholaydi |
| analyst | Texnik tahlil (EMA50/EMA200 trend, RSI, ATR) va savdo taklifi |
| security | Faqat ro'yxatdagi yirik kompaniyalar, penny stock yo'q, short/leverage yo'q, faqat paper |
| risk | Savdoga 1% risk, kunlik zarar 3%, umumiy pasayish 10% da to'xtash |
| execution | Virtual ijro, stop-loss va take-profit |
| performance | Jurnal, o'z-o'zini tahlil, yomon natijada riskni kamaytirish |

Agentlar faqat xabar shinasi (`abobey/bus.py`) orqali gaplashadi. Yangi agent qo'shish:
`Agent` sinfidan meros oling, kerakli mavzuga obuna bo'ling, `Supervisor.add()` bilan qo'shing.

Ruxsat etilgan aksiyalar: `abobey/universe.py` (Apple, Microsoft, NVIDIA, Google, Amazon, Meta,
JPMorgan, Visa, Coca-Cola, Samsung, SK hynix, Hyundai, S&P 500 ETF va b.). Ro'yxatni o'zingiz tahrirlaysiz.

## O'rnatish va ishga tushirish
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp config.example.json config.json                    # Koreya aksiyalari: config.korea.json
python main.py team                                   # agentlar ro'yxati
python main.py backtest --live-data --bars 2600       # ~10 yillik haqiqiy tarixda sinov
python main.py news                                   # yangiliklar va xavf bahosi
python main.py paper                                  # jonli paper trading (soatiga bir tekshiradi)
python -m pytest -q tests                             # 31 ta test
```

## GitHub orqali yangilanish
1. Bir marta: `bash setup_github.sh` (papkani GitHub'dagi `abobey` repoga ulaydi; token va bazaga tegmaydi).
2. Keyin yangi o'zgarishlar PR bo'lib keladi. GitHub'da **Merge** bosing.
3. Abobey ishlab turgan bo'lsa, 1 daqiqa ichida o'zi yangilanadi va Telegram'ga xabar yozadi.
   Darhol kerak bo'lsa, Telegram'da `yangilan` deb yozing.
   `bash start.sh` har safar ham eng so'nggi versiyani oladi. O'chirish: `ABOBEY_AUTO_UPDATE=0`.

## Abobey HQ: agentlar ofisi (jonli animatsiya)
`bash start.sh` ishga tushganda brauzerda http://127.0.0.1:8765 avtomatik ochiladi.
U yerda har bir agent (Bosh agent, Yangiliklar, Bozor, Tahlilchi, Xavfsizlik, Risk, Ijrochi, Hisobchi)
o'z stolida nima qilayotgani real vaqtda ko'rinadi. Bo'sh agentlar dam olish burchagiga boradi,
xavf bo'lsa qizil halqa chiqadi. Sahifa faqat shu kompyuterda ochiladi, hech qanday maxfiy ma'lumot ko'rsatmaydi.
Brauzer ochilmasin desangiz: `python3 main.py paper --telegram --no-browser`.

## Abobey bilan gaplashish
Terminalda: `python main.py chat --live-data`. Telegram orqali (telefoningizdan):
1. Telegram'da @BotFather → `/newbot` → token oling.
2. Botingizga biror xabar yozing, so'ng: `ABOBEY_TELEGRAM_TOKEN=<token> python main.py telegram-id`
3. Ishga tushiring: `ABOBEY_TELEGRAM_TOKEN=<token> ABOBEY_TELEGRAM_CHAT_ID=<id> python main.py paper --telegram`

Bot faqat sizning chat ID'ingizga javob beradi. Har kuni soat 07:00 da (Seul vaqti) ertalabki hisobot yuboradi.

| Siz yozasiz | Abobey nima qiladi |
|---|---|
| bugun faqat sot | yangi xarid yo'q, chiqish signallari ishlaydi |
| faqat kuzat | hech qanday buyurtma yo'q (stop-loss himoyasi ishlaydi) |
| savdo qil / buy | oddiy rejim |
| to'xtat | pauza |
| hammasini sot | barcha virtual pozitsiyalarni yopadi |
| riskni kamaytir 0.5 | riskni yarmiga tushiradi |
| holat | kapital va pozitsiyalar |
| maslahat | har bir aksiya bo'yicha tahlil |

Buyruqlar xavfsizlik limitlarini buzolmaydi: "riskni oshir", "real pul", "leverage", "short" rad etiladi.

## Yangiliklarni Claude bilan tahlil qilish (ixtiyoriy)
Odatiy holatda yangiliklar kalit so'zlar orqali baholanadi. Aniqroq tahlil uchun:
`bash start.sh --claude` — Anthropic API kalitini so'raydi (console.anthropic.com, pullik, odatda kuniga
bir necha sent) va `.env` ga saqlaydi. Claude har bir yangi sarlavhani o'qib, qaysi kompaniyaga tegishli
ekanini, ta'sirini va jiddiy xavf bor-yo'qligini aniqlaydi, ertalabki hisobotga o'zbekcha qisqa mazmun qo'shadi.
Kalit ishlamasa, Abobey avtomatik ravishda kalit so'zlar usuliga qaytadi.

## 24/7 ishlatish
**MacBook'da:** `bash start.sh` ishlayotganda MacBook uxlamaydi (caffeinate), xatodan keyin Abobey o'zi
qayta ishga tushadi va virtual portfel saqlanib qoladi. Shart: zaryadlovchi ulangan, qopqoq ochiq,
internet bor, Terminal oynasi yopilmagan.

**Bulut serverda (MacBook o'chiq bo'lsa ham ishlaydi):** eng arzon Linux server (Ubuntu, 1 GB RAM yetadi;
oyiga taxminan 4–6 dollar yoki bepul tariflar) ijaraga olinadi:
1. Serverga `Abobey` papkasini ko'chiring (`scp -r ~/Jarvis/Abobey ubuntu@SERVER_IP:~/`), `.env` ham birga.
2. Serverda: `cd ~/Abobey && python3 main.py check-token` (token ishlashini tekshirish).
3. `abobey.service` faylidagi ko'rsatma bo'yicha xizmatni yoqing. Server qayta yonsa ham Abobey o'zi ishga tushadi.
Bir vaqtda faqat BITTA joyda ishlating (MacBook yoki server), aks holda Telegram xabarlari ikkiga bo'linadi.

## Virtual kapitalni o'zgartirish
Telegram'da: `kapital 200000` → Abobey tasdiq so'raydi → `ha`. Virtual hisob yangi summa bilan noldan boshlanadi.
Yoki `config.json` dagi `deposit_krw` ni o'zgartiring va `abobey_paper.db` faylini o'chiring.

## Xavfsizlik qoidalari
1. Real pulga o'tishdan oldin kamida 3 oy paper trading va 30+ savdo.
2. Profit factor 1.3 dan past bo'lsa real pulga o'tilmaydi.
3. Broker API kalitida pul yechish ruxsati hech qachon berilmaydi.
4. Faqat yo'qotishga tayyor summa bilan.

## Broker (keyingi bosqich)
Koreyada yashovchi uchun: Korea Investment & Securities (KIS) Open API (AQSh va Koreya aksiyalari)
yoki Interactive Brokers. Hozircha ulanmagan: avval paper natijalari kerak.
