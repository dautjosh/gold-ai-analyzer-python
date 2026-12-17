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
