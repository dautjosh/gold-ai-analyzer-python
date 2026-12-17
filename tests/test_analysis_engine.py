import pandas as pd
from analysis_engine import add_indicators, detect_patterns


def candles(n=260):
    rows=[]
    price=2000.0
    for i in range(n):
        open_price=price
        close=price + (0.8 if i % 7 else -0.25)
        rows.append({"datetime":pd.Timestamp("2025-01-01",tz="UTC")+pd.Timedelta(minutes=15*i),
                     "open":open_price,"high":max(open_price,close)+0.5,
                     "low":min(open_price,close)-0.5,"close":close,"volume":100})
        price=close
    return pd.DataFrame(rows)


def test_indicator_engine_uses_completed_history():
    result=add_indicators(candles())
    last=result.iloc[-1]
    assert last.ema50 > 0
    assert last.ema200 > 0
    assert 0 <= last.rsi <= 100
    assert last.atr > 0


def test_pattern_detector_returns_evidence_list():
    df=candles()
    patterns=detect_patterns(df)
    assert isinstance(patterns,list)
    assert all("name" in p and p["direction"] in ("BULLISH","BEARISH","NEUTRAL") for p in patterns)
