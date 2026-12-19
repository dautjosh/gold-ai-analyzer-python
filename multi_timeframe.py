"""Mode-aware multi-timeframe confirmation with an M1 scalp trigger and no M5 dependency."""
from __future__ import annotations

import numpy as np
from analysis_engine import add_indicators

# M1 is used only as the precision trigger for scalping. Swing decisions ignore it.
INTERVALS = {
    "D1": "1day",
    "H4": "4h",
    "H1": "1h",
    "M30": "30min",
    "M15": "15min",
    "M1": "1min",
}


def read_timeframe(df, label=None):
    x = add_indicators(df)
    if len(x) < 5:
        return "NEUTRAL"
    last = x.iloc[-1]
    if label == "M1":
        # Suppress one-candle noise: require two completed closes on the same
        # side of EMA20, a matching short EMA slope, and a meaningful candle body.
        recent = x.iloc[-3:]
        atr = float(last.atr) if np.isfinite(last.atr) else 0.0
        if not atr or not np.isfinite(last.ema20):
            return "NEUTRAL"
        bull = (
            (recent.close > recent.ema20).all()
            and last.ema20 > x.ema20.iloc[-3]
            and last.close > last.open
            and abs(last.close - last.open) >= atr * 0.20
            and (last.high - last.low) <= atr * 2.2
        )
        bear = (
            (recent.close < recent.ema20).all()
            and last.ema20 < x.ema20.iloc[-3]
            and last.close < last.open
            and abs(last.close - last.open) >= atr * 0.20
            and (last.high - last.low) <= atr * 2.2
        )
        if bull:
            return "BULLISH"
        if bear:
            return "BEARISH"
        return "NEUTRAL"

    if last.ema50 > last.ema200 and last.close > last.ema20:
        return "BULLISH"
    if last.ema50 < last.ema200 and last.close < last.ema20:
        return "BEARISH"
    return "NEUTRAL"


def confirm_timeframes(scans: dict, decision: str, mode: str) -> tuple[bool, str, list[str]]:
    required = set(INTERVALS)
    if set(scans) != required:
        return False, "The complete timeframe scan is unavailable.", [
            "Refresh to obtain D1, H4, H1, M30, M15 and M1 readings."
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
        # M1 is a trigger only; higher-timeframe context filters its noise.
        ok = macro_aligned >= 1 and setup_aligned >= 1 and scans["M1"] == direction
        if ok:
            return True, "Scalp confirmation passed: higher-timeframe context, M15/M30 setup and filtered M1 trigger align.", []
        missing = []
        if macro_aligned < 1:
            missing.append("At least one of D1/H4/H1 must support the direction.")
        if setup_aligned < 1:
            missing.append("At least one of M30/M15 must support the direction.")
        if scans["M1"] != direction:
            missing.append(f"Filtered M1 trigger is {scans['M1']}; waiting for {direction}.")
        return False, "Scalp setup is developing; the filtered M1 trigger is not confirmed.", missing

    # Swing confirmation deliberately excludes M1 to avoid micro-timeframe noise.
    ok = macro_aligned >= 1 and setup_aligned >= 1 and macro_opposed < 2
    if ok:
        return True, "Swing confirmation passed: higher-timeframe context and M30/M15 setup align.", []
    missing = []
    if macro_aligned < 1:
        missing.append("Waiting for at least one aligned D1/H4/H1 timeframe.")
    if setup_aligned < 1:
        missing.append("Waiting for M30 or M15 to confirm the setup direction.")
    if macro_opposed >= 2:
        missing.append("Two or more higher timeframes oppose the proposed direction.")
    return False, "Swing setup is developing; confirmation is incomplete.", missing
