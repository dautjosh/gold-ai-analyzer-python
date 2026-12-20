"""Causality-aware OHLCV backtest. Signals use completed bars; fills begin next bar."""
from __future__ import annotations
import math
import pandas as pd
from research_engine import build_research


def run_backtest(frame: pd.DataFrame, timeframe_label: str = "M15", mode: str = "SCALP",
                 max_signals: int = 100, warmup: int = 220, cost_bps: float = 0.0) -> dict:
    if frame is None or len(frame) < warmup + 10:
        return {"status":"INSUFFICIENT_HISTORY","trades":[],"metrics":{"trades":0},
                "note":f"At least {warmup+10} candles are required; no performance claim is made."}
    x=frame.reset_index(drop=True).copy()
    x["datetime"]=pd.to_datetime(x["datetime"],utc=True)
    # Sample every completed bar but cap the work. Each decision sees only its prefix.
    stride=max(1, math.ceil((len(x)-warmup)/max_signals))
    trades=[]
    for i in range(warmup, len(x)-1, stride):
        prefix=x.iloc[:i+1].copy()
        # Historical prefixes must be judged at their own endpoint, not inherit
        # the present-day freshness metadata attached to the full live download.
        prefix.attrs.pop("quality", None)
        result=build_research(prefix, {}, mode, timeframe_label=timeframe_label)
        side=result.get("decision")
        keys=("entry_low","entry_high","stop_loss","tp1")
        if side not in ("BUY","SELL") or any(result.get(k) is None for k in keys):
            continue
        direction=1 if side=="BUY" else -1
        entry=(float(result["entry_low"])+float(result["entry_high"]))/2
        stop=float(result["stop_loss"]); target=float(result["tp1"])
        # No same-bar fills: earliest fill is the next candle's open.
        entry_bar=x.iloc[i+1]
        fill=float(entry_bar.open)
        if (direction==1 and (fill>float(result["entry_high"]) or fill<float(result["entry_low"]))) or (direction==-1 and (fill<float(result["entry_low"]) or fill>float(result["entry_high"]))):
            continue
        outcome="OPEN"; exit_price=float(x.close.iloc[-1]); exit_time=str(x.datetime.iloc[-1])
        for j in range(i+1,len(x)):
            bar=x.iloc[j]
            stop_hit = bar.low <= stop if direction==1 else bar.high >= stop
            target_hit = bar.high >= target if direction==1 else bar.low <= target
            # Conservative ambiguity rule: if both touched in one candle, assume stop first.
            if stop_hit:
                outcome="LOSS"; exit_price=stop; exit_time=str(bar.datetime); break
            if target_hit:
                outcome="WIN"; exit_price=target; exit_time=str(bar.datetime); break
        gross=direction*(exit_price-fill)
        cost=abs(fill)*float(cost_bps)/10000
        pnl=gross-cost
        risk=abs(fill-stop)
        trades.append({"signal_time":str(x.datetime.iloc[i]),"entry_time":str(entry_bar.datetime),
                       "exit_time":exit_time,"side":side,"strategy":result.get("strategy"),
                       "entry":fill,"stop":stop,"target":target,"exit":exit_price,
                       "outcome":outcome,"pnl":round(pnl,8),
                       "r_multiple":round(pnl/risk,4) if risk else None})
    closed=[t for t in trades if t["outcome"] in ("WIN","LOSS")]
    wins=[t for t in closed if t["pnl"]>0]
    losses=[t for t in closed if t["pnl"]<=0]
    net=sum(t["pnl"] for t in closed)
    gross_win=sum(t["pnl"] for t in wins); gross_loss=abs(sum(t["pnl"] for t in losses))
    peak=equity=0.0; max_dd=0.0
    for trade in closed:
        equity+=trade["pnl"]; peak=max(peak,equity); max_dd=max(max_dd,peak-equity)
    def grouped_stats(key):
        grouped={}
        for trade in closed:
            name=trade.get(key) or "UNCLASSIFIED"
            bucket=grouped.setdefault(name,{"closed":0,"wins":0,"losses":0,"net_pnl_price_units":0.0})
            bucket["closed"]+=1
            bucket["wins"]+=trade["pnl"]>0
            bucket["losses"]+=trade["pnl"]<=0
            bucket["net_pnl_price_units"]+=trade["pnl"]
        for bucket in grouped.values():
            bucket["win_rate_pct"]=round(100*bucket["wins"]/bucket["closed"],2) if bucket["closed"] else None
            bucket["net_pnl_price_units"]=round(bucket["net_pnl_price_units"],6)
        return grouped
    metrics={"trades":len(trades),"closed_trades":len(closed),"wins":len(wins),"losses":len(losses),
             "win_rate_pct":round(100*len(wins)/len(closed),2) if closed else None,
             "net_pnl_price_units":round(net,6),
             "profit_factor":round(gross_win/gross_loss,3) if gross_loss else (None if not gross_win else "INF"),
             "max_drawdown_price_units":round(max_dd,6),
             "average_r":round(sum(t["r_multiple"] or 0 for t in closed)/len(closed),3) if closed else None,
             "by_strategy":grouped_stats("strategy"),"by_side":grouped_stats("side")}
    return {"status":"READY" if closed else "NO_CLOSED_TRADES","trades":trades,"metrics":metrics,
            "method":"Next-bar-open fills; completed-candle-only signals; stop-first when stop and target occur in the same bar.",
            "limitations":"Heuristic strategy, no spread/slippage model unless cost_bps is supplied, no guarantee of future results. Open trades excluded from win-rate metrics."}
