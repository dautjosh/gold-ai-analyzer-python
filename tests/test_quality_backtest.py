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
    q=assess_candles(df,"1min",now=pd.Timestamp("2026-12-20T09:20:00Z"),symbol="BTC/USD")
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
    q=assess_candles(df,"1min",now=pd.Timestamp("2026-12-20T09:20:00Z"),symbol="BTC/USD")
    assert q["gap_count"]>=1
    assert q["trade_eligible"]


def test_backtest_requires_sufficient_history():
    result=run_backtest(candles(100))
    assert result["status"]=="INSUFFICIENT_HISTORY"

def test_stale_market_data_is_not_trade_eligible():
    df=candles()
    q=assess_candles(df,"1min",now=pd.Timestamp("2026-12-20T12:00:00Z"),symbol="BTC/USD")
    assert q["status"]=="STALE"
    assert not q["trade_eligible"]


def test_backtest_passes_only_historical_prefix_to_strategy(monkeypatch):
    import backtest_engine
    seen=[]
    def fake_research(prefix, *args, **kwargs):
        seen.append(len(prefix))
        return {"decision":"WAIT"}
    monkeypatch.setattr(backtest_engine,"build_research",fake_research)
    result=backtest_engine.run_backtest(candles(245),max_signals=2,warmup=220)
    assert result["status"]=="NO_CLOSED_TRADES"
    assert seen and seen[0]==221
    assert max(seen)<245


def test_forward_tracker_ignores_signal_candle_for_outcome(tmp_path, monkeypatch):
    import forward_tracker
    monkeypatch.setattr(forward_tracker,"DB_PATH",str(tmp_path/"forward.sqlite3"))
    df=candles(3)
    signal={"decision":"BUY","strategy":"TREND_PULLBACK","entry_low":99.0,
            "entry_high":101.0,"stop_loss":98.0,"tp1":102.0}
    forward_tracker.record_signal("XAU/USD","M1",pd.Timestamp(df.datetime.iloc[0]).isoformat(),signal)
    # The signal candle itself touches TP, but the later candles do not.
    df.loc[0,"high"]=103.0
    df.loc[1,"high"]=101.5
    df.loc[1,"low"]=100.0
    df.loc[2,"high"]=101.5
    df.loc[2,"low"]=100.0
    assert forward_tracker.update_outcomes("XAU/USD","M1",df)==0
    summary=forward_tracker.performance_summary("XAU/USD")
    assert summary["open_signals"]==1



def test_gold_weekend_closure_is_not_reported_as_stale():
    df=candles(80,start="2026-12-18T00:00:00Z",interval="15min")
    q=assess_candles(df,"15min",now=pd.Timestamp("2026-12-20T05:00:00Z"),symbol="XAU/USD")
    assert q["status"]=="MARKET_CLOSED"
    assert q["market_closed"]
    assert not q["trade_eligible"]
    assert not any("older than the freshness limit" in item for item in q["warnings"])


def test_gold_weekend_gap_is_not_counted_as_missing_trading_data():
    df=pd.DataFrame({
        "datetime":pd.to_datetime(["2026-12-18T21:00:00Z","2026-12-20T23:00:00Z"]),
        "open":[100,101],"high":[101,102],"low":[99,100],"close":[100.5,101.5],"volume":[10,10]
    })
    q=assess_candles(df,"1h",now=pd.Timestamp("2026-12-21T00:00:00Z"),symbol="XAU/USD")
    assert q["gap_count"]==0


def test_btc_weekend_remains_continuously_tradable():
    df=candles(80,start="2026-12-18T00:00:00Z",interval="15min")
    q=assess_candles(df,"15min",now=pd.Timestamp("2026-12-20T05:00:00Z"),symbol="BTC/USD")
    assert q["status"]=="STALE"
    assert not q["market_closed"]


def test_stale_guard_keeps_real_indicator_values_for_display():
    from research_engine import build_research
    df=candles(260,start="2026-12-18T00:00:00Z",interval="15min")
    df.attrs["quality"]={"status":"MARKET_CLOSED","market_closed":True,
                         "trade_eligible":False,"issues":[],"warnings":["Gold market is closed."],
                         "bars":len(df),"gap_count":0}
    result=build_research(df,{}, "SCALP",timeframe_label="M15")
    assert result["decision"]=="WAIT"
    assert result["atr"] is not None and result["atr"]>0
    assert result["rsi"] is not None and 0<=result["rsi"]<=100
    assert result["ema20"] is not None


