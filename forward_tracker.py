"""Observed market-level outcomes for live analyzer signals; never broker fills."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import pandas as pd

DB_PATH = os.getenv("FORWARD_JOURNAL_PATH", "/tmp/gold_ai_forward_journal.sqlite3")
TERMINAL = ("TARGET_TOUCHED", "STOP_TOUCHED", "AMBIGUOUS")


@contextmanager
def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=5)
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS signals (
            signal_id TEXT PRIMARY KEY, symbol TEXT, timeframe TEXT, candle_time TEXT,
            side TEXT, strategy TEXT, entry_low REAL, entry_high REAL, stop REAL, target REAL,
            status TEXT, outcome TEXT, exit_price REAL, recorded_at TEXT, resolved_at TEXT,
            target2 REAL, target3 REAL, tp1_touched_at TEXT, tp2_touched_at TEXT, tp3_touched_at TEXT
        )""")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(signals)")}
        migrations = {
            "entry_touched_at": "TEXT", "target2": "REAL", "target3": "REAL",
            "tp1_touched_at": "TEXT", "tp2_touched_at": "TEXT", "tp3_touched_at": "TEXT",
        }
        for name, sql_type in migrations.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE signals ADD COLUMN {name} {sql_type}")
        # Previous journal rows used assumed entry fills and stop-first OHLC resolution.
        # Keep them visible for audit, but exclude them from observed-market statistics.
        conn.execute(
            """UPDATE signals
               SET status='LEGACY_UNVERIFIED',
                   outcome=CASE
                       WHEN UPPER(status) IN ('WIN','LOSS')
                           THEN 'LEGACY_SIMULATED_' || UPPER(status)
                       ELSE 'LEGACY_SIMULATED'
                   END
               WHERE UPPER(status) IN ('CLOSED','WIN','LOSS')"""
        )
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_signal(symbol: str, timeframe: str, candle_time: str, result: dict) -> bool:
    if result.get("decision") not in ("BUY", "SELL"):
        return False
    required = ("entry_low", "entry_high", "stop_loss", "tp1")
    if any(result.get(key) is None for key in required):
        return False
    try:
        low, high, stop, target = (float(result[key]) for key in required)
    except (TypeError, ValueError):
        return False
    if not all(pd.notna(value) for value in (low, high, stop, target)) or low > high:
        return False

    side = result["decision"]
    strategy = str(result.get("strategy", "UNSPECIFIED"))
    try:
        target2 = float(result["tp2"]) if result.get("tp2") is not None else None
        target3 = float(result["tp3"]) if result.get("tp3") is not None else None
    except (TypeError, ValueError):
        return False
    signal_id = "|".join((symbol, timeframe, str(candle_time), side, strategy))
    with _connect() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO signals
            (signal_id,symbol,timeframe,candle_time,side,strategy,entry_low,entry_high,
             stop,target,status,outcome,exit_price,recorded_at,resolved_at,target2,target3)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (signal_id, symbol, timeframe, str(candle_time), side, strategy, low, high,
             stop, target, "OPEN", None, None, datetime.now(timezone.utc).isoformat(), None,
             target2, target3),
        )
    return True


def _bar_time(value):
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.tz_convert("UTC")


