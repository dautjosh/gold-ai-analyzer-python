"""Deterministic, completed-candle market analysis. No order execution."""
from __future__ import annotations

import numpy as np
import pandas as pd


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    x = df.copy()
    close, high, low = x.close, x.high, x.low
    x["ema20"] = close.ewm(span=20, adjust=False).mean()
    x["ema50"] = close.ewm(span=50, adjust=False).mean()
    x["ema200"] = close.ewm(span=200, adjust=False).mean()
    delta = close.diff()
    gain, loss = delta.clip(lower=0), -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - 100 / (1 + rs)
    rsi = rsi.mask((avg_loss == 0) & (avg_gain > 0), 100)
    rsi = rsi.mask((avg_loss == 0) & (avg_gain == 0), 50)
    x["rsi"] = rsi.fillna(50)
    previous = close.shift(1)
    tr = pd.concat([(high-low), (high-previous).abs(), (low-previous).abs()], axis=1).max(axis=1)
    x["atr"] = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    return x


def detect_patterns(df: pd.DataFrame) -> list[dict]:
    if len(df) < 5:
        return []
    a, b = df.iloc[-2], df.iloc[-1]
    patterns = []
    body = abs(b.close - b.open)
    candle_range = max(float(b.high - b.low), 1e-9)
    upper = b.high - max(b.open, b.close)
    lower = min(b.open, b.close) - b.low
    if b.close > b.open and a.close < a.open and b.close >= a.open and b.open <= a.close:
        patterns.append({"name": "Bullish engulfing", "direction": "BULLISH", "strength": "Moderate"})
    if b.close < b.open and a.close > a.open and b.open >= a.close and b.close <= a.open:
        patterns.append({"name": "Bearish engulfing", "direction": "BEARISH", "strength": "Moderate"})
    if lower > body * 2 and upper < body and b.close > b.open:
        patterns.append({"name": "Bullish rejection pin bar", "direction": "BULLISH", "strength": "Low"})
    if upper > body * 2 and lower < body and b.close < b.open:
        patterns.append({"name": "Bearish rejection pin bar", "direction": "BEARISH", "strength": "Low"})
    recent = df.iloc[-25:-1]
    if len(recent) >= 10:
        if b.close > recent.high.max():
            patterns.append({"name": "Completed range breakout", "direction": "BULLISH", "strength": "Moderate"})
        elif b.close < recent.low.min():
            patterns.append({"name": "Completed range breakdown", "direction": "BEARISH", "strength": "Moderate"})
    q = df.iloc[-60:-3].reset_index(drop=True)
    if len(q) >= 10 and "atr" in df.columns and pd.notna(df.iloc[-1].atr):
        atr = float(df.iloc[-1].atr)
        troughs = [(i,float(q.low.iloc[i])) for i in range(1,len(q)-1) if q.low.iloc[i] <= q.low.iloc[i-1] and q.low.iloc[i] <= q.low.iloc[i+1]]
        peaks = [(i,float(q.high.iloc[i])) for i in range(1,len(q)-1) if q.high.iloc[i] >= q.high.iloc[i-1] and q.high.iloc[i] >= q.high.iloc[i+1]]
        if len(troughs)>=2:
            p1,p2=troughs[-2:]
            if p2[0]-p1[0]>=3 and abs(p1[1]-p2[1])<=atr*.25:
                neckline=float(q.high.iloc[p1[0]:p2[0]+1].max())
                if b.close>neckline+atr*.05:
                    patterns.append({"name":"Confirmed double bottom","direction":"BULLISH","strength":"Moderate"})
        if len(peaks)>=2:
            p1,p2=peaks[-2:]
            if p2[0]-p1[0]>=3 and abs(p1[1]-p2[1])<=atr*.25:
                neckline=float(q.low.iloc[p1[0]:p2[0]+1].min())
                if b.close<neckline-atr*.05:
                    patterns.append({"name":"Confirmed double top","direction":"BEARISH","strength":"Moderate"})
    return patterns


def analyze(df: pd.DataFrame, mode: str = "SCALP") -> dict:
    x = add_indicators(df)
    last = x.iloc[-1]
    if pd.isna(last.atr) or last.atr <= 0:
        return {"decision": "WAIT", "reason": "ATR is not available from the completed candle history.", "patterns": []}
    patterns = detect_patterns(x)
    bull_pattern = any(p["direction"] == "BULLISH" for p in patterns)
    bear_pattern = any(p["direction"] == "BEARISH" for p in patterns)
    trend = "BULLISH" if last.ema50 > last.ema200 else "BEARISH" if last.ema50 < last.ema200 else "NEUTRAL"
    bull = int(trend == "BULLISH") + int(last.close > last.ema20) + int(bull_pattern)
    bear = int(trend == "BEARISH") + int(last.close < last.ema20) + int(bear_pattern)
    decision = "BUY" if bull >= 2 and bull > bear else "SELL" if bear >= 2 and bear > bull else "WAIT"
    if decision == "WAIT":
        return {"decision": decision, "trend": trend, "rsi": float(last.rsi), "atr": float(last.atr),
                "reason": "Directional evidence is mixed. Wait for a completed-candle confirmation.",
                "patterns": patterns, "last_price": float(last.close), "mode": mode}
    direction = 1 if decision == "BUY" else -1
    atr = float(last.atr)
    entry = float(last.close)
    risk = 1.5 * atr
    stop = entry - direction * risk
    return {
        "decision": decision, "trend": trend, "rsi": float(last.rsi), "atr": atr,
        "last_price": entry, "entry_low": entry - 0.08*atr, "entry_high": entry + 0.08*atr,
        "stop_loss": stop, "tp1": entry + direction*risk*1.5,
        "tp2": entry + direction*risk*2.25, "tp3": entry + direction*risk*3,
        "confidence": min(65, 35 + 7*(bull if decision == "BUY" else bear)),
        "reason": "Rule-based analysis of completed candles. Entry is a projected zone, not an executable quote.",
        "patterns": patterns, "mode": mode,
    }