def test_gold_weekend_is_not_assumed_if_friday_data_ended_early():
    df=candles(20,start="2026-12-18T00:00:00Z",interval="15min")
    q=assess_candles(df,"15min",now=pd.Timestamp("2026-12-20T05:00:00Z"),symbol="XAU/USD")
    assert q["status"]=="STALE"
    assert not q["market_closed"]


def test_backtest_reports_risk_normalized_strategy_metrics(monkeypatch):
    import backtest_engine
    def fake_research(prefix, *args, **kwargs):
        last=float(prefix.close.iloc[-1])
        mid=last+0.1
        return {"decision":"BUY","strategy":"TREND_PULLBACK",
                "entry_low":mid-0.05,"entry_high":mid+0.05,
                "stop_loss":mid-0.5,"tp1":mid+0.15}
    monkeypatch.setattr(backtest_engine,"build_research",fake_research)
    result=backtest_engine.run_backtest(candles(260),max_signals=4,warmup=220)
    metrics=result["metrics"]
    assert metrics["closed_trades"] > 0
    assert metrics["expectancy_r"] is not None
    assert metrics["max_drawdown_r"] >= 0
    stats=metrics["by_strategy"]["TREND_PULLBACK"]
    assert stats["expectancy_r"] is not None
    assert stats["profit_factor"] == "INF"
    assert stats["sample_quality"] == "EARLY"


def test_historical_report_renderer_marks_simulation_and_sample_size():
    from backtest_report import render_backtest_html
    page=render_backtest_html({
        "status":"READY","symbol":"XAU/USD","timeframe":"M15","mode":"SCALP",
        "candles_tested":300,"metrics":{"closed_trades":3,"wins":2,"losses":1,
        "win_rate_pct":66.7,"profit_factor":1.5,"expectancy_r":0.2,
        "max_drawdown_r":0.5,"net_pnl_price_units":1.2,"sample_quality":"EARLY",
        "by_strategy":{"TREND_PULLBACK":{"closed":3,"wins":2,"losses":1,
        "win_rate_pct":66.7,"expectancy_r":0.2,"profit_factor":1.5,"sample_quality":"EARLY"}}},
        "trades":[],"method":"Next-bar-open simulation","limitations":"No spread model"
    })
    assert "Historical strategy report" in page
    assert "Sample assessment: EARLY" in page
    assert "Strategy comparison" in page
    assert "No orders are placed" in page



def test_backtest_reports_each_staged_take_profit_touch(monkeypatch):
    import backtest_engine
    df = candles(260)
    # Keep later highs below TP2/TP3 while the first target is reached.
    df.loc[221:, "high"] = 100.25
    df.loc[221:, "low"] = 99.90
    df.loc[221:, "open"] = 100.10
    df.loc[221:, "close"] = 100.15

    def fake_research(prefix, *args, **kwargs):
        return {"decision":"BUY","strategy":"STAGED_TEST",
                "entry_low":100.05,"entry_high":100.15,
                "stop_loss":99.50,"tp1":100.20,"tp2":100.30,"tp3":100.40}

    monkeypatch.setattr(backtest_engine, "build_research", fake_research)
    result = backtest_engine.run_backtest(df, max_signals=1, warmup=220)
    assert result["metrics"]["tp1_hits"] == 1
    assert result["metrics"]["tp2_hits"] == 0
    assert result["metrics"]["tp3_hits"] == 0
    assert result["trades"][0]["tp1_hit"] is True
    assert result["trades"][0]["tp2_hit"] is False
    assert result["trades"][0]["tp3_hit"] is False



def test_forward_tracker_records_tp1_tp2_tp3_separately(tmp_path, monkeypatch):
    import forward_tracker
    monkeypatch.setattr(forward_tracker, "DB_PATH", str(tmp_path / "three_targets.sqlite3"))
    df = candles(5)
    df.loc[1, ["low", "high"]] = [100.0, 100.2]  # entry-zone touch only
    df.loc[2, ["low", "high"]] = [100.2, 101.2]  # TP1
    df.loc[3, ["low", "high"]] = [101.2, 102.2]  # TP2
    df.loc[4, ["low", "high"]] = [102.2, 103.2]  # TP3
    signal = {"decision":"BUY", "strategy":"SMART_SCALP_M1",
              "entry_low":99.9, "entry_high":100.1, "stop_loss":98.0,
              "tp1":101.0, "tp2":102.0, "tp3":103.0}
    forward_tracker.record_signal("XAU/USD", "M1", pd.Timestamp(df.datetime.iloc[0]).isoformat(), signal)
    assert forward_tracker.update_outcomes("XAU/USD", "M1", df) == 1
    summary = forward_tracker.performance_summary("XAU/USD")
    assert summary["target_touched"] == 1
    assert summary["target2_touched"] == 1
    assert summary["target3_touched"] == 1
