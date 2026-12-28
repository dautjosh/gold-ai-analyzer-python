"""Evidence-constrained OpenAI research brain.

The model interprets verified engine evidence and ranks only supplied strategy
candidates. It never creates prices, trade levels, indicators, news, or orders.
The deterministic engine remains the sole authority for BUY/SELL/WAIT and levels.
"""
from __future__ import annotations

import json
import os
from typing import Any

STRATEGIES = {
    "TREND_PULLBACK",
    "LIQUIDITY_SWEEP_REVERSAL",
    "BREAKOUT_RETEST",
    "RANGE_BOUNDARY_REVERSAL",
    "VOLATILITY_EXPANSION",
    "WAIT_FOR_CONFIRMATION",
}

BRAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "market_read": {"type": "string"},
        "strategy_view": {"type": "string", "enum": sorted(STRATEGIES)},
        "strategy_reason": {"type": "string"},
        "session_assessment": {"type": "string"},
        "news_assessment": {"type": "string"},
        "calendar_assessment": {"type": "string"},
        "evidence_for": {"type": "array", "items": {"type": "string"}},
        "evidence_against": {"type": "array", "items": {"type": "string"}},
        "next_confirmation": {"type": "string"},
        "risk_flags": {"type": "array", "items": {"type": "string"}},
        "confidence_label": {"type": "string", "enum": ["LOW", "MODERATE", "STRONG"]},
    },
    "required": [
        "market_read", "strategy_view", "strategy_reason", "session_assessment", "news_assessment", "calendar_assessment", "evidence_for",
        "evidence_against", "next_confirmation", "risk_flags", "confidence_label",
    ],
    "additionalProperties": False,
}


def _safe_facts(result: dict[str, Any], symbol: str, timeframe: str, mode: str) -> dict[str, Any]:
    """Send only facts already calculated from completed provider candles."""
    return {
        "symbol": symbol,
        "chart_timeframe": timeframe,
        "mode": mode,
        "deterministic_decision": result.get("decision", "WAIT"),
        "deterministic_strategy": result.get("strategy", "WAIT_FOR_CONFIRMATION"),
        "strategy_candidates": result.get("strategy_candidates", []),
        "last_completed_candle_close": result.get("last_price"),
        "rsi14": result.get("rsi"),
        "atr14": result.get("atr"),
        "market_regime": result.get("market_regime"),
        "market_context": result.get("market_context", {}),
        "data_quality": result.get("data_quality", {}),
        "timeframe_read": result.get("timeframe_read"),
        "timeframe_scans": result.get("timeframe_scans", {}),
        "trading_sessions": result.get("session_context", {}),
        "timely_news": result.get("news_context", {}),
        "confirmed_patterns": result.get("patterns", []),
        "smc_evidence": result.get("smc", {}),
        "fibonacci_context": result.get("fibonacci", {}),
        "confirmations": result.get("confirmations", []),
        "missing_confirmations": result.get("missing_confirmations", []),
        "deterministic_reason": result.get("reason"),
        "projected_levels": {
            key: result.get(key)
            for key in ("entry_low", "entry_high", "stop_loss", "tp1", "tp2", "tp3")
            if result.get(key) is not None
        },
        "data_policy": "Use only the supplied completed-candle session ranges and retrieved news headlines. News timestamps are GDELT seen-times, not guaranteed publisher publication times. Upcoming USD calendar events are supplied from a third-party weekly feed and may be delayed or unavailable; no DXY or real-yield feed is supplied. Never invent future events.",
    }



def attach_trade_reading(result: dict, mode: str) -> dict:
    """Create the final user-facing plan from deterministic, validated engine levels."""
    decision = result.get("decision", "WAIT")
    required = ("entry_low", "entry_high", "stop_loss", "tp1", "tp2", "tp3")
    if decision not in ("BUY", "SELL") or any(result.get(key) is None for key in required):
        missing = result.get("missing_confirmations") or []
        reason = result.get("reason") or "The available market evidence is not sufficient."
        return {
            **result,
            "trade_reading": {
                "decision": "WAIT",
                "status": "NO CONFIRMED TRADE",
                "mode": mode,
                "reason": reason,
                "next_steps": missing or ["Wait for a new completed-candle setup and refresh the analysis."],
                "entry": None,
                "entry_low": None,
                "entry_high": None,
                "stop_loss": None,
                "tp1": None,
                "tp2": None,
                "tp3": None,
                "instruction": "Do not open a trade from this reading. Entry, stop-loss and targets are withheld until the deterministic engine confirms a setup.",
            },
        }

    low = float(result["entry_low"])
    high = float(result["entry_high"])
    entry = (low + high) / 2.0
    return {
        **result,
        "trade_reading": {
            "decision": decision,
            "status": "EARLY SETUP — PROVISIONAL LEVELS" if result.get("signal_tier") == "EARLY" else "CONDITIONAL TRADE PLAN",
            "mode": mode,
            "reason": result.get("reason", "Deterministic setup confirmed."),
            "entry": round(entry, 2),
            "entry_low": low,
            "entry_high": high,
            "stop_loss": float(result["stop_loss"]),
            "tp1": float(result["tp1"]),
            "tp2": float(result["tp2"]),
            "tp3": float(result["tp3"]),
            "instruction": (
                "PROVISIONAL: this is an early evidence-based watch setup, not a confirmed entry. "
                "Use levels as reference only, verify the live broker Bid/Ask, and reassess on "
                "the next completed candle. Do not execute automatically or chase price."
                if result.get("signal_tier") == "EARLY" else
                "Use the entry-zone midpoint as a reference, not a market order. "
                "Consider the setup only if price returns to the zone and the stated "
                "direction remains supported by completed-candle evidence. Do not chase "
                "price outside the zone; reassess after the next completed candle."
            ),
        },
    }


