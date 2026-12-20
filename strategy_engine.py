"""Adaptive heuristic strategy ranking ported from the TypeScript application."""
from __future__ import annotations
import statistics
import pandas as pd
from analysis_engine import detect_patterns


def select_strategy(df, atr: float, smc: dict, fib: dict) -> dict:
    patterns=detect_patterns(df); last=df.iloc[-1]; candidates=[]
    zones=[z for z in smc.get("order_blocks",[])+smc.get("fair_value_gaps",[]) if not z.get("mitigated")]
    near=any((z.get("low",z.get("bottom",0))-atr*.35)<=last.close<=(z.get("high",z.get("top",0))+atr*.35) for z in zones)
    event=smc.get("structure",[])[-1] if smc.get("structure") else None
    if event and near and event["direction"]==smc.get("trend"): candidates.append(("TREND_PULLBACK",65,["Recent structure break agrees with trend","Price is near an active zone"]))
    sweep=smc.get("liquidity_sweeps",[])[-1] if smc.get("liquidity_sweeps") else None
    if sweep and any(p["direction"]==sweep["direction"] for p in patterns): candidates.append(("LIQUIDITY_SWEEP_REVERSAL",75,["Recent liquidity sweep has same-direction candle confirmation"]))
    if any(p["name"]=="Completed range breakout" for p in patterns): candidates.append(("BREAKOUT_RETEST",55,["Completed candle broke recent range; retest preferred"]))
    if smc.get("trend")=="RANGING" and near: candidates.append(("RANGE_BOUNDARY_REVERSAL",60,["Ranging structure interacting with an active zone"]))
    if len(df)>=22:
        typical=statistics.median((df.high-df.low).iloc[-21:-1])
        if typical>0 and last.high-last.low>=typical*2.2 and any("breakout" in p["name"].lower() for p in patterns): candidates.append(("VOLATILITY_EXPANSION",50,["Range expansion with completed breakout; avoid chasing"]))
    if fib.get("status")=="READY" and fib.get("retracement_status")=="RETRACING" and fib.get("distance_to_nearest",float("inf"))<=atr*.4 and near:
        candidates.append(("TREND_PULLBACK",70,["Fibonacci retracement overlaps an active zone"]))
    candidates.sort(key=lambda x:x[1],reverse=True)
    return {"selected":candidates[0][0] if candidates else "WAIT_FOR_CONFIRMATION","candidates":[{"name":n,"score":s,"reasons":r} for n,s,r in candidates[:5]],"patterns":patterns,"explanation":candidates[0][0].replace("_"," ")+" is the strongest heuristic candidate; backtesting is still required." if candidates else "No strategy has enough observable evidence. Wait for confirmation."}
