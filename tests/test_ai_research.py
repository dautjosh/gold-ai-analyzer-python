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
