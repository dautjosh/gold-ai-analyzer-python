"""Independent timeframe readings with sequential top-down trade permission."""
from __future__ import annotations

HIERARCHY = ("W1", "D1", "H4", "H1", "M30", "M15", "M5", "M1")
GROUPS = {
    "structure": ("H4", "H1"),
    "setup": ("M30", "M15"),
    "trigger": ("M5", "M1"),
}


def evaluate_top_down(scans: dict, frames: dict, analyses: dict, selected_label: str) -> dict:
    """Keep each timeframe independent; use the hierarchy only as a permission check.

    The first available directional higher timeframe establishes the bias.
    Missing/neutral readings are skipped, not treated as disagreement. A real
    opposing reading is shown as a pullback/conflict and blocks final permission
    only when it occurs on the path down to the selected entry timeframe.
    """
    weekly = scans.get("W1", "UNAVAILABLE")
    daily = scans.get("D1", "UNAVAILABLE")
    if weekly in ("BULLISH", "BEARISH"):
        direction = weekly
        anchor = "W1"
    elif daily in ("BULLISH", "BEARISH"):
        direction = daily
        anchor = "D1"
    else:
        direction = None
        anchor = None

    macro_conflict = bool(
        weekly in ("BULLISH", "BEARISH")
        and daily in ("BULLISH", "BEARISH")
        and weekly != daily
    )
    if macro_conflict:
        direction = weekly
        anchor = "W1"

    steps = []
    reached_selected = False
    path_conflicts = []
    aligned_path = []
    selected_label = selected_label if selected_label in HIERARCHY else "M15"
    for label in HIERARCHY:
        bias = scans.get(label, "UNAVAILABLE")
        if label == "W1":
            question = "What is the broad weekly direction?"
        elif label == "D1":
            question = "Does the daily chart support or challenge the weekly direction?"
        else:
            question = f"Does {label} agree with the direction established above?"
        if direction is None:
            answer = "NO HIGHER-TIMEFRAME BIAS"
        elif bias == "UNAVAILABLE":
            answer = "DATA UNAVAILABLE — THIS TIMEFRAME IS SKIPPED"
        elif bias not in ("BULLISH", "BEARISH"):
            answer = "NEUTRAL — THIS TIMEFRAME IS SKIPPED"
        elif bias == direction:
            answer = "ALIGNED"
            aligned_path.append(label)
        else:
            answer = "OPPOSING — POSSIBLE PULLBACK / WAIT FOR RESOLUTION"
            if label != anchor:
                path_conflicts.append(label)
        steps.append({"timeframe": label, "bias": bias, "question": question, "answer": answer})
        if label == selected_label:
            reached_selected = True
            break

    selected = analyses.get(selected_label, {}) or {}
    expected = "BUY" if direction == "BULLISH" else "SELL" if direction == "BEARISH" else "WAIT"
    selected_valid = (
        selected.get("decision") == expected
        and selected.get("entry_low") is not None
        and selected.get("stop_loss") is not None
        and selected.get("signal_tier") in ("EARLY", "CONFIRMED")
    )
    if direction is None:
        stage = "WAIT"
        reason = "No usable directional reading is available on W1 or D1."
    elif macro_conflict:
        stage = "WAIT"
        reason = "W1 and D1 disagree. Keep both independent readings visible and wait for the daily direction to resolve."
    elif path_conflicts:
        stage = "WAIT"
        reason = "The higher-timeframe bias is established, but " + ", ".join(path_conflicts) + " currently oppose it. Treat these as possible pullbacks; wait for alignment."
    elif not selected_valid:
        stage = "WATCH"
        anchor_note = f"{anchor} is the active higher-timeframe anchor. " if anchor else ""
        reason = f"{anchor_note}The higher-timeframe path has no opposing reading through {selected_label}, but {selected_label} has no validated {expected} local setup yet."
    else:
        stage = "CONFIRMED"
        reason = f"{selected_label} has a validated {expected} setup and no opposing directional reading was found between {anchor} and {selected_label}."
    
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
        "direction": direction if stage == "CONFIRMED" else None,
        "established_direction": direction,
        "anchor_timeframe": anchor,
        "summary": f"{stage} — {reason}",
        "steps": steps,
        "key_levels": levels,
        "aligned": {"path": aligned_path, "conflicts": path_conflicts},
        "independent_readings": {
            label: {
                "bias": scans.get(label, "UNAVAILABLE"),
                "decision": (analyses.get(label) or {}).get("decision", "UNAVAILABLE"),
                "signal_tier": (analyses.get(label) or {}).get("signal_tier", "UNAVAILABLE"),
            }
            for label in HIERARCHY
        },
        "method": "Each timeframe is analyzed independently. W1 is the first directional anchor (D1 is a fallback if W1 is unavailable). Then each lower timeframe is checked in order. Neutral/missing readings are skipped; opposing directional readings are flagged as pullbacks/conflicts and prevent permission at the selected timeframe. Only a matching, locally validated selected-timeframe setup with no unresolved conflict above it is CONFIRMED.",
    }
