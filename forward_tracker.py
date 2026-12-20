"""Small SQLite forward-outcome journal; records research signals, never broker orders."""
from __future__ import annotations
import os, sqlite3
from contextlib import contextmanager
import pandas as pd
from datetime import datetime, timezone

DB_PATH=os.getenv("FORWARD_JOURNAL_PATH","/tmp/gold_ai_forward_journal.sqlite3")

@contextmanager
def _connect():
    conn=sqlite3.connect(DB_PATH,timeout=5)
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS signals (
            signal_id TEXT PRIMARY KEY, symbol TEXT, timeframe TEXT, candle_time TEXT,
            side TEXT, strategy TEXT, entry_low REAL, entry_high REAL, stop REAL, target REAL,
            status TEXT, outcome TEXT, exit_price REAL, recorded_at TEXT, resolved_at TEXT
        )""")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def record_signal(symbol: str, timeframe: str, candle_time: str, result: dict) -> bool:
    if result.get("decision") not in ("BUY","SELL") or any(result.get(k) is None for k in ("entry_low","entry_high","stop_loss","tp1")):
        return False
    signal_id="|".join((symbol,timeframe,str(candle_time),result["decision"],str(result.get("strategy",""))))
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO signals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (signal_id,symbol,timeframe,str(candle_time),result["decision"],result.get("strategy"),
           float(result["entry_low"]),float(result["entry_high"]),float(result["stop_loss"]),
           float(result["tp1"]),"OPEN",None,None,datetime.now(timezone.utc).isoformat(),None))
    return True

def update_outcomes(symbol: str, timeframe: str, candles) -> int:
    if candles is None or candles.empty: return 0
    latest=candles.iloc[-1]
    resolved=0
    with _connect() as conn:
        rows=conn.execute("SELECT signal_id,side,stop,target FROM signals WHERE symbol=? AND timeframe=? AND status='OPEN'",(symbol,timeframe)).fetchall()
        for signal_id,side,stop,target in rows:
            outcome=None; exit_price=None
            signal_time = datetime.fromisoformat(signal_id.split("|")[2].replace("Z", "+00:00"))
            for _,bar in candles.iterrows():
                bar_time = pd.Timestamp(bar.datetime).to_pydatetime()
                if bar_time <= signal_time: continue
                stop_hit = float(bar.low)<=stop if side=="BUY" else float(bar.high)>=stop
                target_hit = float(bar.high)>=target if side=="BUY" else float(bar.low)<=target
                if stop_hit:
                    outcome="LOSS"; exit_price=stop; break
                if target_hit:
                    outcome="WIN"; exit_price=target; break
            if outcome:
                conn.execute("UPDATE signals SET status='CLOSED',outcome=?,exit_price=?,resolved_at=? WHERE signal_id=?",
                  (outcome,exit_price,datetime.now(timezone.utc).isoformat(),signal_id))
                resolved+=1
    return resolved

def performance_summary(symbol: str | None=None) -> dict:
    with _connect() as conn:
        query="SELECT symbol,timeframe,side,strategy,status,outcome FROM signals"
        params=()
        if symbol: query+=" WHERE symbol=?"; params=(symbol,)
        rows=conn.execute(query,params).fetchall()
    closed=[r for r in rows if r[4]=="CLOSED"]
    wins=sum(r[5]=="WIN" for r in closed)
    return {"total_signals":len(rows),"open_signals":sum(r[4]=="OPEN" for r in rows),
            "closed_signals":len(closed),"wins":wins,"losses":len(closed)-wins,
            "win_rate_pct":round(wins*100/len(closed),2) if closed else None,
            "by_timeframe":_group(closed,1),"by_strategy":_group(closed,3),
            "note":"Forward outcomes are simulated from subsequent candle highs/lows, not actual broker fills. If stop and target touch in one candle, stop is counted first."}

def _group(rows,index):
    result={}
    for row in rows:
        key=row[index]; bucket=result.setdefault(key,{"closed":0,"wins":0,"losses":0})
        bucket["closed"]+=1; bucket["wins"]+=row[5]=="WIN"; bucket["losses"]+=row[5]=="LOSS"
    for bucket in result.values():
        bucket["win_rate_pct"]=round(bucket["wins"]*100/bucket["closed"],2) if bucket["closed"] else None
    return result
