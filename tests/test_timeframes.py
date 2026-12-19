from multi_timeframe import INTERVALS, confirm_timeframes


def test_missing_timeframe_fails_safe():
    ok, message, missing = confirm_timeframes({"D1": "BULLISH"}, "BUY", "SCALP")
    assert not ok
    assert missing


def test_scalp_requires_filtered_m1_trigger():
    scans = {"D1": "BULLISH", "H4": "NEUTRAL", "H1": "NEUTRAL",
             "M30": "BULLISH", "M15": "NEUTRAL", "M1": "BEARISH"}
    ok, message, missing = confirm_timeframes(scans, "BUY", "SCALP")
    assert not ok
    assert any("M1" in item for item in missing)


def test_scalp_tolerates_neutral_timeframes_but_blocks_two_opposing_macro():
    scans = {"D1": "BULLISH", "H4": "NEUTRAL", "H1": "NEUTRAL",
             "M30": "BULLISH", "M15": "NEUTRAL", "M1": "BULLISH"}
    ok, _, missing = confirm_timeframes(scans, "BUY", "SCALP")
    assert ok
    assert not missing

    scans.update({"D1": "BEARISH", "H4": "BEARISH", "H1": "BULLISH"})
    ok, _, missing = confirm_timeframes(scans, "BUY", "SCALP")
    assert not ok
    assert any("Two higher timeframes" in item for item in missing)


def test_swing_accepts_one_primary_and_one_setup_alignment():
    scans = {"D1": "BULLISH", "H4": "NEUTRAL", "H1": "NEUTRAL",
             "M30": "BULLISH", "M15": "NEUTRAL", "M1": "BEARISH"}
    ok, _, missing = confirm_timeframes(scans, "BUY", "SWING")
    assert ok
    assert not missing


def test_swing_does_not_accept_h1_alignment_without_d1_or_h4():
    scans = {"D1": "BEARISH", "H4": "NEUTRAL", "H1": "BULLISH",
             "M30": "BULLISH", "M15": "NEUTRAL", "M1": "BULLISH"}
    ok, _, missing = confirm_timeframes(scans, "BUY", "SWING")
    assert not ok
    assert any("D1 or H4" in item for item in missing)


def test_swing_waits_when_setup_timeframes_are_neutral():
    scans = {"D1": "BEARISH", "H4": "NEUTRAL", "H1": "BEARISH",
             "M30": "NEUTRAL", "M15": "NEUTRAL", "M1": "NEUTRAL"}
    ok, _, missing = confirm_timeframes(scans, "SELL", "SWING")
    assert not ok
    assert any("M15 or M30" in item for item in missing)


def test_swing_rejects_two_opposing_macro_timeframes():
    scans = {"D1": "BEARISH", "H4": "BULLISH", "H1": "BULLISH",
             "M30": "BEARISH", "M15": "NEUTRAL", "M1": "NEUTRAL"}
    ok, _, missing = confirm_timeframes(scans, "SELL", "SWING")
    assert not ok
    assert any("oppose" in item.lower() for item in missing)


def test_swing_passes_with_d1_h4_and_setup_alignment():
    scans = {"D1": "BULLISH", "H4": "BULLISH", "H1": "NEUTRAL",
             "M30": "BULLISH", "M15": "NEUTRAL", "M1": "NEUTRAL"}
    ok, _, missing = confirm_timeframes(scans, "BUY", "SWING")
    assert ok
    assert not missing


def test_timeframe_selector_keeps_m1_and_excludes_m5():
    assert "M1" in INTERVALS
    assert "M5" not in INTERVALS
