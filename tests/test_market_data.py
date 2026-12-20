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
