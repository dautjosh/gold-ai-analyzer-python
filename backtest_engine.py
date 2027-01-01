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
        risk=abs(fill-stop)
        if not math.isfinite(risk) or risk <= 0:
            continue
        targets=[float(result.get("tp1", target)),
                 float(result["tp2"]) if result.get("tp2") is not None else fill+direction*risk*2.0,
                 float(result["tp3"]) if result.get("tp3") is not None else fill+direction*risk*3.0]
        targets=sorted(targets, reverse=(direction < 0))
        hit=[False,False,False]
        outcome="OPEN"; exit_price=float(x.close.iloc[-1]); exit_time=str(x.datetime.iloc[-1])
        realized_r=0.0
        for j in range(i+1,len(x)):
            bar=x.iloc[j]
            stop_hit = bar.low <= stop if direction==1 else bar.high >= stop
            touched=[
                (bar.high >= level if direction==1 else bar.low <= level) and not hit[k]
                for k,level in enumerate(targets)
            ]
            # A candle cannot reveal whether stop or target happened first.
            if stop_hit and any(touched):
                outcome="AMBIGUOUS"; exit_price=None; exit_time=str(bar.datetime); break
            if stop_hit:
                remaining=3-sum(hit)
                realized_r += remaining/3 * -1.0
                outcome="STOP_AFTER_PARTIAL" if any(hit) else "LOSS"
                exit_price=stop; exit_time=str(bar.datetime); break
            for k,was_touched in enumerate(touched):
                if was_touched:
                    hit[k]=True
                    realized_r += 1/3 * (abs(targets[k]-fill)/abs(fill-stop))
            if all(hit):
                outcome="TP3_REACHED"; exit_price=targets[2]; exit_time=str(bar.datetime); break
        risk=abs(fill-stop)
        cost=abs(fill)*float(cost_bps)/10000
        pnl=realized_r*risk-cost
        if outcome=="OPEN":
            pnl=0.0
        trades.append({"signal_time":str(x.datetime.iloc[i]),"entry_time":str(entry_bar.datetime),
                       "exit_time":exit_time,"side":side,"strategy":result.get("strategy"),
                       "entry":fill,"stop":stop,"target":targets[0],"targets":targets,
                       "tp1_hit":hit[0],"tp2_hit":hit[1],"tp3_hit":hit[2],
                       "exit":exit_price,"outcome":outcome,"pnl":round(pnl,8),
                       "r_multiple":round(pnl/risk,4) if risk and outcome!="AMBIGUOUS" else None})
    closed=[t for t in trades if t["outcome"] in ("WIN","LOSS","STOP_AFTER_PARTIAL","TP3_REACHED")]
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
        for name, bucket in grouped.items():
            subset=[t for t in closed if (t.get(key) or "UNCLASSIFIED")==name]
            r_values=[t["r_multiple"] for t in subset if t.get("r_multiple") is not None]
            winning=[t["pnl"] for t in subset if t["pnl"]>0]
            losing=[t["pnl"] for t in subset if t["pnl"]<=0]
            bucket["win_rate_pct"]=round(100*bucket["wins"]/bucket["closed"],2) if bucket["closed"] else None
            bucket["net_pnl_price_units"]=round(bucket["net_pnl_price_units"],6)
            bucket["expectancy_r"]=round(sum(r_values)/len(r_values),3) if r_values else None
            bucket["profit_factor"]=round(sum(winning)/abs(sum(losing)),3) if sum(losing)<0 else ("INF" if winning else None)
            bucket["sample_quality"]="EARLY" if bucket["closed"]<10 else ("DEVELOPING" if bucket["closed"]<30 else "LARGER SAMPLE")
        return grouped
    r_values=[t["r_multiple"] for t in closed if t.get("r_multiple") is not None]
    r_equity=r_peak=r_drawdown=0.0
    for trade in closed:
        r_equity += trade.get("r_multiple") or 0.0
        r_peak=max(r_peak,r_equity)
        r_drawdown=max(r_drawdown,r_peak-r_equity)
    average_win_r=round(sum(t["r_multiple"] for t in wins if t.get("r_multiple") is not None)/len(wins),3) if wins else None
    average_loss_r=round(sum(t["r_multiple"] for t in losses if t.get("r_multiple") is not None)/len(losses),3) if losses else None
    metrics={"trades":len(trades),"closed_trades":len(closed),"open_trades":len(trades)-len(closed),
             "wins":len(wins),"losses":len(losses),
             "tp1_hits":sum(bool(t.get("tp1_hit")) for t in trades),
             "tp2_hits":sum(bool(t.get("tp2_hit")) for t in trades),
             "tp3_hits":sum(bool(t.get("tp3_hit")) for t in trades),
             "win_rate_pct":round(100*len(wins)/len(closed),2) if closed else None,
             "net_pnl_price_units":round(net,6),
             "profit_factor":round(gross_win/gross_loss,3) if gross_loss else (None if not gross_win else "INF"),
             "max_drawdown_price_units":round(max_dd,6),
             "max_drawdown_r":round(r_drawdown,3),
             "expectancy_r":round(sum(r_values)/len(r_values),3) if r_values else None,
             "average_win_r":average_win_r,"average_loss_r":average_loss_r,
             "average_r":round(sum(r_values)/len(r_values),3) if r_values else None,
             "sample_quality":"EARLY" if len(closed)<10 else ("DEVELOPING" if len(closed)<30 else "LARGER SAMPLE"),
             "by_strategy":grouped_stats("strategy"),"by_side":grouped_stats("side")}
    return {"status":"READY" if closed else "NO_CLOSED_TRADES","trades":trades,"metrics":metrics,
            "method":"Next-bar-open fills; completed-candle-only signals; three equal partial exits at TP1/TP2/TP3. Remaining portions are stopped at the original SL. If SL and a new target are both touched in one candle, the trade is marked ambiguous.",
            "limitations":"Heuristic strategy, no spread/slippage model unless cost_bps is supplied, no guarantee of future results. Three equal partial exits are a simplified model; open and ambiguous trades are excluded from win-rate metrics."}
