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
    """Use weighted, mode-aware confirmation without demanding perfect alignment."""
    if set(scans)!=set(INTERVALS):
        reason="The complete timeframe scan is unavailable."
        return False,reason,["Refresh to obtain D1, H4, H1, M30, M15 and M5 readings."]
    if any(v not in ("BULLISH","BEARISH","NEUTRAL") for v in scans.values()):
        reason="At least one timeframe has insufficient or invalid data."
        return False,reason,["Refresh the missing timeframe; no directional levels are issued."]

    direction="BULLISH" if decision=="BUY" else "BEARISH"
    opposite="BEARISH" if direction=="BULLISH" else "BULLISH"
    macro=[scans[k] for k in ("D1","H4","H1")]
    setup=[scans[k] for k in ("M30","M15")]
    macro_aligned=sum(v==direction for v in macro)
    setup_aligned=sum(v==direction for v in setup)
    macro_opposed=sum(v==opposite for v in macro)

    if mode=="SCALP":
        # Scalps still need a real M5 trigger; neutral higher frames are acceptable.
        ok=macro_aligned>=1 and setup_aligned>=1 and scans["M5"]==direction
        if ok:
            return True,"Scalp confirmation passed: higher-timeframe context, setup timeframe and M5 trigger align.",[]
        missing=[]
        if macro_aligned<1: missing.append("At least one of D1/H4/H1 must support the direction.")
        if setup_aligned<1: missing.append("At least one of M30/M15 must support the direction.")
        if scans["M5"]!=direction: missing.append(f"M5 trigger is {scans['M5']}; waiting for {direction}.")
        return False,"Scalp setup is developing, but its entry trigger is not confirmed.",missing

    # Swing trades use a broader context: one aligned macro frame and one
    # aligned setup frame are enough; neutral frames do not count against it.
    # Two or more opposing macro frames remain a hard conflict.
    ok=macro_aligned>=1 and setup_aligned>=1 and macro_opposed<2
    if ok:
        return True,"Swing confirmation passed: at least one higher timeframe and one M30/M15 setup timeframe align.",[]
    missing=[]
    if macro_aligned<1: missing.append("Waiting for at least one aligned D1/H4/H1 timeframe.")
    if setup_aligned<1: missing.append("Waiting for M30 or M15 to confirm the setup direction.")
    if macro_opposed>=2: missing.append("Two or more higher timeframes oppose the proposed direction.")
    return False,"Swing setup is developing; confirmation is incomplete.",missing