def update_outcomes(symbol: str, timeframe: str, candles) -> int:
    """Observe completed bars after entry-zone contact; track each target separately."""
    if candles is None or candles.empty:
        return 0

    resolved = 0
    with _connect() as conn:
        rows = conn.execute(
            """SELECT signal_id,candle_time,side,entry_low,entry_high,stop,target,status,
                      target2,target3,tp1_touched_at,tp2_touched_at,tp3_touched_at
               FROM signals
               WHERE symbol=? AND timeframe=?
                 AND status IN ('OPEN','ENTRY_TOUCHED','TARGET1_TOUCHED','TARGET2_TOUCHED')""",
            (symbol, timeframe),
        ).fetchall()

        for row in rows:
            (signal_id, signal_time, side, entry_low, entry_high, stop, target, status,
             target2, target3, tp1_at, tp2_at, tp3_at) = row
            signal_stamp = _bar_time(signal_time)
            levels = [float(target), float(target2) if target2 is not None else None,
                      float(target3) if target3 is not None else None]
            touched_before = [tp1_at is not None, tp2_at is not None, tp3_at is not None]
            for _, bar in candles.iterrows():
                bar_stamp = _bar_time(bar["datetime"])
                if bar_stamp <= signal_stamp:
                    continue
                bar_low, bar_high = float(bar["low"]), float(bar["high"])

                if status == "OPEN":
                    entry_hit = bar_low <= float(entry_high) and bar_high >= float(entry_low)
                    if not entry_hit:
                        continue
                    stop_hit = bar_low <= float(stop) if side == "BUY" else bar_high >= float(stop)
                    first_target_hit = (bar_high >= levels[0] if side == "BUY" else bar_low <= levels[0])
                    if stop_hit or first_target_hit:
                        conn.execute(
                            """UPDATE signals SET status='AMBIGUOUS',outcome='AMBIGUOUS',
                               resolved_at=? WHERE signal_id=?""",
                            (datetime.now(timezone.utc).isoformat(), signal_id),
                        )
                        resolved += 1
                        break
                    conn.execute(
                        "UPDATE signals SET status='ENTRY_TOUCHED',entry_touched_at=? WHERE signal_id=?",
                        (bar_stamp.isoformat(), signal_id),
                    )
                    status = "ENTRY_TOUCHED"
                    continue

                stop_hit = bar_low <= float(stop) if side == "BUY" else bar_high >= float(stop)
                newly_hit = []
                for index, level in enumerate(levels):
                    if level is None or touched_before[index]:
                        continue
                    level_hit = bar_high >= level if side == "BUY" else bar_low <= level
                    if level_hit:
                        newly_hit.append(index)
                if stop_hit and newly_hit:
                    conn.execute(
                        """UPDATE signals SET status='AMBIGUOUS',outcome='AMBIGUOUS',
                           resolved_at=? WHERE signal_id=?""",
                        (datetime.now(timezone.utc).isoformat(), signal_id),
                    )
                    resolved += 1
                    break
                if stop_hit:
                    prior = max((i + 1 for i, flag in enumerate(touched_before) if flag), default=0)
                    terminal = "STOP_AFTER_TP" + str(prior) if prior else "STOP_TOUCHED"
                    conn.execute(
                        "UPDATE signals SET status=?,outcome=?,exit_price=?,resolved_at=? WHERE signal_id=?",
                        (terminal, terminal, float(stop), datetime.now(timezone.utc).isoformat(), signal_id),
                    )
                    resolved += 1
                    break
                if newly_hit:
                    now = datetime.now(timezone.utc).isoformat()
                    updates = []
                    for index in newly_hit:
                        touched_before[index] = True
                        updates.extend([now])
                    assignments = []
                    params = []
                    for index in newly_hit:
                        assignments.append(f"tp{index+1}_touched_at=?")
                        params.append(now)
                    highest = max(newly_hit) + 1
                    # Legacy signals without TP2/TP3 remain terminal at TP1.
                    last_defined_target = max(i + 1 for i, level in enumerate(levels) if level is not None)
                    terminal = highest >= last_defined_target
                    new_status = "TARGET_TOUCHED" if terminal and highest == 1 else f"TARGET{highest}_TOUCHED"
                    assignments.extend(["status=?", "outcome=?"])
                    params.extend([new_status, new_status])
                    if terminal:
                        assignments.append("resolved_at=?")
                        params.append(now)
                        resolved += 1
                    params.append(signal_id)
                    conn.execute(
                        "UPDATE signals SET " + ",".join(assignments) + " WHERE signal_id=?",
                        tuple(params),
                    )
                    status = new_status
                    if terminal:
                        break
    return resolved


