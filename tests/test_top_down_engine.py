from top_down_engine import evaluate_top_down


def test_all_timeframes_aligned_and_selected_entry_confirms():
    labels = ("W1", "D1", "H4", "H1", "M30", "M15", "M5", "M1")
    result = evaluate_top_down({label: "BULLISH" for label in labels}, {},
                               {"M1": {"decision": "BUY", "entry_low": 2300}}, "M1")
    assert result["authorization"] == "CONFIRMED"
    assert result["direction"] == "BULLISH"


def test_lower_timeframe_conflict_blocks_trade():
    labels = ("W1", "D1", "H4", "H1", "M30", "M15", "M5", "M1")
    scans = {label: "BULLISH" for label in labels}
    scans["M5"] = "BEARISH"
    result = evaluate_top_down(scans, {}, {"M1": {"decision": "BUY", "entry_low": 2300}}, "M1")
    assert result["authorization"] == "WAIT"
    assert "M5 contradicts" in result["summary"]


def test_missing_weekly_blocks_trade():
    scans = {label: "BULLISH" for label in ("D1", "H4", "H1", "M30", "M15", "M5", "M1")}
    result = evaluate_top_down(scans, {}, {}, "M1")
    assert result["authorization"] == "WAIT"
    assert "W1" in result["summary"]
