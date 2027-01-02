"""Conservative local research orchestration for the Python edition."""
from __future__ import annotations
import math
import pandas as pd
from analysis_engine import add_indicators
from structure_engine import analyze_structure
from fibonacci_engine import analyze_fibonacci
from strategy_engine import select_strategy
from multi_timeframe import read_timeframe


def _candidate_direction(name: str, ema_bias: str, fib: dict, smc: dict, patterns: list[dict]) -> str:
    """Return the direction a named strategy actually represents on this candle set."""
    if name == "TREND_PULLBACK":
        if ema_bias in ("BULLISH", "BEARISH"):
            return ema_bias
        if fib.get("status") == "READY" and fib.get("direction") in ("BULLISH", "BEARISH"):
            return fib["direction"]
        return "NEUTRAL"
    if name == "LIQUIDITY_SWEEP_REVERSAL":
        sweep = smc.get("liquidity_sweeps", [])[-1] if smc.get("liquidity_sweeps") else None
        if sweep and any(p.get("direction") == sweep.get("direction") for p in patterns):
            return sweep["direction"]
        return "NEUTRAL"
    if name in ("BREAKOUT_RETEST", "VOLATILITY_EXPANSION"):
        breakout = [p for p in patterns if p.get("name") in ("Completed range breakout", "Completed range breakdown")]
        return breakout[-1].get("direction", "NEUTRAL") if breakout else "NEUTRAL"
    if name == "RANGE_BOUNDARY_REVERSAL":
        sweep = smc.get("liquidity_sweeps", [])[-1] if smc.get("liquidity_sweeps") else None
        if sweep and any(p.get("direction") == sweep.get("direction") for p in patterns):
            return sweep["direction"]
        return "NEUTRAL"
    return "NEUTRAL"



def _select_entry_zone(x, atr: float, direction: str, current: float, smc: dict, fib: dict) -> dict | None:
    """Select a nearby directional pullback zone from completed-candle evidence."""
    ema20 = float(x.iloc[-1].ema20)
    candidates = []

    def add_zone(low, high, basis, structural=False, padding=0.0):
        try:
            low, high = float(low) - padding, float(high) + padding
        except (TypeError, ValueError):
            return
        if not (math.isfinite(low) and math.isfinite(high)) or low <= 0 or high <= low:
            return
        if high - low > atr * 0.9:
            return
        midpoint = (low + high) / 2.0
        if direction == "BUY" and midpoint > current + atr * 0.15:
            return
        if direction == "SELL" and midpoint < current - atr * 0.15:
            return
        distance = max(0.0, current - high) if direction == "BUY" else max(0.0, low - current)
        if distance > atr * 1.5:
            return
        ema_distance = abs(midpoint - ema20)
        score = distance / atr + 0.35 * ema_distance / atr - (0.12 if structural else 0.0)
        candidates.append({
            "low": low, "high": high, "basis": basis,
            "distance_atr": round(distance / atr, 3), "score": score,
        })

    # EMA20 is the baseline pullback reference, not an automatic market entry.
    add_zone(ema20 - atr * 0.12, ema20 + atr * 0.12, "EMA20 pullback")

    for zone in smc.get("order_blocks", []):
        if zone.get("direction") == ("BULLISH" if direction == "BUY" else "BEARISH") and not zone.get("mitigated"):
            add_zone(zone.get("low"), zone.get("high"), "Unmitigated order block", True, atr * 0.035)

    for zone in smc.get("fair_value_gaps", []):
        if zone.get("direction") == ("BULLISH" if direction == "BUY" else "BEARISH") and not zone.get("mitigated"):
            add_zone(zone.get("bottom"), zone.get("top"), "Unmitigated fair-value gap", True, atr * 0.035)

    if fib.get("status") == "READY" and fib.get("direction") == ("BULLISH" if direction == "BUY" else "BEARISH"):
        for level in fib.get("levels", []):
            if level.get("ratio") in (0.5, 0.618):
                price = level.get("price")
                add_zone(price - atr * 0.07, price + atr * 0.07,
                         "Fibonacci " + str(level.get("label", level.get("ratio"))), True)

    if not candidates:
        return None
    chosen = min(candidates, key=lambda item: item["score"])
    return {
        "low": round(chosen["low"], 2),
        "high": round(chosen["high"], 2),
        "basis": chosen["basis"],
        "distance_atr": chosen["distance_atr"],
    }


