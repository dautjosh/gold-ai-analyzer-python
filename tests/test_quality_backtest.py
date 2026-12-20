import pandas as pd
from market_quality import assess_candles
from backtest_engine import run_backtest


def candles(n=80, start="2026-12-20T08:00:00Z", interval="1min"):
    freq={"1min":"min","5min":"5min","15min":"15min","30min":"30min","1h":"h","4h":"4h","1day":"D"}[interval]
    dt=pd.date_range(start,periods=n,freq=freq,tz="UTC")
    close=[100+i*.1 for i in range(n)]
    return pd.DataFrame({"datetime":dt,"open":close,"high":[v+.2 for v in close],
                         "low":[v-.2 for v in close],"close":close,
                         "volume":[10]*n})


def test_quality_accepts_clean_recent_series():
    df=candles()
    q=assess_candles(df,"1min",now=pd.Timestamp("2026-12-20T09:20:00Z"))
    assert q["status"]=="GOOD"
    assert q["trade_eligible"]


def test_quality_rejects_impossible_ohlc():
    df=candles()
    df.loc[5,"high"]=df.loc[5,"low"]-.5
    q=assess_candles(df,"1min",now=pd.Timestamp("2026-12-20T09:20:00Z"))
    assert q["status"]=="INVALID"
    assert not q["trade_eligible"]


def test_quality_reports_gaps_without_fabricating_bars():
    df=candles()
    df=df.drop(index=20).reset_index(drop=True)
    q=assess_candles(df,"1min",now=pd.Timestamp("2026-12-20T09:20:00Z"))
    assert q["gap_count"]>=1
    assert q["trade_eligible"]


def test_backtest_requires_sufficient_history():
    result=run_backtest(candles(100))
    assert result["status"]=="INSUFFICIENT_HISTORY"