def add_ai_commentary(result: dict, symbol: str, timeframe: str, mode: str) -> dict:
    """Attach structured AI research without allowing it to change engine outputs."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return attach_trade_reading({
            **result,
            "ai_status": "UNAVAILABLE",
            "ai_commentary": "OpenAI is not configured. Deterministic Python research remains active.",
            "brain_research": None,
        }, mode)

    facts = _safe_facts(result, symbol, timeframe, mode)
    candidates = {
        item.get("name")
        for item in facts["strategy_candidates"]
        if isinstance(item, dict) and item.get("name") in STRATEGIES
    }
    selected = facts["deterministic_strategy"]
    if selected in STRATEGIES and selected != "WAIT_FOR_CONFIRMATION":
        candidates.add(selected)

    instructions = (
        "You are the evidence-led research brain for a gold and Bitcoin market-analysis app. "
        "Analyze only the JSON facts supplied, which come from completed candles. Compare the "
        "provided strategy candidates and choose strategy_view only from the supplied candidate "
        "names; if no candidate is supplied, choose WAIT_FOR_CONFIRMATION. Interpret session ranges "
        "only when status is ACTIVE or COMPLETE; never treat INCOMPLETE ranges as confirmed levels. "
        "Explain current sessions, overlaps, and completed-candle sweeps or breakouts around previous session highs/lows. "
        "Review only supplied recent headlines and explain possible gold/USD relevance without "
        "asserting causation. If no headlines exist, say news context is unavailable. Review only "
        "events supplied under economic_calendar; treat them as upcoming only when calendar status "
        "is READY and their timestamp is in the future. Prioritize USD high/medium-impact events and "
        "explain event risk cautiously. Never invent missing release times or events. If the calendar "
        "is unavailable or has no upcoming events, state that clearly. Never invent "
        "missing prices, indicators, candle patterns, SMC events, timeframe readings, news, DXY, "
        "or yields. Do not claim a backtest or profitability. Explain conflicts and uncertainty. "
        "The deterministic_decision and projected_levels are read-only facts: do not approve, "
        "reverse, upgrade, or replace them. If deterministic_decision is WAIT, state that no "
        "trade is confirmed even if a strategy candidate exists. If it is BUY or SELL, treat "
        "that as the engine's output, not your own instruction. Do not produce new price levels. "
        "This is analysis only; no broker execution."
    )

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, timeout=12.0, max_retries=0)
        response = client.responses.create(
            model=os.getenv("OPENAI_MODEL", "gpt-5.4-mini"),
            instructions=instructions,
            input=json.dumps(facts, separators=(",", ":"), default=str),
            text={
                "format": {
                    "type": "json_schema",
                    "name": "market_research_brain",
                    "strict": True,
                    "schema": BRAIN_SCHEMA,
                }
            },
            max_output_tokens=1000,
        )
        raw = (response.output_text or "").strip()
        if not raw:
            raise ValueError("OpenAI returned an empty research response.")
        brain = json.loads(raw)

        # Validate strategy against actual candidates. A model cannot add a strategy.
        strategy_view = brain.get("strategy_view")
        if strategy_view not in candidates and strategy_view != "WAIT_FOR_CONFIRMATION":
            brain["strategy_view"] = "WAIT_FOR_CONFIRMATION"
            brain["strategy_reason"] = (
                "The AI-selected strategy was not among the strategies supported by the "
                "deterministic engine, so it was rejected."
            )
        if not candidates:
            brain["strategy_view"] = "WAIT_FOR_CONFIRMATION"
        if result.get("decision") == "WAIT":
            brain["risk_flags"] = list(brain.get("risk_flags", []))
            brain["risk_flags"].append(
                "The deterministic engine is WAIT; no entry, stop or target is authorized."
            )

        commentary = (
            f"{brain['market_read']} Strategy assessment: "
            f"{brain['strategy_view'].replace('_', ' ')}. {brain['strategy_reason']}"
        )
        return attach_trade_reading({
            **result,
            "ai_status": "READY",
            "ai_commentary": commentary,
            "brain_research": brain,
            "brain_strategy_view": brain["strategy_view"],
        }, mode)
    except Exception as exc:
        message = str(exc).lower()
        status = (
            "CREDITS_EXHAUSTED"
            if any(token in message for token in ("insufficient_quota", "billing", "credits"))
            else "UNAVAILABLE"
        )
        return attach_trade_reading({
            **result,
            "ai_status": status,
            "ai_commentary": (
                "AI research is unavailable. The deterministic Python decision and levels "
                "remain unchanged; no AI forecast was generated."
            ),
            "brain_research": None,
        }, mode)
