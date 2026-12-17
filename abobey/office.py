"""Abobey "virtual ofisi": agentlar nima qilayotganini real vaqtda ko'rsatadi.

OfficeTracker xabar shinasidagi har bir xabarni kuzatib, har bir agentning joriy holatini
(o'zbekcha matn) va so'nggi voqealar lentasini saqlaydi. `serve()` esa faqat shu kompyuter
uchun (127.0.0.1) kichik veb-server ochadi: brauzerda http://127.0.0.1:8765
Hech qanday maxfiy ma'lumot (token, kalit) sahifaga chiqmaydi.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AGENTS = {
    "supervisor": "Bosh agent",
    "news": "Yangiliklar agenti",
    "market": "Bozor agenti",
    "analyst": "Tahlilchi",
    "security": "Xavfsizlik",
    "risk": "Risk menejeri",
    "execution": "Ijrochi",
    "performance": "Hisobchi",
    "earnings": "Hisobot agenti",
    "macro": "Makro agent",
    "critic": "Tanqidchi",
}
IDLE_AFTER = 90  # soniya: shundan keyin agent "dam olyapti"


class OfficeTracker:
    def __init__(self):
        now = time.time()
        self.status = {k: {"text": "ishga tayyor", "state": "idle", "since": now} for k in AGENTS}
        self.events: deque = deque(maxlen=40)
        self.lock = threading.Lock()

    def set(self, agent: str, text: str, state: str = "work", event: bool = False) -> None:
        with self.lock:
            self.status[agent] = {"text": text, "state": state, "since": time.time()}
            if event:
                self.events.appendleft({"t": time.time(), "agent": AGENTS.get(agent, agent), "text": text, "state": state})

    def on_message(self, topic: str, sender: str, d: dict) -> None:
        sym = d.get("symbol", "")
        if topic == "bar":
            self.set("market", f"{sym} narxini oldi")
            self.set("analyst", f"{sym} grafigini tahlil qilyapti")
            self.set("execution", f"{sym} stop-loss'ni kuzatyapti")
        elif topic == "news.read":
            self.set("news", f"{d.get('count', 0)} ta sarlavhani o'qidi")
        elif topic == "news":
            if d.get("block"):
                self.set("news", f"{sym}: XAVFLI xabar topdi!", "alert", event=True)
            else:
                self.set("news", f"{sym} yangiliklarini o'qidi: normal")
        elif topic == "proposal":
            self.set("analyst", f"{sym} sotib olishni taklif qildi", "work", event=True)
            self.set("critic", f"{sym}: qarshi dalil izlayapti")
            self.set("security", f"{sym} taklifini tekshiryapti")
        elif topic == "proposal.vetted":
            self.set("security", f"{sym}: ruxsat berdi")
            self.set("risk", f"{sym} uchun hajm hisoblayapti")
        elif topic == "rejected":
            who = d.get("by", sender)
            self.set(who if who in AGENTS else "risk", f"{sym} rad etildi: {d.get('reason', '')}"[:90], "alert", event=True)
        elif topic == "order":
            if d.get("side") == "sell":
                self.set("analyst", f"{sym}: trend tugadi, sotish", "work", event=True)
            else:
                self.set("risk", f"{sym}: ruxsat, {d.get('qty', 0):.4g} dona")
        elif topic == "filled":
            self.set("execution", f"{sym} virtual XARID qildi", "work", event=True)
        elif topic == "trade.closed":
            pnl = d.get("pnl", 0)
            self.set("execution", f"{sym} virtual SOTDI", "work", event=True)
            self.set("performance", f"jurnalga yozdi: {'foyda' if pnl > 0 else 'zarar'}", "work", event=True)
        elif topic == "earnings.check":
            days = d.get("days", 99)
            if d.get("held") and days <= 3:
                self.set("earnings", f"{sym}: hisobotga {days:.0f} kun! Ehtiyot", "alert")
            else:
                self.set("earnings", f"{sym}: hisobotga ~{days:.0f} kun")
        elif topic == "critic.note":
            self.set("critic", f"{sym}: e'tiroz — {d.get('objections', [''])[0]}"[:90], "work", event=True)
        elif topic == "risk.adjust":
            self.set("performance", d.get("note", "riskni moslashtirdi")[:90], "work", event=True)
        elif topic == "halt":
            self.set("supervisor", "FAVQULODDA TO'XTATISH: " + d.get("reason", "")[:70], "alert", event=True)
        elif topic == "command":
            self.set("supervisor", f"buyruq: «{d.get('text', '')[:40]}»", "work", event=True)

    def snapshot(self, idle_text: dict | None = None) -> dict:
        idle_text = idle_text or {}
        now = time.time()
        with self.lock:
            agents = []
            for k, name in AGENTS.items():
                s = dict(self.status[k])
                if s["state"] == "idle" or (s["state"] != "alert" and now - s["since"] > IDLE_AFTER):
                    s = {"text": idle_text.get(k, "dam olyapti, kutmoqda"), "state": "idle", "since": s["since"]}
                agents.append({"id": k, "name": name, **s})
            return {"agents": agents, "events": list(self.events)}


def us_market_open(ts: float | None = None) -> bool:
    """AQSh birjasi ochiqmi (Nyu-York vaqti 9:30-16:00, dushanba-juma; bayramlar hisobga olinmagan)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny = datetime.fromtimestamp(ts or time.time(), ZoneInfo("America/New_York"))
    return ny.weekday() < 5 and (9, 30) <= (ny.hour, ny.minute) < (16, 0)


