"""Adaptive multi-timeframe confirmation with a filtered M1 trigger.

M1 is a timing signal for scalping only. Swing analysis deliberately ignores it.
All readings use completed candles.
"""
from __future__ import annotations

import numpy as np
from analysis_engine import add_indicators

INTERVALS = {
    "W1": "1week",
    "D1": "1day",
    "H4": "4h",
    "H1": "1h",
    "M30": "30min",
    "M15": "15min",
    "M5": "5min",
    "M1": "1min",
}


def read_timeframe(df, label=None):
    x = add_indicators(df)
    if len(x) < 5:
        return "NEUTRAL"
    last = x.iloc[-1]

    if label in ("M1", "M5"):
        # M1 and internally-derived M5 share the same completed-candle rules.
        # Avoid the old three-consecutive-closes rule, which often confirmed
        # after the move. Accept either a clean continuation or a pullback
        # reclaim, while retaining ATR/body/range and EMA-slope noise filters.
        prev = x.iloc[-2]
        atr = float(last.atr) if np.isfinite(last.atr) else 0.0
        if not atr or not np.isfinite(last.ema20) or not np.isfinite(prev.ema20):
            return "NEUTRAL"

        body = abs(float(last.close) - float(last.open))
        candle_range = float(last.high) - float(last.low)
        valid_candle = body >= atr * 0.12 and 0 < candle_range <= atr * 2.5

        bull_slope = last.ema20 > x.ema20.iloc[-3]
        bear_slope = last.ema20 < x.ema20.iloc[-3]

        bull_continuation = (
            last.close > last.ema20
            and prev.close > prev.ema20
            and last.close >= prev.close
            and last.close > last.open
            and bull_slope
        )
        bear_continuation = (
            last.close < last.ema20
            and prev.close < prev.ema20
            and last.close <= prev.close
            and last.close < last.open
            and bear_slope
        )

        # A completed candle reclaims EMA20 after the previous candle tested
        # the average. This catches pullback entries without requiring a
        # three-candle run on one side of the average.
        bull_reclaim = (
            prev.low <= prev.ema20 + atr * 0.15
            and last.close > last.ema20
            and last.close > prev.close
            and last.close > last.open
            and bull_slope
        )
        bear_reclaim = (
            prev.high >= prev.ema20 - atr * 0.15
            and last.close < last.ema20
            and last.close < prev.close
            and last.close < last.open
            and bear_slope
        )

        if valid_candle and (bull_continuation or bull_reclaim):
            return "BULLISH"
        if valid_candle and (bear_continuation or bear_reclaim):
            return "BEARISH"
        return "NEUTRAL"

    if last.ema50 > last.ema200 and last.close > last.ema20:
        return "BULLISH"
    if last.ema50 < last.ema200 and last.close < last.ema20:
        return "BEARISH"
    return "NEUTRAL"


def confirm_timeframes(scans: dict, decision: str, mode: str) -> tuple[bool, str, list[str]]:
    # M1 is mandatory for scalping timing, but swing analysis deliberately
    # does not depend on it. A missing interval is reported, never fabricated.
    required = {"D1", "H4", "H1", "M30", "M15"}
    if mode == "SCALP":
        required.add("M1")
    missing_timeframes = sorted(required - set(scans))
    if missing_timeframes:
        return False, "Multi-timeframe confirmation is incomplete; no trade levels are issued.", [
            "Unavailable required timeframe(s): " + ", ".join(missing_timeframes) + "."
        ]
    if any(v not in ("BULLISH", "BEARISH", "NEUTRAL") for v in scans.values()):
        return False, "At least one timeframe has insufficient or invalid data.", [
            "Refresh the missing timeframe; no directional levels are issued."
        ]

    direction = "BULLISH" if decision == "BUY" else "BEARISH"
    opposite = "BEARISH" if direction == "BULLISH" else "BULLISH"
    macro = [scans[k] for k in ("D1", "H4", "H1")]
    setup = [scans[k] for k in ("M30", "M15")]
    macro_aligned = sum(v == direction for v in macro)
    setup_aligned = sum(v == direction for v in setup)
    macro_opposed = sum(v == opposite for v in macro)

    if mode == "SCALP":
        # One aligned macro reading plus one aligned setup reading is enough;
        # neutral readings are tolerated, but two opposing macro readings
        # block a counter-trend scalp. M1 remains the final timing trigger.
        macro_context = macro_aligned >= 1 and macro_opposed < 2
        setup_context = setup_aligned >= 1
        trigger = scans["M1"] == direction
        if macro_context and setup_context and trigger:
            return True, "Scalp confirmation passed: macro context, M15/M30 setup and M1 trigger align.", []

        missing = []
        if macro_aligned < 1:
            missing.append("Waiting for at least one of D1/H4/H1 to support the direction.")
        if macro_opposed >= 2:
            missing.append("Two higher timeframes oppose the setup; avoid forcing a counter-trend scalp.")
        if not setup_context:
            missing.append("Waiting for M15 or M30 setup context in the trade direction.")
        if not trigger:
            missing.append(f"Filtered M1 trigger is {scans['M1']}; waiting for {direction}.")
        return False, "Scalp setup is developing; the available context or M1 trigger is not yet aligned.", missing

    # Swing decisions use D1/H4 as the primary structure, H1 as supporting
    # context, and M15/M30 for setup timing. M1 is intentionally excluded.
    primary_aligned = sum(scans[k] == direction for k in ("D1", "H4"))
    setup_context = setup_aligned >= 1
    if primary_aligned >= 1 and setup_context and macro_opposed < 2:
        return True, "Swing confirmation passed: D1/H4 structure, H1 context and M15/M30 setup are sufficiently aligned.", []

    missing = []
    if primary_aligned < 1:
        missing.append("Waiting for D1 or H4 to support the swing direction.")
    if not setup_context:
        missing.append("Waiting for M15 or M30 to confirm the setup direction.")
    if macro_opposed >= 2:
        missing.append("Two or more higher timeframes oppose the proposed direction.")
    return False, "Swing setup is developing; higher-timeframe confirmation is incomplete.", missing
