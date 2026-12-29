import pandas as pd

from research_engine import _select_entry_zone


def _frame(ema20=100.0):
    return pd.DataFrame({"ema20": [ema20]})


def test_entry_zone_prefers_nearby_unmitigated_directional_structure():
    zone = _select_entry_zone(
        _frame(), 1.0, "BUY", 101.0,
        {
            "order_blocks": [{
                "direction": "BULLISH", "low": 100.2, "high": 100.7,
                "mitigated": False,
            }],
            "fair_value_gaps": [],
        },
        {"status": "UNAVAILABLE"},
    )

    assert zone is not None
    assert zone["basis"] == "Unmitigated order block"
    assert zone["low"] < zone["high"]
    assert zone["distance_atr"] <= 1.5


def test_entry_zone_ignores_mitigated_or_opposite_structure():
    zone = _select_entry_zone(
        _frame(), 1.0, "BUY", 101.0,
        {
            "order_blocks": [
                {"direction": "BULLISH", "low": 100.2, "high": 100.7, "mitigated": True},
                {"direction": "BEARISH", "low": 100.2, "high": 100.7, "mitigated": False},
            ],
            "fair_value_gaps": [],
        },
        {"status": "UNAVAILABLE"},
    )

    assert zone is not None
    assert zone["basis"] == "EMA20 pullback"


def test_entry_zone_does_not_chase_price_when_pullback_is_too_far():
    zone = _select_entry_zone(
        _frame(ema20=100.0), 1.0, "BUY", 105.0,
        {"order_blocks": [], "fair_value_gaps": []},
        {"status": "UNAVAILABLE"},
    )

    assert zone is None


def test_sell_entry_zone_uses_bearish_structure_above_price():
    zone = _select_entry_zone(
        _frame(ema20=102.0), 1.0, "SELL", 101.0,
        {
            "order_blocks": [{
                "direction": "BEARISH", "low": 101.2, "high": 101.7,
                "mitigated": False,
            }],
            "fair_value_gaps": [],
        },
        {"status": "UNAVAILABLE"},
    )

    assert zone is not None
    assert zone["basis"] == "Unmitigated order block"
    assert zone["low"] < zone["high"]