def performance_summary(symbol: str | None = None) -> dict:
    with _connect() as conn:
        query = """SELECT symbol,timeframe,side,strategy,status,outcome,
                          tp1_touched_at,tp2_touched_at,tp3_touched_at
                   FROM signals"""
        params = ()
        if symbol:
            query += " WHERE symbol=?"
            params = (symbol,)
        rows = conn.execute(query, params).fetchall()

    total = len(rows)
    unfilled = sum(row[4] == "OPEN" for row in rows)
    entry_open = sum(row[4] in ("ENTRY_TOUCHED", "TARGET1_TOUCHED", "TARGET2_TOUCHED") for row in rows)
    targets = sum(row[6] is not None or row[4] == "TARGET_TOUCHED" for row in rows)
    target2 = sum(row[7] is not None for row in rows)
    target3 = sum(row[8] is not None for row in rows)
    stops = sum(row[4] == "STOP_TOUCHED" for row in rows)
    stop_after_partial = sum(row[4] in ("STOP_AFTER_TP1", "STOP_AFTER_TP2") for row in rows)
    ambiguous = sum(row[4] == "AMBIGUOUS" for row in rows)
    legacy_unverified = sum(row[4] == "LEGACY_UNVERIFIED" for row in rows)
    resolved = targets + stops
    return {
        "total_signals": total,
        "unfilled_signals": unfilled,
        "open_signals": unfilled + entry_open,
        "entry_touched_open": entry_open,
        "target_touched": targets,
        "target2_touched": target2,
        "target3_touched": target3,
        "stop_touched": stops,
        "stop_after_partial": stop_after_partial,
        "ambiguous": ambiguous,
        "legacy_unverified": legacy_unverified,
        "resolved_signals": resolved,
        "observed_target_rate_pct": round(targets * 100 / resolved, 2) if resolved else None,
        "by_timeframe": _group(rows, 1),
        "by_strategy": _group(rows, 3),
        "note": (
            "Observed TP1/TP2/TP3 and stop touches in subsequent completed market candles from the configured feed. "
            "Signals are not broker orders or verified fills; OHLC data cannot prove intrabar execution or account P&L. "
            "Signals are counted only after price touches their entry zone. If stop and a new target are both touched "
            "in one candle, the result is marked ambiguous. A stop after a partial target is recorded separately."
        ),
    }


def _group(rows, index):
    buckets = {}
    for row in rows:
        key = row[index]
        bucket = buckets.setdefault(
            key, {"signals": 0, "unfilled": 0, "entry_open": 0, "targets": 0,
                  "target2": 0, "target3": 0, "stops": 0, "stop_after_partial": 0,
                  "ambiguous": 0, "legacy_unverified": 0},
        )
        bucket["signals"] += 1
        status = row[4]
        if status == "OPEN":
            bucket["unfilled"] += 1
        elif status in ("ENTRY_TOUCHED", "TARGET1_TOUCHED", "TARGET2_TOUCHED"):
            bucket["entry_open"] += 1
        if row[6] is not None or status == "TARGET_TOUCHED":
            bucket["targets"] += 1
        if row[7] is not None:
            bucket["target2"] += 1
        if row[8] is not None:
            bucket["target3"] += 1
        if status == "STOP_TOUCHED":
            bucket["stops"] += 1
        elif status in ("STOP_AFTER_TP1", "STOP_AFTER_TP2"):
            bucket["stop_after_partial"] += 1
        elif status == "AMBIGUOUS":
            bucket["ambiguous"] += 1
        elif status == "LEGACY_UNVERIFIED":
            bucket["legacy_unverified"] += 1
    for bucket in buckets.values():
        resolved = bucket["targets"] + bucket["stops"]
        bucket["resolved"] = resolved
        bucket["observed_target_rate_pct"] = (
            round(bucket["targets"] * 100 / resolved, 2) if resolved else None
        )
    return buckets