def build_research(df, timeframe_scans: dict | None = None, mode: str = "SCALP", timeframe_label: str | None = None) -> dict:
    quality = dict(getattr(df, "attrs", {}).get("quality") or {})
    x=add_indicators(df)
    last=x.iloc[-1]
    atr=float(last.atr) if pd.notna(last.atr) else None
    indicator_snapshot={
        "last_price":float(last.close),
        "rsi":float(last.rsi) if pd.notna(last.rsi) else None,
        "atr":atr,
        "ema20":float(last.ema20) if pd.notna(last.ema20) else None,
        "ema50":float(last.ema50) if pd.notna(last.ema50) else None,
        "ema200":float(last.ema200) if pd.notna(last.ema200) else None,
    }
    if quality and not quality.get("trade_eligible", False):
        reason = ("Gold market is closed. The last completed candle is shown for context; new trade levels are withheld."
                  if quality.get("market_closed") else
                  "Market data is not eligible for a fresh trade: " + "; ".join(quality.get("issues", []) + quality.get("warnings", [])))
        return {**indicator_snapshot,"decision":"WAIT","reason":reason,
                "strategy":"WAIT_FOR_CONFIRMATION","data_quality":quality,"source":"DATA_QUALITY_GUARD"}
    if atr is None or not math.isfinite(atr) or atr<=0:
        return {"decision":"WAIT","reason":"ATR is unavailable or invalid; no levels can be calculated.","strategy":"WAIT_FOR_CONFIRMATION","data_quality":quality,"source":"RULE_BASED_FALLBACK"}
    base_indicators={"rsi":float(last.rsi),"atr":atr,"last_price":float(last.close),"data_quality":quality or {"status":"NOT_ATTACHED","trade_eligible":None}}
    smc=analyze_structure(x,atr); fib=analyze_fibonacci(x,atr); selection=select_strategy(x,atr,smc,fib)
    if selection["selected"]=="WAIT_FOR_CONFIRMATION":
        # Graded-evidence fallback: a clear EMA stack plus price on the same
        # side of EMA20 is enough to publish an EARLY setup, not a confirmed trade.
        ctx = selection.get("market_context", {})
        bias = ctx.get("ema_trend_bias", "NEUTRAL")
        if bias == "NEUTRAL" and pd.notna(last.ema20) and pd.notna(last.ema50) and pd.notna(last.ema200):
            if last.ema50 > last.ema200 and last.close > last.ema20:
                bias = "BULLISH"
            elif last.ema50 < last.ema200 and last.close < last.ema20:
                bias = "BEARISH"
        if bias == "NEUTRAL":
            return {**base_indicators,"decision":"WAIT","reason":selection["explanation"],"strategy":selection["selected"],"signal_tier":"WAIT","patterns":selection["patterns"],"strategy_candidates":selection["candidates"],"market_context":ctx,"smc":smc,"fibonacci":fib,"source":"RULE_BASED_FALLBACK"}
        selection = {**selection, "selected": "TREND_PULLBACK",
                     "candidates": [{"name":"TREND_PULLBACK","score":45,
                                     "reasons":["EMA trend context supports an early directional setup; pullback/trigger is not yet confirmed."]}]}
    patterns=selection["patterns"]
    sweep=smc["liquidity_sweeps"][-1] if smc["liquidity_sweeps"] else None
    bull_pattern=any(p["direction"]=="BULLISH" for p in patterns)
    bear_pattern=any(p["direction"]=="BEARISH" for p in patterns)
    bull_sweep=bool(sweep and sweep["direction"]=="BULLISH")
    bear_sweep=bool(sweep and sweep["direction"]=="BEARISH")
    ema_bias=(selection.get("market_context") or {}).get("ema_trend_bias","NEUTRAL")
    if ema_bias not in ("BULLISH", "BEARISH") and smc.get("trend") in ("BULLISH", "BEARISH"):
        # Strategy selectors may omit optional context in test/custom adapters;
        # the independently computed structure trend remains valid local evidence.
        ema_bias = smc["trend"]
    trend_candidate=any(c["name"]=="TREND_PULLBACK" for c in selection["candidates"])
    bull_trend=trend_candidate and (smc["trend"]=="BULLISH" or ema_bias=="BULLISH")
    bear_trend=trend_candidate and (smc["trend"]=="BEARISH" or ema_bias=="BEARISH")
    bull_momentum=(ema_bias=="BULLISH" and float(last.close)>float(x.iloc[-2].close)
                   and float(last.close)>float(last.open) and float(last.rsi)>=52)
    bear_momentum=(ema_bias=="BEARISH" and float(last.close)<float(x.iloc[-2].close)
                   and float(last.close)<float(last.open) and float(last.rsi)<=48)
    bull_fib=fib["status"]=="READY" and fib["direction"]=="BULLISH" and fib["retracement_status"]=="RETRACING"
    bear_fib=fib["status"]=="READY" and fib["direction"]=="BEARISH" and fib["retracement_status"]=="RETRACING"
    bull_score=int(bull_pattern)+2*int(bull_sweep)+int(bull_trend)+int(bull_fib)+int(bull_momentum)
    bear_score=int(bear_pattern)+2*int(bear_sweep)+int(bear_trend)+int(bear_fib)+int(bear_momentum)
    decision="BUY" if bull_score>=2 and bull_score>bear_score else "SELL" if bear_score>=2 and bear_score>bull_score else "WAIT"
    # A directional score is not enough: the published strategy must independently
    # describe the same side. This is applied identically to every timeframe.
    selected_strategy = "WAIT_FOR_CONFIRMATION"
    if decision in ("BUY", "SELL"):
        wanted_side = "BULLISH" if decision == "BUY" else "BEARISH"
        matching = [candidate for candidate in selection["candidates"]
                    if _candidate_direction(candidate["name"], ema_bias, fib, smc, patterns) == wanted_side]
        if matching:
            selected_strategy = matching[0]["name"]
        elif selection.get("selected") == "TREND_PULLBACK" and ema_bias == wanted_side:
            selected_strategy = "TREND_PULLBACK"
    base={**base_indicators,"decision":decision,"strategy":selected_strategy,"strategy_candidate":selection["selected"],"patterns":patterns,"strategy_candidates":selection["candidates"],"market_context":selection.get("market_context",{}),"smc":smc,"fibonacci":fib,"source":"RULE_BASED_FALLBACK"}
    if decision=="WAIT":
        return {**base,"signal_tier":"WAIT","reason":"Directional evidence is mixed. Watch for price action to resolve the conflict."}
    # M1 and M5 must pass their own completed-candle continuation or
    # EMA20 pullback-reclaim trigger. This is a local rule, not MTF permission.
    local_label = timeframe_label or "Selected timeframe"
    wanted = "BULLISH" if decision == "BUY" else "BEARISH"
    local_trigger = read_timeframe(df, timeframe_label) if timeframe_label in ("M1", "M5") else None
    early_setup = bool(timeframe_label in ("M1", "M5") and local_trigger != wanted)
    # Other timeframe readings are optional confluence only; they never veto
    # an otherwise valid local setup or become a mandatory data dependency.
    timeframe_scans = timeframe_scans or {}
    other_scans = {name: value for name, value in timeframe_scans.items() if name != timeframe_label}
    aligned = [name for name, value in other_scans.items() if value == wanted]
    opposed = [name for name, value in other_scans.items()
               if value == ("BEARISH" if decision == "BUY" else "BULLISH")]
    confluence_note = (
        f"{local_label} setup stands independently. "
        f"Optional confluence: {len(aligned)} aligned / {len(opposed)} opposing timeframe readings."
    )
    direction=1 if decision=="BUY" else -1
    current=float(last.close)
    # Select an actual pullback area; never move the entry to current price just because price has run away.
    recent=x.iloc[-13:-1] if len(x) >= 14 else x.iloc[:-1]
    if recent.empty:
        return {**base,"decision":"WAIT","reason":"Insufficient completed candles to identify a structural stop."}
    swing_low=float(recent.low.min())
    swing_high=float(recent.high.max())
    entry_zone = _select_entry_zone(x, atr, decision, current, smc, fib)
    if entry_zone is None:
        return {**base,"decision":"WAIT","signal_tier":"WAIT",
                "reason":"Price is not near a valid directional pullback zone. Keep the local direction visible, but wait for price to return to EMA20, an active structure zone or a Fibonacci retracement."}
    entry_low=float(entry_zone["low"])
    entry_high=float(entry_zone["high"])
    mid=(entry_low+entry_high)/2.0
    supporting=[]
    wanted="BULLISH" if decision=="BUY" else "BEARISH"
    supporting.extend(p["name"] for p in patterns if p["direction"]==wanted)
    if (decision=="BUY" and bull_sweep) or (decision=="SELL" and bear_sweep): supporting.append("Liquidity sweep")
    if (decision=="BUY" and bull_trend) or (decision=="SELL" and bear_trend): supporting.append("EMA trend and pullback context")
    if (decision=="BUY" and bull_momentum) or (decision=="SELL" and bear_momentum): supporting.append("Completed-candle directional momentum")
    if (decision=="BUY" and bull_fib) or (decision=="SELL" and bear_fib): supporting.append("Fibonacci retracement context")
    supporting.append("Independent completed-candle setup")
    if not supporting:
        supporting.append("EMA trend context")
    entry_low=round(entry_low,2); entry_high=round(entry_high,2)
    stop_raw=(min(swing_low, entry_low)-atr*.15) if decision=="BUY" else (max(swing_high, entry_high)+atr*.15)
    stop_loss=round(stop_raw,2)
    risk=abs(mid-stop_loss)
    if risk <= 0 or risk > atr*3.0:
        return {**base,"decision":"WAIT","reason":"The nearest structural invalidation level creates an unsuitable stop distance; no trade levels are published."}
    targets=[round(mid+direction*risk*m,2) for m in (1.5,2.0,3.0)]
    geometry_ok = entry_low < entry_high and ((decision=="BUY" and stop_loss < entry_low and targets[0] > entry_high) or (decision=="SELL" and stop_loss > entry_high and targets[0] < entry_low))
    if not geometry_ok:
        return {**base,"decision":"WAIT","reason":"Calculated trade levels failed directional risk-geometry validation; no levels are published."}
    signal_tier = "EARLY" if early_setup or len(supporting) < 2 else "CONFIRMED"
    if early_setup:
        supporting.append(f"{timeframe_label} trigger not yet aligned ({local_trigger}); setup is provisional.")
    return {**base,"signal_tier":signal_tier,"confidence":min(70,30+7*len(supporting)),"entry_low":entry_low,"entry_high":entry_high,
        "stop_loss":stop_loss,"tp1":targets[0], "tp2":targets[1],"tp3":targets[2],
        "market_regime":smc["trend"],"timeframe_read":confluence_note,"confirmations":supporting,
        "timeframe_confluence":{"aligned":aligned,"opposed":opposed},
        "entry_basis":entry_zone["basis"],"entry_distance_atr":entry_zone["distance_atr"],
        "reason":f"{entry_zone['basis']} entry area with a recent-swing structural stop. Levels use SiftingIO candles; they are indicative, not broker Bid/Ask quotes or executable orders.",
        "missing_confirmations":[],"risk_note":"Evidence confidence is not probability of profit. Not independently backtested. No orders are placed."}
