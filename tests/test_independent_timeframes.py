import pandas as pd

from market_data import derive_five_minute_candles
from multi_timeframe import INTERVALS, read_timeframe
import research_engine


def minute_bars(count=300):
    start = pd.Timestamp("2025-01-01T00:00:00Z")
    rows = []
    price = 2600.0
    for i in range(count):
        close = price + 0.25
        rows.append({
            "datetime": start + pd.Timedelta(minutes=i),
            "open": price,
            "high": close + 0.10,
            "low": price - 0.10,
            "close": close,
            "volume": 10,
        })
        price = close
    return pd.DataFrame(rows)


def test_m5_is_aggregated_from_completed_m1_without_provider_interval():
    source = minute_bars(300)
    m5 = derive_five_minute_candles(source, 300)

    assert INTERVALS["M5"] == "5min"
    assert len(m5) == 60
    assert m5.iloc[0]["open"] == source.iloc[0]["open"]
    assert m5.iloc[0]["close"] == source.iloc[4]["close"]
    assert m5.iloc[0]["high"] == source.iloc[:5]["high"].max()
    assert m5.iloc[0]["low"] == source.iloc[:5]["low"].min()
    assert m5.iloc[0]["volume"] == source.iloc[:5]["volume"].sum()


def test_m1_and_m5_use_the_same_completed_candle_structure_rules():
    bars = minute_bars(260)
    assert read_timeframe(bars, "M1") == read_timeframe(bars, "M5")


def test_opposing_other_timeframe_does_not_veto_local_trade_setup(monkeypatch):
    bars = minute_bars(260)
    monkeypatch.setattr(research_engine, "read_timeframe", lambda df, label: "BULLISH")
    monkeypatch.setattr(research_engine, "analyze_structure", lambda x, atr: {
        "trend": "BULLISH", "liquidity_sweeps": []
    })
    monkeypatch.setattr(research_engine, "analyze_fibonacci", lambda x, atr: {
        "status": "UNAVAILABLE", "direction": "NEUTRAL", "retracement_status": "UNAVAILABLE"
    })
    monkeypatch.setattr(research_engine, "select_strategy", lambda x, atr, smc, fib: {
        "selected": "TREND_PULLBACK",
        "explanation": "Local trend pullback candidate.",
        "patterns": [{"name": "Bullish engulfing", "direction": "BULLISH"}],
        "candidates": [{"name": "TREND_PULLBACK"}],
    })

    result = research_engine.build_research(
        bars,
        {"D1": "BEARISH", "H4": "BEARISH"},
        "SCALP",
        timeframe_label="M5",
    )

    assert result["decision"] == "BUY"
    assert result["entry_low"] < result["entry_high"]
    assert result["timeframe_confluence"]["opposed"] == ["D1", "H4"]