def idle_texts(sup) -> dict:
    """Bo'sh agentlar uchun foydali holat: keyingi tekshiruv, rejim, limitlar."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    cfg = sup.cfg
    nxt = getattr(sup, "next_check", 0) or 0
    when = datetime.fromtimestamp(nxt, ZoneInfo(cfg.timezone)).strftime("%H:%M") if nxt > time.time() else "tez orada"
    bozor = "AQSh bozori ochiq" if us_market_open() else "AQSh bozori yopiq"
    mode = sup.controls.mode
    n_pos = len(sup.broker.positions)
    return {
        "supervisor": {"normal": "jamoani kuzatmoqda", "sell_only": "rejim: faqat sotish",
                       "watch_only": "rejim: faqat kuzatish", "paused": "rejim: pauza"}.get(mode, "jamoani kuzatmoqda"),
        "news": f"keyingi o'qish {when} da",
        "market": f"{bozor} · keyingi narx {when}",
        "analyst": f"signal yo'q · keyingi tahlil {when}",
        "security": "qo'riqlamoqda: hammasi joyida",
        "risk": f"limitlar nazoratda · {n_pos} ta pozitsiya",
        "execution": "savdo yo'q (faqat kuzatish)" if mode in ("watch_only", "paused") else "buyurtma kutmoqda",
        "performance": f"kapital: {cfg.money(sup.broker.equity()).split(' (')[0]}",
        "earnings": _earnings_idle(sup),
        "macro": sup.macro.summary(int(time.time() * 1000)),
        "critic": "har bir xarid g'oyasini tekshiradi",
    }


def _earnings_idle(sup) -> str:
    now = int(time.time() * 1000)
    soon = sorted((d, s) for s in sup.cfg.symbols if (d := sup.earnings.days_to(s, now)) is not None)
    if not soon:
        return "hisobot kalendarini kuzatmoqda"
    d, s = soon[0]
    return f"eng yaqin hisobot: {s}, ~{d:.0f} kun"


def build_state(sup) -> dict:
    from .commands import MODES
    try:
        idle = idle_texts(sup)
    except Exception:
        idle = {}
    snap = sup.office.snapshot(idle)
    cfg = sup.cfg
    eq = sup.broker.equity()
    snap["kpi"] = {
        "capital": cfg.money(eq),
        "change": f"{(eq / cfg.starting_cash - 1) * 100:+.2f}%",
        "mode": MODES[sup.controls.mode].split(":")[0],
        "positions": [
            {"symbol": s, "value": cfg.money(p.qty * sup.broker.last_prices.get(s, p.entry)),
             "pnl": f"{(sup.broker.last_prices.get(s, p.entry) / p.entry - 1) * 100:+.1f}%"}
            for s, p in list(sup.broker.positions.items())
        ],
        "halted": sup.halted,
        "news_mode": sup.news.mode_text.split(" —")[0],
    }
    snap["time"] = time.time()
    snap["live"] = True
    return snap


HTML = Path(__file__).with_name("office.html")


def serve(sup, port: int = 8765) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path.startswith("/state"):
                try:
                    body = json.dumps(build_state(sup), ensure_ascii=False).encode()
                except Exception as e:  # holat o'qilayotganda o'zgarsa
                    body = json.dumps({"error": str(e)}).encode()
                ctype = "application/json; charset=utf-8"
            elif self.path in ("/", "/index.html"):
                body, ctype = HTML.read_bytes(), "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
