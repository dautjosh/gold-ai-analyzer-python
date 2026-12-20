from datetime import datetime, timezone

import pandas as pd

from session_engine import build_session_context
from news_context import _score, _seen_at


def test_session_context_uses_completed_candles_and_reports_active_sessions():
    times = pd.date_range("2026-12-20T00:00:00Z", periods=24, freq="15min")
    frame = pd.DataFrame({
        "datetime": times,
        "open": [100.0] * len(times),
        "high": [101.0 + i / 100 for i in range(len(times))],
        "low": [99.0 - i / 100 for i in range(len(times))],
        "close": [100.0] * len(times),
        "volume": [1] * len(times),
    })
    now = datetime(2026, 12, 20, 5, 45, tzinfo=timezone.utc)
    result = build_session_context(frame, last_price=102.0, atr=1.0, now=now)
    assert result["status"] == "READY"
    assert "ASIA" in result["active_sessions"]
    assert "TOKYO" in result["active_sessions"]
    assert result["sessions"]["ASIA"]["status"] == "ACTIVE"
    assert result["sessions"]["TOKYO"]["status"] == "ACTIVE"
    assert result["sessions"]["ASIA"]["high"] > result["sessions"]["ASIA"]["low"]


def test_session_context_does_not_claim_range_when_history_does_not_cover_open():
    frame = pd.DataFrame({
        "datetime": pd.to_datetime(["2026-12-20T03:00:00Z", "2026-12-20T03:15:00Z"], utc=True),
        "high": [101.0, 102.0],
        "low": [99.0, 98.0],
    })
    now = datetime(2026, 12, 20, 4, 0, tzinfo=timezone.utc)
    result = build_session_context(frame, last_price=100.0, now=now)
    assert result["sessions"]["ASIA"]["status"] == "INCOMPLETE"


def test_news_relevance_scoring_and_gdelt_seen_timestamp():
    score, topics = _score("Federal Reserve signals rate decision as gold prices rise")
    assert score >= 7
    assert "federal reserve" in topics
    assert _seen_at("20261220T080000Z") == "2026-12-20T08:00:00+00:00"
    assert _seen_at("not-a-date") is None


def test_bitcoin_news_relevance_terms_are_recognized():
    score, topics = _score("Bitcoin spot ETF sees new inflows")
    assert score >= 7
    assert "bitcoin" in topics
