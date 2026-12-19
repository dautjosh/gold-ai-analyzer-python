"""Optional AI commentary constrained to verified engine outputs; never sets trade levels."""
from __future__ import annotations
import json
import os


def add_ai_commentary(result: dict, symbol: str, timeframe: str, mode: str) -> dict:
    api_key=os.getenv("OPENAI_API_KEY","").strip()
    if not api_key:
        return {**result,"ai_status":"UNAVAILABLE","ai_commentary":"OpenAI is not configured. Showing deterministic Python research only."}
    try:
        from openai import OpenAI
        # Keep optional commentary from holding the dashboard refresh open.
        client=OpenAI(api_key=api_key, timeout=12.0, max_retries=0)
        facts={"symbol":symbol,"chart_timeframe":timeframe,"mode":mode,
               "decision":result.get("decision"),"selected_strategy":result.get("strategy"),
               "price":result.get("last_price"),"rsi":result.get("rsi"),"atr":result.get("atr"),
               "regime":result.get("market_regime"),"timeframe_read":result.get("timeframe_read"),
               "confirmed_patterns":result.get("patterns",[]),
               "confirmations":result.get("confirmations",[]),
               "missing_confirmations":result.get("missing_confirmations",[]),
               "reason":result.get("reason")}
        completion=client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL","gpt-5.4-mini"),
            messages=[
                {"role":"system","content":"You are a cautious market research explainer. Analyze only the JSON facts supplied. Do not invent prices, indicators, news, macro data, patterns, or confirmations. Do not change the deterministic decision, strategy, entry, stop or targets. If data is missing, say so. Explain uncertainty in 2-4 short sentences. This is analysis only, not financial advice or an instruction to trade."},
                {"role":"user","content":json.dumps(facts,default=str)}
            ],
            max_completion_tokens=240,
        )
        commentary=(completion.choices[0].message.content or "").strip()
        if not commentary:
            raise RuntimeError("The AI service returned an empty explanation.")
        return {**result,"ai_status":"READY","ai_commentary":commentary}
    except Exception as exc:
        message=str(exc).lower()
        status="CREDITS_EXHAUSTED" if "insufficient_quota" in message or "billing" in message or "credits" in message else "UNAVAILABLE"
        return {**result,"ai_status":status,"ai_commentary":"OpenAI research is unavailable. The deterministic Python result remains in use; no AI forecast was generated."}
