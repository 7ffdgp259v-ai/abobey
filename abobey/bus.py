"""Agentlar o'rtasidagi xabar shinasi (message bus).

Har bir agent mavzuga (topic) obuna bo'ladi va xabar e'lon qiladi. Barcha xabarlar audit
jurnaliga yoziladi: kim, qachon, nima dedi. Yangi agent qo'shish = yangi obunachi qo'shish.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Message:
    topic: str
    sender: str
    data: dict[str, Any] = field(default_factory=dict)
    ts: int = 0


class Bus:
    def __init__(self, audit: Callable[[Message], None] | None = None):
        self._subs: dict[str, list[Callable[[Message], None]]] = defaultdict(list)
        self._audit = audit

    def subscribe(self, topic: str, handler: Callable[[Message], None]) -> None:
        self._subs[topic].append(handler)

    def publish(self, msg: Message) -> None:
        if self._audit:
            self._audit(msg)
        for h in list(self._subs[msg.topic]):
            h(msg)


class Agent:
    """Barcha agentlar uchun asos. `name` audit jurnalida ko'rinadi."""

    name = "agent"
    role = ""

    def __init__(self, bus: Bus):
        self.bus = bus

    def say(self, topic: str, ts: int = 0, **data: Any) -> None:
        self.bus.publish(Message(topic, self.name, data, ts))
