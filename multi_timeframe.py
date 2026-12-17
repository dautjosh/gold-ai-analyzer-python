"""Fresh six-timeframe context for independent scalp/swing confirmation."""
from __future__ import annotations
from analysis_engine import add_indicators

INTERVALS={"D1":"1day","H4":"4h","H1":"1h","M30":"30min","M15":"15min","M5":"5min"}


def read_timeframe(df):
    x=add_indicators(df); last=x.iloc[-1]
    if last.ema50>last.ema200 and last.close>last.ema20: direction="BULLISH"
    elif last.ema50<last.ema200 and last.close<last.ema20: direction="BEARISH"
    else: direction="NEUTRAL"
    return direction


def confirm_timeframes(scans: dict, decision: str, mode: str) -> tuple[bool,str,list[str]]:
    if set(scans)!=set(INTERVALS): return False,"Complete six-timeframe scan unavailable.",["Fresh D1/H4/H1, M30/M15 and M5 readings are required."]
    direction="BULLISH" if decision=="BUY" else "BEARISH"
    macro=[scans[k] for k in ("D1","H4","H1")]
    setup=[scans[k] for k in ("M30","M15")]
    if any(v is None for v in scans.values()): return False,"At least one timeframe has insufficient data.",["Refresh the missing timeframe."]
    if mode=="SCALP":
        ok=sum(v==direction for v in macro)>=1 and sum(v==direction for v in setup)>=1 and scans["M5"]==direction and not any(v not in (direction,"NEUTRAL") for v in macro)
        reason="Scalping requires one aligned higher timeframe, one aligned setup timeframe and an aligned M5 trigger."
    else:
        ok=sum(v==direction for v in macro)>=2 and sum(v==direction for v in setup)>=1 and not any(v not in (direction,"NEUTRAL") for v in macro)
        reason="Swing requires two aligned higher timeframes and one aligned M30/M15 setup timeframe."
    return ok,("Six-timeframe confirmation passed." if ok else reason),([] if ok else [reason])
