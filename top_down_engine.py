"""Staged higher-to-lower timeframe research and trade permission."""
from __future__ import annotations

HIERARCHY = ("W1", "D1", "H4", "H1", "M30", "M15", "M5", "M1")
GROUPS = {
    "macro": ("W1", "D1"),
    "structure": ("H4", "H1"),
    "setup": ("M30", "M15"),
    "trigger": ("M5", "M1"),
}


def evaluate_top_down(scans: dict, frames: dict, analyses: dict, selected_label: str) -> dict:
    """Use higher timeframes for direction and lower timeframes for entry timing.

    Missing optional lower-timeframe data reduces the stage; it does not erase
    valid higher-timeframe context. Stale/closed data is already marked
    UNAVAILABLE by the caller and can never confirm a trade.
    """
    steps = []
    macro_values = [scans.get(tf, "UNAVAILABLE") for tf in GROUPS["macro"]]
    macro_direction = macro_values[0] if macro_values[0] in ("BULLISH", "BEARISH") else None
    macro_ok = bool(macro_direction and macro_values[1] == macro_direction)
    if not macro_ok:
        macro_direction = None

    def count_aligned(labels, direction):
        return [tf for tf in labels if scans.get(tf) == direction]

    for label in HIERARCHY:
        bias = scans.get(label, "UNAVAILABLE")
        if label == "W1":
            question, answer = "What is the broad weekly direction?", (
                "MACRO DIRECTION" if bias in ("BULLISH", "BEARISH") else "NOT ESTABLISHED")
        elif label == "D1":
            question = "Does the daily chart confirm the weekly direction?"
            answer = "MACRO ALIGNED" if macro_ok else (
                "CONFLICT / UNAVAILABLE" if bias != macro_values[0] else "NOT ESTABLISHED")
        elif label in GROUPS["structure"]:
            question = "Does this chart support the higher-timeframe structure?"
            answer = ("STRUCTURE SUPPORT" if macro_direction and bias == macro_direction
                      else "PULLBACK / CONFLICT" if macro_direction and bias in ("BULLISH", "BEARISH")
                      else "UNAVAILABLE / DEVELOPING")
        elif label in GROUPS["setup"]:
            question = "Is price developing a setup in the macro direction?"
            answer = ("SETUP SUPPORT" if macro_direction and bias == macro_direction
                      else "COUNTERTREND PULLBACK" if macro_direction and bias in ("BULLISH", "BEARISH")
                      else "UNAVAILABLE / DEVELOPING")
        else:
            question = "Has a completed-candle entry trigger appeared in the macro direction?"
            answer = ("TRIGGER SUPPORT" if macro_direction and bias == macro_direction
                      else "COUNTERTREND / NO TRIGGER")
        steps.append({"timeframe": label, "bias": bias, "question": question, "answer": answer})

    structure_aligned = count_aligned(GROUPS["structure"], macro_direction) if macro_direction else []
    setup_aligned = count_aligned(GROUPS["setup"], macro_direction) if macro_direction else []
    trigger_aligned = count_aligned(GROUPS["trigger"], macro_direction) if macro_direction else []
    selected = analyses.get(selected_label, {}) or {}
    expected = "BUY" if macro_direction == "BULLISH" else "SELL" if macro_direction == "BEARISH" else "WAIT"
    selected_valid = (
        selected.get("decision") == expected
        and selected.get("entry_low") is not None
        and selected.get("stop_loss") is not None
        and selected.get("signal_tier") in ("EARLY", "CONFIRMED")
    )
    selected_is_trigger = selected_label in GROUPS["trigger"]
    if not macro_ok:
        stage = "WAIT"
        reason = "Weekly and daily direction are not aligned or one is unavailable."
    elif not structure_aligned:
        stage = "WATCH"
        reason = "Weekly/daily bias is established; wait for H4 or H1 structure to support it."
    elif not setup_aligned:
        stage = "WATCH"
        reason = "Higher-timeframe structure supports the bias; wait for an M30 or M15 setup."
    elif not trigger_aligned:
        stage = "EARLY"
        reason = "Macro direction, structure and setup align; a reliable M5/M1 trigger is not yet available."
    elif not selected_is_trigger or not selected_valid:
        stage = "EARLY"
        reason = "A lower-timeframe trigger exists, but the selected timeframe has no matching validated entry levels."
    else:
        stage = "CONFIRMED"
        reason = "Weekly/daily bias, structure, setup and selected lower-timeframe trigger agree."

    levels = {}
    for label in ("W1", "D1", "H4"):
        frame = frames.get(label)
        if frame is not None and not frame.empty:
            recent = frame.tail(20)
            levels[label] = {
                "range_high": round(float(recent["high"].max()), 2),
                "range_low": round(float(recent["low"].min()), 2),
                "latest_close": round(float(recent["close"].iloc[-1]), 2),
            }
    return {
        "authorization": stage,
        "stage": stage,
        "direction": macro_direction if stage == "CONFIRMED" else None,
        "established_direction": macro_direction,
        "summary": f"{stage} — {reason}",
        "steps": steps,
        "key_levels": levels,
        "aligned": {
            "structure": structure_aligned,
            "setup": setup_aligned,
            "trigger": trigger_aligned,
        },
        "method": "W1 + D1 set direction → H4/H1 assess structure → M30/M15 assess setup → M5/M1 confirm entry. A missing optional lower timeframe reduces confirmation; it does not cancel valid higher-timeframe research. Only CONFIRMED permits final trade levels.",
    }
