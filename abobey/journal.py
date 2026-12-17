"""Savdo jurnali (SQLite): har bir savdo, sababi va kapital egri chizig'i saqlanadi."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass
class Trade:
    symbol: str
    entry_ts: int
    exit_ts: int
    entry: float
    exit: float
    qty: float
    pnl: float
    entry_reason: str
    exit_reason: str

    @property
    def r_multiple(self) -> float:
        return self.pnl / (abs(self.entry * self.qty) or 1) * 100  # foizda


class Journal:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS trades(
              id INTEGER PRIMARY KEY, symbol TEXT, entry_ts INTEGER, exit_ts INTEGER,
              entry REAL, exit REAL, qty REAL, pnl REAL, entry_reason TEXT, exit_reason TEXT);
            CREATE TABLE IF NOT EXISTS equity(ts INTEGER, equity REAL);
            CREATE TABLE IF NOT EXISTS events(ts INTEGER, kind TEXT, message TEXT);
            CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT);
            """
        )

    def get_state(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_state(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (key, value))
        self.db.commit()

    def add_trade(self, t: Trade) -> None:
        self.db.execute(
            "INSERT INTO trades(symbol,entry_ts,exit_ts,entry,exit,qty,pnl,entry_reason,exit_reason) VALUES(?,?,?,?,?,?,?,?,?)",
            (t.symbol, t.entry_ts, t.exit_ts, t.entry, t.exit, t.qty, t.pnl, t.entry_reason, t.exit_reason),
        )
        self.db.commit()

    def add_equity(self, ts: int, equity: float) -> None:
        self.db.execute("INSERT INTO equity VALUES(?,?)", (ts, equity))

    def log(self, ts: int, kind: str, message: str) -> None:
        self.db.execute("INSERT INTO events VALUES(?,?,?)", (ts, kind, message))

    def commit(self) -> None:
        self.db.commit()

    def trades(self) -> list[Trade]:
        rows = self.db.execute(
            "SELECT symbol,entry_ts,exit_ts,entry,exit,qty,pnl,entry_reason,exit_reason FROM trades ORDER BY exit_ts"
        ).fetchall()
        return [Trade(*r) for r in rows]

    def equity_curve(self) -> list[tuple[int, float]]:
        return self.db.execute("SELECT ts, equity FROM equity ORDER BY ts").fetchall()

    def events(self, kind: str | None = None) -> list[tuple[int, str, str]]:
        q = "SELECT ts, kind, message FROM events" + (" WHERE kind=?" if kind else "") + " ORDER BY ts"
        return self.db.execute(q, (kind,) if kind else ()).fetchall()
