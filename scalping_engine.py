"""Evidence-led M1 scalping research. Scores rank observed evidence; they are not probabilities."""
from __future__ import annotations

import pandas as pd


def evaluate_scalp(frames: dict, analyses: dict) -> dict:
    """Return a local M1 candidate without requiring every timeframe to agree.

    M15 is context, M5 is setup context, and M1 supplies the trigger.
    Only completed candles supplied by the caller are evaluated.
    """
    missing = [tf for tf in ("M15", "M5", "M1") if tf not in frames or frames[tf] is None or len(frames[tf]) < 25]
    if missing:
        return {"status": "UNAVAILABLE", "side": "WAIT",
                "reason": "Insufficient completed candles for: " + ", ".join(missing),
                "evidence": [], "warnings": []}

    m15, m5, m1 = (frames[tf].copy().reset_index(drop=True) for tf in ("M15", "M5", "M1"))
    for frame in (m15, m5, m1):
        for col in ("open", "high", "low", "close"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    if any(frame[["open", "high", "low", "close"]].tail(3).isna().any().any() for frame in (m15, m5, m1)):
        return {"status": "UNAVAILABLE", "side": "WAIT",
                "reason": "Recent OHLC data is incomplete; no entry estimate produced.",
                "evidence": [], "warnings": []}

    last, prev = m1.iloc[-1], m1.iloc[-2]
    price = float(last.close)
    if "atr" in m1 and pd.notna(m1["atr"].iloc[-1]):
        atr = float(m1["atr"].iloc[-1])
    else:
        # True-range fallback includes gaps from the previous close; plain
        # high-low understates volatility after fast XAU moves.
        previous_close = m1["close"].shift(1)
        true_range = pd.concat([
            m1["high"] - m1["low"],
            (m1["high"] - previous_close).abs(),
            (m1["low"] - previous_close).abs(),
        ], axis=1).max(axis=1)
        atr = float(true_range.tail(14).mean())
    if not atr or atr <= 0:
        return {"status": "UNAVAILABLE", "side": "WAIT", "reason": "M1 volatility cannot be measured.", "evidence": [], "warnings": []}

    # A modest, explicit trigger: completed candle closes through the prior
    # candle's extreme, or shows a directional rejection of that extreme.
    bullish_break = float(last.close) > float(prev.high) and float(last.close) > float(last.open)
    bearish_break = float(last.close) < float(prev.low) and float(last.close) < float(last.open)
    bullish_reject = float(last.low) < float(prev.low) and float(last.close) > float(last.open) and float(last.close) >= (float(last.low)+float(last.high))*0.65
    bearish_reject = float(last.high) > float(prev.high) and float(last.close) < float(last.open) and float(last.close) <= (float(last.low)+float(last.high))*0.35
    side = "BUY" if bullish_break or bullish_reject else "SELL" if bearish_break or bearish_reject else "WAIT"
    if side == "WAIT":
        return {"status": "WATCH", "side": "WAIT",
                "reason": "No completed M1 break or rejection trigger yet. Keep monitoring; no speculative entry.",
                "evidence": [], "warnings": []}

    evidence = ["Completed M1 candle confirmed " + ("breakout" if (bullish_break or bearish_break) else "rejection") + "."]
    warnings = []
    m5_bias = str((analyses.get("M5") or {}).get("decision", "WAIT")).upper()
    m15_bias = str((analyses.get("M15") or {}).get("decision", "WAIT")).upper()
    for label, bias in (("M5", m5_bias), ("M15", m15_bias)):
        if bias == side:
            evidence.append(label + " research agrees with the M1 direction.")
        elif bias in ("BUY", "SELL"):
            warnings.append(label + " currently points " + bias + "; local M1 setup remains visible but is counter-context.")
        else:
            warnings.append(label + " context is neutral or unavailable; no agreement is assumed.")

    # Tight reference zone around the completed trigger candle's body.
    body_low = min(float(last.open), float(last.close))
    body_high = max(float(last.open), float(last.close))
    pad = min(atr * 0.12, max((body_high-body_low) * 0.15, atr * 0.03))
    entry_low, entry_high = body_low-pad, body_high+pad
    if entry_high-entry_low > atr*0.45:
        mid = (entry_low+entry_high)/2
        entry_low, entry_high = mid-atr*0.225, mid+atr*0.225
    # Structure-based invalidation from recent M1 swing, with a small ATR buffer.
    recent = m1.tail(8)
    stop = float(recent.low.min())-atr*0.12 if side == "BUY" else float(recent.high.max())+atr*0.12
    risk = abs(((entry_low+entry_high)/2)-stop)
    if risk <= 0 or risk > atr*2.0:
        return {"status": "WATCH", "side": side,
                "reason": "M1 trigger exists, but its structural stop is too wide for a clean scalp.",
                "evidence": evidence, "warnings": warnings}

    return {
        "status": "CANDIDATE", "side": side,
        "reason": "A local M1 trigger is present. This is a research candidate, not automatic trade permission.",
        "entry_low": round(entry_low, 3), "entry_high": round(entry_high, 3),
        "stop_loss": round(stop, 3), "reference_price": round(price, 3),
        "atr": round(atr, 4), "risk_distance": round(risk, 4),
        "evidence": evidence, "warnings": warnings,
        "trigger": "M1_BREAK" if (bullish_break or bearish_break) else "M1_REJECTION",
        "score_note": "Evidence classification only; not a win probability. Forward testing required."
    }
