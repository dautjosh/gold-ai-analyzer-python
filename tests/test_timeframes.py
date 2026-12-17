from multi_timeframe import INTERVALS, confirm_timeframes


def test_missing_timeframe_fails_safe():
    ok, message, missing=confirm_timeframes({"D1":"BULLISH"},"BUY","SCALP")
    assert not ok
    assert missing


def test_scalp_requires_m5_trigger():
    scans={"D1":"BULLISH","H4":"NEUTRAL","H1":"NEUTRAL","M30":"BULLISH","M15":"NEUTRAL","M5":"BEARISH"}
    ok, message, missing=confirm_timeframes(scans,"BUY","SCALP")
    assert not ok
    assert missing


def test_swing_needs_two_macro_alignments():
    scans={"D1":"BULLISH","H4":"NEUTRAL","H1":"NEUTRAL","M30":"BULLISH","M15":"NEUTRAL","M5":"BULLISH"}
    ok, message, missing=confirm_timeframes(scans,"BUY","SWING")
    assert not ok
    assert missing


def test_swing_passes_with_two_macro_and_setup_alignment():
    scans={"D1":"BULLISH","H4":"BULLISH","H1":"NEUTRAL","M30":"BULLISH","M15":"NEUTRAL","M5":"NEUTRAL"}
    ok, message, missing=confirm_timeframes(scans,"BUY","SWING")
    assert ok
    assert not missing
