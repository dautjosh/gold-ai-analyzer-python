import json
import sys
import types

from ai_research import add_ai_commentary


def test_missing_key_keeps_deterministic_result(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = {"decision": "WAIT", "reason": "Mixed evidence"}
    updated = add_ai_commentary(result, "XAU/USD", "15min", "SCALP")
    assert updated["decision"] == "WAIT"
    assert updated["ai_status"] == "UNAVAILABLE"
    assert updated["brain_research"] is None


def test_ai_brain_cannot_change_deterministic_decision_or_levels(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    payload = {
        "market_read": "Mixed structure; wait for a cleaner setup.",
        "strategy_view": "TREND_PULLBACK",
        "strategy_reason": "The supplied candidate has the closest evidence fit.",
        "session_assessment": "Tokyo range is active; no confirmed sweep yet.",
        "news_assessment": "No relevant verified headlines were supplied.",
        "calendar_assessment": "No verified upcoming USD events supplied.",
        "evidence_for": ["One higher timeframe supports the direction."],
        "evidence_against": ["M1 trigger is neutral."],
        "next_confirmation": "Wait for a completed M1 trigger.",
        "risk_flags": [],
        "confidence_label": "LOW",
    }

    class Responses:
        def create(self, **kwargs):
            assert kwargs["text"]["format"]["type"] == "json_schema"
            return types.SimpleNamespace(output_text=json.dumps(payload))

    class OpenAI:
        def __init__(self, **kwargs):
            self.responses = Responses()

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=OpenAI))
    original = {
        "decision": "WAIT",
        "strategy": "TREND_PULLBACK",
        "strategy_candidates": [{"name": "TREND_PULLBACK", "score": 65, "reasons": ["zone"]}],
        "entry_low": None,
        "entry_high": None,
        "stop_loss": None,
        "tp1": None,
        "tp2": None,
        "tp3": None,
        "reason": "M1 trigger missing",
    }
    updated = add_ai_commentary(original, "XAU/USD", "1min", "SCALP")
    assert updated["ai_status"] == "READY"
    assert updated["decision"] == "WAIT"
    assert updated["strategy"] == "TREND_PULLBACK"
    assert updated["entry_low"] is None
    assert updated["stop_loss"] is None
    assert "deterministic engine is WAIT" in updated["brain_research"]["risk_flags"][-1]


def test_ai_cannot_invent_a_strategy_not_in_candidate_list(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    payload = {
        "market_read": "No validated strategy candidate.",
        "strategy_view": "VOLATILITY_EXPANSION",
        "strategy_reason": "Model suggestion.",
        "session_assessment": "Session range unavailable.",
        "news_assessment": "News unavailable.",
        "calendar_assessment": "Calendar unavailable.",
        "evidence_for": [],
        "evidence_against": [],
        "next_confirmation": "Wait.",
        "risk_flags": [],
        "confidence_label": "LOW",
    }

    class Responses:
        def create(self, **kwargs):
            return types.SimpleNamespace(output_text=json.dumps(payload))

    class OpenAI:
        def __init__(self, **kwargs):
            self.responses = Responses()

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=OpenAI))
    result = add_ai_commentary({
        "decision": "WAIT",
        "strategy": "TREND_PULLBACK",
        "strategy_candidates": [{"name": "TREND_PULLBACK", "score": 60, "reasons": ["zone"]}],
    }, "BTC/USD", "15min", "SCALP")
    assert result["brain_research"]["strategy_view"] == "WAIT_FOR_CONFIRMATION"
    assert "not among the strategies" in result["brain_research"]["strategy_reason"]



def test_trade_reading_provides_entry_sl_and_targets_from_engine_levels(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = add_ai_commentary({
        "decision": "BUY",
        "reason": "Completed-candle confirmation passed.",
        "entry_low": 2640.0,
        "entry_high": 2642.0,
        "stop_loss": 2634.0,
        "tp1": 2651.0,
        "tp2": 2655.0,
        "tp3": 2660.0,
        "confidence": 56,
    }, "XAU/USD", "1min", "SCALP")
    reading = result["trade_reading"]
    assert reading["decision"] == "BUY"
    assert reading["entry"] == 2641.0
    assert reading["entry_low"] == 2640.0
    assert reading["entry_high"] == 2642.0
    assert reading["stop_loss"] == 2634.0
    assert reading["tp1"] == 2651.0
    assert reading["tp2"] == 2655.0
    assert reading["tp3"] == 2660.0
    assert "Do not chase" in reading["instruction"]


def test_wait_trade_reading_never_displays_trade_levels(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = add_ai_commentary({
        "decision": "WAIT",
        "reason": "M1 trigger is not confirmed.",
        "missing_confirmations": ["Wait for M1 trigger."],
        "entry_low": 2640.0,
        "entry_high": 2642.0,
        "stop_loss": 2634.0,
        "tp1": 2651.0,
        "tp2": 2655.0,
        "tp3": 2660.0,
    }, "XAU/USD", "1min", "SCALP")
    reading = result["trade_reading"]
    assert reading["decision"] == "WAIT"
    assert reading["entry"] is None
    assert reading["stop_loss"] is None
    assert reading["tp1"] is None
    assert reading["next_steps"] == ["Wait for M1 trigger."]



def test_trade_reading_can_be_built_without_calling_openai(monkeypatch):
    from ai_research import attach_trade_reading

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = attach_trade_reading({
        "decision": "SELL",
        "reason": "Local completed-candle setup confirmed.",
        "entry_low": 2650.0,
        "entry_high": 2652.0,
        "stop_loss": 2658.0,
        "tp1": 2644.0,
        "tp2": 2640.0,
        "tp3": 2635.0,
    }, "SCALP")

    assert result["trade_reading"]["decision"] == "SELL"
    assert result["trade_reading"]["entry"] == 2651.0
    assert result["trade_reading"]["stop_loss"] == 2658.0
    assert result["trade_reading"]["tp3"] == 2635.0
