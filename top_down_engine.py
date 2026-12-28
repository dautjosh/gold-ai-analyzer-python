"""Sequential higher-to-lower timeframe permission and real-price key levels."""
from __future__ import annotations

HIERARCHY = ("W1", "D1", "H4", "H1", "M30", "M15", "M5", "M1")


def evaluate_top_down(scans: dict, frames: dict, analyses: dict, selected_label: str) -> dict:
    """Ask one directional question per chart; missing, neutral or opposing answers block permission."""
    steps, established, blocked = [], None, None
    for label in HIERARCHY:
        bias = scans.get(label, "UNAVAILABLE")
        if bias not in ("BULLISH", "BEARISH"):
            answer = "UNAVAILABLE" if bias == "UNAVAILABLE" or label not in scans else "DEVELOPING"
            blocked = blocked or f"{label}: {answer.lower()} reading; cannot confirm the higher-timeframe direction."
        elif established is None:
            answer = "NO WEEKLY DIRECTION"
            blocked = blocked or "Weekly direction is not established; lower timeframes cannot set the macro bias."
        elif bias == established:
            answer = "ALIGNED"
        else:
            answer = "CONTRADICTS"
            blocked = blocked or f"{label} contradicts the {established.lower()} direction established above."
        steps.append({"timeframe": label, "bias": bias, "question": f"Does {label} support the established higher-timeframe direction?", "answer": answer})
    if blocked is None and established is not None:
        selected = analyses.get(selected_label, {})
        expected = "BUY" if established == "BULLISH" else "SELL"
        if selected.get("decision") != expected or selected.get("entry_low") is None:
            blocked = f"All timeframe directions align, but {selected_label} has no validated {expected} entry setup."
    authorization = "CONFIRMED" if blocked is None and established is not None else "WAIT"
    levels = {}
    for label in ("W1", "D1", "H4"):
        frame = frames.get(label)
        if frame is not None and not frame.empty:
            recent = frame.tail(20)
            levels[label] = {"range_high": round(float(recent["high"].max()), 2),
                             "range_low": round(float(recent["low"].min()), 2),
                             "latest_close": round(float(recent["close"].iloc[-1]), 2)}
    return {"authorization": authorization,
            "direction": established if authorization == "CONFIRMED" else None,
            "established_direction": established,
            "summary": ("Top-down confirmation passed: every timeframe agrees and the selected timeframe has a matching validated entry."
                        if authorization == "CONFIRMED" else "WAIT — " + (blocked or "Weekly direction is not established.")),
            "steps": steps, "key_levels": levels,
            "method": "W1 → D1 → H4 → H1 → M30 → M15 → M5 → M1. Missing or neutral readings block trade authorization."}
