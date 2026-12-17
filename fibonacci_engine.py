"""Confirmed-swing Fibonacci context; levels are not standalone signals."""
from __future__ import annotations
import pandas as pd


def analyze_fibonacci(df: pd.DataFrame, atr: float) -> dict:
    unavailable={"status":"INSUFFICIENT_DATA","direction":"UNKNOWN","retracement_status":"UNAVAILABLE","levels":[],"message":"Insufficient confirmed swing data."}
    if len(df)<40 or atr<=0: return unavailable
    x=df.tail(120).reset_index(drop=True); pivots=[]; radius=3
    for i in range(radius,len(x)-radius):
        c=x.iloc[i]; left=x.iloc[i-radius:i]; right=x.iloc[i+1:i+radius+1]
        is_hi=(c.high>left.high.max() and c.high>=right.high.max())
        is_lo=(c.low<left.low.min() and c.low<=right.low.min())
        if is_hi != is_lo: pivots.append((i,float(c.high if is_hi else c.low),"HIGH" if is_hi else "LOW"))
    pair=None
    for j in range(len(pivots)-1,0,-1):
        old,new=pivots[j-1],pivots[j]
        if old[2]!=new[2] and abs(new[1]-old[1])>=atr*1.5: pair=(old,new); break
    if not pair: return {**unavailable,"message":"No recent alternating swing pair large enough relative to ATR."}
    a,b=pair; low=min(a[1],b[1]); high=max(a[1],b[1]); direction="BULLISH" if b[2]=="HIGH" else "BEARISH"
    ratios=[(.382,"38.2%"),(.5,"50.0%"),(.618,"61.8%"),(.786,"78.6%")]
    levels=[{"ratio":r,"label":label,"price":high-(high-low)*r if direction=="BULLISH" else low+(high-low)*r} for r,label in ratios]
    price=float(x.close.iloc[-1]); depth=max(0,min(1,(high-price)/(high-low) if direction=="BULLISH" else (price-low)/(high-low)))
    state="INVALIDATED" if (direction=="BULLISH" and price<low) or (direction=="BEARISH" and price>high) else "EXTENDED" if (direction=="BULLISH" and price>high) or (direction=="BEARISH" and price<low) else "IMPULSE_ACTIVE" if depth<.1 else "RETRACING"
    nearest=min(levels,key=lambda z:abs(z["price"]-price))
    return {"status":"READY","direction":direction,"retracement_status":state,"retracement_depth":depth,"swing_low":low,"swing_high":high,"current_price":price,"levels":levels,"nearest_level":nearest,"distance_to_nearest":abs(nearest["price"]-price),"message":"Confirmed swing retracement context; not a standalone entry signal."}
