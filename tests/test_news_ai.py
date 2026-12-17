import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from abobey.news import NewsItem, assess

NOW = datetime(2026, 12, 17, 11, 0, tzinfo=timezone.utc)
pytest.importorskip("pydantic")


class FakeMessages:
    def __init__(self):
        self.calls = 0

    def parse(self, **kw):
        self.calls += 1
        from abobey.news_ai import _schema_models
        Batch = _schema_models()
        items = [
            {"index": 0, "tickers": ["AAPL"], "impact": 1, "critical": False, "summary_uz": "Apple sudda yutdi."},
            {"index": 1, "tickers": ["NVDA"], "impact": -2, "critical": True, "summary_uz": "NVIDIA'da hisob muammosi."},
        ]
        return SimpleNamespace(stop_reason="end_turn", parsed_output=Batch(items=items))


def _items():
    return [NewsItem("CNBC", "Apple wins lawsuit against rival", "", NOW, 0.85),
            NewsItem("CNBC", "Nvidia faces accounting questions", "", NOW, 0.85)]


def test_claude_understands_context_and_caches():
    from abobey.news_ai import ClaudeNewsAnalyst, digest
    fake = SimpleNamespace(messages=FakeMessages())
    ai = ClaudeNewsAnalyst(client=fake)
    assert ai.enabled
    items = ai.enrich(_items())
    assert items[0].score == 1 and not items[0].critical      # "lawsuit" so'zi bo'lsa ham ijobiy
    assert not assess(items, "AAPL", now=NOW).block_trading
    assert assess(items, "NVDA", now=NOW).block_trading
    ai.enrich(_items())                                       # takroriy sarlavhalar qayta yuborilmaydi
    assert fake.messages.calls == 1
    assert "XAVF" in digest(items)


def test_falls_back_on_error():
    from abobey.news_ai import ClaudeNewsAnalyst

    class Broken:
        def parse(self, **kw):
            raise RuntimeError("down")
    ai = ClaudeNewsAnalyst(client=SimpleNamespace(messages=Broken()))
    items = ai.enrich(_items())
    assert items[0].tickers is None  # kalit so'zlar usuli saqlandi
