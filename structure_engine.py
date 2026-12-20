"""Python port of the application's Smart Money Concepts research layer."""
from __future__ import annotations
import pandas as pd


def analyze_structure(df: pd.DataFrame, atr: float) -> dict:
    if len(df) < 50 or atr <= 0:
        return {"status":"INSUFFICIENT_DATA","trend":"UNKNOWN","structure":[],"fair_value_gaps":[],"order_blocks":[],"liquidity_sweeps":[]}
    x=df.reset_index(drop=True); radius=3; highs=[]; lows=[]
    for i in range(radius,len(x)-radius):
        w=x.iloc[i-radius:i+radius+1]; c=x.iloc[i]
        if c.high >= w.high.max() and (w.high == c.high).sum()==1: highs.append((i,float(c.high)))
        if c.low <= w.low.min() and (w.low == c.low).sum()==1: lows.append((i,float(c.low)))
    events=[]; last_high=None; last_low=None; trend="RANGING"
    previous_close=None
    for i in range(radius,len(x)):
        known_high=[p for p in highs if p[0]+radius < i]
        known_low=[p for p in lows if p[0]+radius < i]
        if known_high: last_high=known_high[-1]
        if known_low: last_low=known_low[-1]
        c=x.iloc[i]
        # A structure break is recorded only on the candle that crosses a
        # confirmed swing level, not on every later candle that remains beyond it.
        if last_high and previous_close is not None and previous_close <= last_high[1]+atr*.05 and c.close > last_high[1]+atr*.05:
            kind="BOS" if trend in ("BULLISH","RANGING") else "CHoCH"; trend="BULLISH"
            events.append({"type":kind,"direction":"BULLISH","price":last_high[1],"time":str(c.datetime)})
        elif last_low and previous_close is not None and previous_close >= last_low[1]-atr*.05 and c.close < last_low[1]-atr*.05:
            kind="BOS" if trend in ("BEARISH","RANGING") else "CHoCH"; trend="BEARISH"
            events.append({"type":kind,"direction":"BEARISH","price":last_low[1],"time":str(c.datetime)})
        previous_close=float(c.close)
    if len(x)>=30:
        net=float(x.close.iloc[-1]-x.close.iloc[-21]); span=float(x.high.iloc[-20:].max()-x.low.iloc[-20:].min())
        if span>0 and abs(net)<span*.18: trend="RANGING"
    gaps=[]
    for i in range(2,len(x)):
        a=x.iloc[i-2]; c=x.iloc[i]
        if c.low-a.high >= atr*.15: gaps.append({"direction":"BULLISH","top":float(c.low),"bottom":float(a.high),"time":str(c.datetime),"mitigated":bool((x.low.iloc[i+1:]<=c.low).any())})
        elif a.low-c.high >= atr*.15: gaps.append({"direction":"BEARISH","top":float(a.low),"bottom":float(c.high),"time":str(c.datetime),"mitigated":bool((x.high.iloc[i+1:]>=c.high).any())})
    sweeps=[]
    for i in range(radius+1,len(x)):
        c=x.iloc[i]; prior=x.iloc[max(0,i-20):i]
        if len(prior)<5: continue
        ph=float(prior.high.max()); pl=float(prior.low.min())
        if c.high>ph+atr*.02 and c.high-ph<=atr*.5 and c.close<ph: sweeps.append({"direction":"BEARISH","level":ph,"time":str(c.datetime),"wick":float(c.high)})
        if c.low<pl-atr*.02 and pl-c.low<=atr*.5 and c.close>pl: sweeps.append({"direction":"BULLISH","level":pl,"time":str(c.datetime),"wick":float(c.low)})
    blocks=[]
    for event in events[-12:]:
        idx=x.index[x.datetime.astype(str)==event["time"]]
        if len(idx)==0: continue
        i=int(idx[-1]); start=max(0,i-10); candidates=x.iloc[start:i]
        opposite=candidates[candidates.close<candidates.open] if event["direction"]=="BULLISH" else candidates[candidates.close>candidates.open]
        if not opposite.empty:
            b=opposite.iloc[-1]; blocks.append({"direction":event["direction"],"high":float(b.high),"low":float(b.low),"time":str(b.datetime),
                           "mitigated":bool((x.low.iloc[i+1:] <= b.high).any()) if event["direction"]=="BULLISH"
                           else bool((x.high.iloc[i+1:] >= b.low).any())})
    return {"status":"READY","trend":trend,"structure":events[-20:],"fair_value_gaps":gaps[-20:],"order_blocks":blocks[-12:],"liquidity_sweeps":sweeps[-20:],"swing_highs":[p[1] for p in highs[-10:]],"swing_lows":[p[1] for p in lows[-10:]]}
