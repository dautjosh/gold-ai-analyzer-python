from multi_timeframe import INTERVALS, confirm_timeframes


def test_missing_timeframe_fails_safe():
    ok, message, missing=confirm_timeframes({"D1":"BULLISH"},"BUY","SCALP")
    assert not ok
    assert missing


def test_scalp_requires_filtered_m1_trigger():
    scans={"D1":"BULLISH","H4":"NEUTRAL","H1":"NEUTRAL","M30":"BULLISH","M15":"NEUTRAL","M1":"BEARISH"}
    ok, message, missing=confirm_timeframes(scans,"BUY","SCALP")
    assert not ok
    assert any("M1" in item for item in missing)


def test_swing_accepts_one_macro_and_one_setup_alignment():
    scans={"D1":"BULLISH","H4":"NEUTRAL","H1":"NEUTRAL","M30":"BULLISH","M15":"NEUTRAL","M1":"NEUTRAL"}
    ok, message, missing=confirm_timeframes(scans,"BUY","SWING")
    assert ok
    assert not missing


def test_swing_waits_when_setup_timeframes_are_neutral():
    scans={"D1":"BEARISH","H4":"NEUTRAL","H1":"BEARISH","M30":"NEUTRAL","M15":"NEUTRAL","M1":"NEUTRAL"}
    ok, message, missing=confirm_timeframes(scans,"SELL","SWING")
    assert not ok
    assert any("M30 or M15" in item for item in missing)


def test_swing_rejects_two_opposing_macro_timeframes():
    scans={"D1":"BEARISH","H4":"BULLISH","H1":"BULLISH","M30":"BEARISH","M15":"NEUTRAL","M1":"NEUTRAL"}
    ok, message, missing=confirm_timeframes(scans,"SELL","SWING")
    assert not ok
    assert any("oppose" in item.lower() for item in missing)


def test_swing_passes_with_two_macro_and_setup_alignment():
    scans={"D1":"BULLISH","H4":"BULLISH","H1":"NEUTRAL","M30":"BULLISH","M15":"NEUTRAL","M1":"NEUTRAL"}
    ok, message, missing=confirm_timeframes(scans,"BUY","SWING")
    assert ok
    assert not missing
