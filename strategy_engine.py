"""Adaptive heuristic strategy ranking; scores are not probabilities."""
from __future__ import annotations
import statistics
import pandas as pd
from analysis_engine import detect_patterns


def select_strategy(df, atr: float, smc: dict, fib: dict) -> dict:
    patterns = detect_patterns(df)
    last = df.iloc[-1]
    candidates = []
    zones = [z for z in smc.get("order_blocks", []) + smc.get("fair_value_gaps", []) if not z.get("mitigated")]
    near_zone = any(
        (z.get("low", z.get("bottom", 0)) - atr * .35) <= last.close <=
        (z.get("high", z.get("top", 0)) + atr * .35) for z in zones
    )
    event = smc.get("structure", [])[-1] if smc.get("structure") else None
    if event and near_zone and event["direction"] == smc.get("trend"):
        candidates.append(("TREND_PULLBACK", 65, [
            "Recent confirmed structure break agrees with trend",
            "Price is near an active unmitigated zone"
        ]))

    # Practical fallback: a completed-candle pullback to EMA20/EMA50 in an
    # established EMA50/200 trend. This does not require an SMC structure break.
    ema_bias = "NEUTRAL"
    pullback_near_average = False
    rsi = float(last.rsi) if "rsi" in df and pd.notna(last.rsi) else None
    if all(name in df and pd.notna(last[name]) for name in ("ema20", "ema50", "ema200")):
        if last.ema50 > last.ema200 and last.close > last.ema20:
            ema_bias = "BULLISH"
            pullback_near_average = min(abs(float(last.close-last.ema20)), abs(float(last.close-last.ema50))) <= atr*.65 or last.low <= last.ema20 + atr*.20
        elif last.ema50 < last.ema200 and last.close < last.ema20:
            ema_bias = "BEARISH"
            pullback_near_average = min(abs(float(last.close-last.ema20)), abs(float(last.close-last.ema50))) <= atr*.65 or last.high >= last.ema20 - atr*.20
    if pullback_near_average and rsi is not None:
        if ema_bias == "BULLISH" and 50 <= rsi <= 70:
            candidates.append(("TREND_PULLBACK", 62, [
                "EMA50 is above EMA200 and price is above EMA20",
                "Completed candle is near the EMA20/EMA50 pullback area",
                "RSI supports bullish momentum without an extreme reading"
            ]))
        elif ema_bias == "BEARISH" and 30 <= rsi <= 50:
            candidates.append(("TREND_PULLBACK", 62, [
                "EMA50 is below EMA200 and price is below EMA20",
                "Completed candle is near the EMA20/EMA50 pullback area",
                "RSI supports bearish momentum without an extreme reading"
            ]))

    sweep = smc.get("liquidity_sweeps", [])[-1] if smc.get("liquidity_sweeps") else None
    if sweep and any(p["direction"] == sweep["direction"] for p in patterns):
        candidates.append(("LIQUIDITY_SWEEP_REVERSAL", 75, [
            "Recent liquidity sweep has same-direction completed-candle confirmation"
        ]))
    if any(p["name"] in ("Completed range breakout", "Completed range breakdown") for p in patterns):
        candidates.append(("BREAKOUT_RETEST", 55, [
            "Completed candle closed beyond the recent range; retest is preferred"
        ]))
    if smc.get("trend") == "RANGING" and near_zone:
        candidates.append(("RANGE_BOUNDARY_REVERSAL", 60, [
            "Ranging structure is interacting with an active zone"
        ]))
    if len(df) >= 22:
        typical = statistics.median((df.high-df.low).iloc[-21:-1])
        if typical > 0 and last.high-last.low >= typical*2.2 and any("breakout" in p["name"].lower() for p in patterns):
            candidates.append(("VOLATILITY_EXPANSION", 50, [
                "Range expansion accompanies a completed breakout; avoid chasing"
            ]))

    if fib.get("status") == "READY" and fib.get("retracement_status") == "RETRACING" and fib.get("distance_to_nearest", float("inf")) <= atr*.4 and near_zone:
        candidates.append(("TREND_PULLBACK", 70, ["Fibonacci retracement overlaps an active zone"]))

    atr_series = df["atr"].dropna() if "atr" in df else pd.Series(dtype=float)
    median_atr = float(atr_series.iloc[-50:].median()) if len(atr_series) >= 10 else atr
    volatility_ratio = float(atr/median_atr) if median_atr > 0 else 1.0
    volatility = "EXPANDING" if volatility_ratio >= 1.35 else "CONTRACTING" if volatility_ratio <= .70 else "NORMAL"
    ema_slope = float(df.ema20.iloc[-1]-df.ema20.iloc[-6]) if "ema20" in df and len(df) >= 6 else 0.0
    slope_bias = "BULLISH" if ema_slope > atr*.08 else "BEARISH" if ema_slope < -atr*.08 else "FLAT"

    adjusted = []
    for name, score, reasons in candidates:
        delta = 0
        if smc.get("trend") == "RANGING":
            delta += 8 if name == "RANGE_BOUNDARY_REVERSAL" else -8 if name == "TREND_PULLBACK" and not pullback_near_average else 0
        if volatility == "EXPANDING" and name in ("VOLATILITY_EXPANSION", "BREAKOUT_RETEST"):
            delta += 8
        if volatility == "CONTRACTING" and name == "RANGE_BOUNDARY_REVERSAL":
            delta += 5
        if name == "TREND_PULLBACK" and (slope_bias == smc.get("trend") or slope_bias == ema_bias):
            delta += 4
        note = [f"Regime adjustment: {volatility.lower()} volatility / {slope_bias.lower()} EMA20 slope."] if delta else []
        adjusted.append((name, max(0, min(100, score+delta)), reasons+note))
    adjusted.sort(key=lambda item: item[1], reverse=True)
    context = {
        "volatility_regime": volatility,
        "atr_vs_50_bar_median": round(volatility_ratio, 3),
        "ema20_slope_bias": slope_bias,
        "ema_trend_bias": ema_bias,
        "pullback_near_average": bool(pullback_near_average),
        "trend_regime": smc.get("trend", "UNKNOWN"),
        "score_note": "Scores are heuristic ranking weights, not probabilities or expected returns."
    }
    return {
        "selected": adjusted[0][0] if adjusted else "WAIT_FOR_CONFIRMATION",
        "candidates": [{"name": name, "score": score, "reasons": reasons} for name, score, reasons in adjusted[:5]],
        "patterns": patterns,
        "market_context": context,
        "explanation": adjusted[0][0].replace("_", " ") + " is the strongest regime-adjusted heuristic candidate; out-of-sample testing is still required." if adjusted else "No strategy has enough observable evidence. Wait for confirmation."
    }
