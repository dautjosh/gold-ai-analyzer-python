import pandas as pd
from scalping_engine import evaluate_scalp


def _frame(trigger="BUY"):
    rows = []
    for i in range(30):
        base = 2400 + i * 0.05
        rows.append({"open": base, "high": base + 0.12, "low": base - 0.12,
                     "close": base + 0.04, "atr": 0.30})
    if trigger == "BUY":
        rows[-2].update({"open": 2401.0, "high": 2401.10, "low": 2400.80, "close": 2400.95})
        rows[-1].update({"open": 2401.0, "high": 2401.35, "low": 2400.95, "close": 2401.30})
    else:
        rows[-2].update({"open": 2401.0, "high": 2401.20, "low": 2400.90, "close": 2401.10})
        rows[-1].update({"open": 2401.0, "high": 2401.05, "low": 2400.60, "close": 2400.70})
    return pd.DataFrame(rows)


def test_m1_trigger_remains_visible_when_higher_timeframes_disagree():
    frames = {"M15": _frame(), "M5": _frame(), "M1": _frame()}
    analyses = {"M15": {"decision": "SELL"}, "M5": {"decision": "WAIT"}}
    result = evaluate_scalp(frames, analyses)
    assert result["side"] == "BUY"
    assert result["status"] == "CANDIDATE"
    assert any("counter-context" in warning for warning in result["warnings"])
    assert result["entry_high"] > result["entry_low"]


def test_no_trigger_returns_watch_not_forced_trade():
    frames = {"M15": _frame(), "M5": _frame(), "M1": _frame()}
    frames["M1"].loc[29, ["open", "high", "low", "close"]] = [2401.0, 2401.12, 2400.90, 2401.02]
    result = evaluate_scalp(frames, {})
    assert result["status"] == "WATCH"
    assert result["side"] == "WAIT"
