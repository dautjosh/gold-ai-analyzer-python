from market_data import _bars_to_frame, _route_for_symbol


def test_routes_gold_and_bitcoin_to_separate_sifting_markets():
    assert _route_for_symbol("XAU/USD") == ("commodities", "XAUUSD")
    assert _route_for_symbol("BTC/USD") == ("crypto", "BTCUSD")


def test_sifting_bars_are_normalized_to_analyzer_columns():
    frame = _bars_to_frame({
        "data": [{
            "t": 1797508800000,
            "o": 4300.0,
            "h": 4310.0,
            "l": 4295.0,
            "c": 4305.0,
            "v": 42,
        }]
    })

    assert list(frame.columns) == ["datetime", "open", "high", "low", "close", "volume"]
    assert frame.iloc[0]["open"] == 4300.0
    assert frame.iloc[0]["close"] == 4305.0
    assert frame.iloc[0]["volume"] == 42
    assert str(frame.iloc[0]["datetime"].tz) == "UTC"


def test_empty_provider_data_preserves_provider_reason():
    from market_data import MarketDataError

    try:
        _bars_to_frame({"data": [], "message": "No bars for requested range",
                        "meta": {"symbol": "XAUUSD", "interval": "1m"}})
    except MarketDataError as exc:
        message = str(exc)
        assert "No bars for requested range" in message
        assert "symbol=XAUUSD" in message
        assert "interval=1m" in message
        assert "does not by itself prove the market is closed" in message
    else:
        raise AssertionError("Expected empty provider data to raise MarketDataError")


def test_missing_data_is_not_silently_filled():
    import pandas as pd
    from market_data import derive_five_minute_candles, MarketDataError

    source = pd.DataFrame(columns=["datetime", "open", "high", "low", "close", "volume"])
    try:
        derive_five_minute_candles(source)
    except MarketDataError as exc:
        assert "completed M1 candles are unavailable" in str(exc)
    else:
        raise AssertionError("Expected M5 aggregation to reject missing M1 data")


def test_h4_aggregation_accepts_three_trading_hours_across_gold_rollover():
    import pandas as pd
    from market_data import aggregate_four_hour_candles
    frame=pd.DataFrame({
        "datetime":pd.to_datetime([
            "2026-12-21T20:00:00Z",
            "2026-12-21T21:00:00Z",
            "2026-12-21T23:00:00Z",
        ]),
        "open":[2000.0,2001.0,2002.0],
        "high":[2002.0,2003.0,2004.0],
        "low":[1999.0,2000.0,2001.0],
        "close":[2001.0,2002.0,2003.0],
        "volume":[10,20,30],
    })
    result=aggregate_four_hour_candles(frame,"XAU/USD")
    assert len(result)==1
    assert result.iloc[0].open==2000.0
    assert result.iloc[0].high==2004.0
    assert result.iloc[0].low==1999.0
    assert result.iloc[0].close==2003.0
    assert result.iloc[0].volume==60

def test_weekly_gold_aggregation_keeps_four_session_holiday_weeks_without_filling():
    import pandas as pd
    from market_data import derive_weekly_candles

    dates = []
    start = pd.Timestamp("2024-01-08T00:00:00Z")
    for week in range(52):
        for day in range(5):
            if week == 20 and day == 4:  # one genuine shortened four-session week
                continue
            dates.append(start + pd.Timedelta(weeks=week, days=day))

    daily = pd.DataFrame({
        "datetime": dates,
        "open": [2000.0] * len(dates),
        "high": [2010.0] * len(dates),
        "low": [1990.0] * len(dates),
        "close": [2005.0] * len(dates),
        "volume": [10.0] * len(dates),
    })

    weekly = derive_weekly_candles(daily, outputsize=100, symbol="XAU/USD")

    assert len(weekly) == 52
    assert weekly.attrs["quality"]["shortened_weeks"] == 1
    assert any("four genuine daily candles" in warning
               for warning in weekly.attrs["quality"]["warnings"])
    assert weekly.iloc[20]["open"] == 2000.0
    assert weekly.iloc[20]["close"] == 2005.0

