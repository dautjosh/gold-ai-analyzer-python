import pandas as pd

from market_quality import assess_candles


def _frame(times):
    return pd.DataFrame({
        "datetime": pd.to_datetime(times, utc=True),
        "open": [100.0] * len(times),
        "high": [101.0] * len(times),
        "low": [99.0] * len(times),
        "close": [100.5] * len(times),
        "volume": [10.0] * len(times),
    })


def test_reports_exact_missing_m15_candle_and_blocks_fresh_levels():
    frame = _frame(["2026-12-28T14:00:00Z", "2026-12-28T14:30:00Z"])
    result = assess_candles(
        frame, "15min", now="2026-12-28T15:00:00Z", symbol="XAU/USD"
    )

    assert result["gap_count"] == 1
    assert result["missing_candle_count"] == 1
    assert result["missing_candle_opens"] == ["2026-12-28T14:15:00+00:00"]
    assert result["trade_eligible"] is False


def test_does_not_count_gold_daily_rollover_as_missing_m30_bars():
    # 16:30 to 18:00 New York crosses the scheduled 17:00-18:00 closure.
    frame = _frame(["2026-12-28T21:30:00Z", "2026-12-28T23:00:00Z"])
    result = assess_candles(
        frame, "30min", now="2026-12-28T23:30:00Z", symbol="XAU/USD"
    )

    assert result["gap_count"] == 0
    assert result["missing_candle_count"] == 0
    assert result["trade_eligible"] is True


def test_crypto_gap_detection_does_not_skip_weekend_or_rollover_hours():
    frame = _frame(["2026-12-28T14:00:00Z", "2026-12-28T14:30:00Z"])
    result = assess_candles(
        frame, "15min", now="2026-12-28T15:00:00Z", symbol="BTC/USD"
    )

    assert result["gap_count"] == 1
    assert result["missing_candle_count"] == 1
    assert result["missing_candle_opens"] == ["2026-12-28T14:15:00+00:00"]


def test_reports_candle_open_and_expected_close_separately():
    frame = _frame(["2026-12-28T14:00:00Z"])
    result = assess_candles(
        frame, "15min", now="2026-12-28T14:20:00Z", symbol="XAU/USD"
    )

    assert result["latest_candle_open"] == "2026-12-28T14:00:00+00:00"
    assert result["expected_candle_close"] == "2026-12-28T14:15:00+00:00"
    assert result["age_seconds"] == 300.0



def test_old_historical_gap_is_warning_but_does_not_block_fresh_candles():
    frame = _frame([
        "2026-12-28T04:00:00Z",
        "2026-12-28T04:30:00Z",
        "2026-12-28T14:00:00Z",
        "2026-12-28T14:15:00Z",
        "2026-12-28T14:30:00Z",
    ])
    result = assess_candles(
        frame, "15min", now="2026-12-28T15:00:00Z", symbol="XAU/USD"
    )

    assert result["gap_count"] == 2  # two historical gap episodes are reported
    assert result["recent_gap_count"] == 0
    assert result["trade_eligible"] is True


def test_recent_gap_still_blocks_fresh_trade_levels():
    frame = _frame([
        "2026-12-28T14:00:00Z",
        "2026-12-28T14:30:00Z",
        "2026-12-28T14:45:00Z",
    ])
    result = assess_candles(
        frame, "15min", now="2026-12-28T15:00:00Z", symbol="XAU/USD"
    )

    assert result["recent_gap_count"] == 1
    assert result["trade_eligible"] is False
