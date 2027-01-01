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
            status TEXT, outcome TEXT, exit_price REAL, recorded_at TEXT, resolved_at TEXT
        )""")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(signals)")}
        if "entry_touched_at" not in columns:
            conn.execute("ALTER TABLE signals ADD COLUMN entry_touched_at TEXT")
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
    signal_id = "|".join((symbol, timeframe, str(candle_time), side, strategy))
    with _connect() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO signals
            (signal_id,symbol,timeframe,candle_time,side,strategy,entry_low,entry_high,
             stop,target,status,outcome,exit_price,recorded_at,resolved_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (signal_id, symbol, timeframe, str(candle_time), side, strategy, low, high,
             stop, target, "OPEN", None, None, datetime.now(timezone.utc).isoformat(), None),
        )
    return True


def _bar_time(value):
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.tz_convert("UTC")


def update_outcomes(symbol: str, timeframe: str, candles) -> int:
    """Observe completed candles after a signal; require entry-zone contact before outcome tracking."""
    if candles is None or candles.empty:
        return 0

    resolved = 0
    with _connect() as conn:
        rows = conn.execute(
            """SELECT signal_id,candle_time,side,strategy,entry_low,entry_high,stop,target,status
               FROM signals WHERE symbol=? AND timeframe=? AND status IN ('OPEN','ENTRY_TOUCHED')""",
            (symbol, timeframe),
        ).fetchall()

        for row in rows:
            signal_id, signal_time, side, strategy, entry_low, entry_high, stop, target, status = row
            signal_stamp = _bar_time(signal_time)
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
                    target_hit = bar_high >= float(target) if side == "BUY" else bar_low <= float(target)
                    if stop_hit or target_hit:
                        # OHLC cannot establish the intrabar sequence after entry contact.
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
                target_hit = bar_high >= float(target) if side == "BUY" else bar_low <= float(target)
                if stop_hit and target_hit:
                    outcome, exit_price = "AMBIGUOUS", None
                elif stop_hit:
                    outcome, exit_price = "STOP_TOUCHED", float(stop)
                elif target_hit:
                    outcome, exit_price = "TARGET_TOUCHED", float(target)
                else:
                    continue

                conn.execute(
                    """UPDATE signals SET status=?,outcome=?,exit_price=?,resolved_at=?
                       WHERE signal_id=?""",
                    (outcome, outcome, exit_price, datetime.now(timezone.utc).isoformat(), signal_id),
                )
                resolved += 1
                break
    return resolved


def performance_summary(symbol: str | None = None) -> dict:
    with _connect() as conn:
        query = """SELECT symbol,timeframe,side,strategy,status,outcome
                   FROM signals"""
        params = ()
        if symbol:
            query += " WHERE symbol=?"
            params = (symbol,)
        rows = conn.execute(query, params).fetchall()

    total = len(rows)
    unfilled = sum(row[4] == "OPEN" for row in rows)
    entry_open = sum(row[4] == "ENTRY_TOUCHED" for row in rows)
    targets = sum(row[4] == "TARGET_TOUCHED" for row in rows)
    stops = sum(row[4] == "STOP_TOUCHED" for row in rows)
    ambiguous = sum(row[4] == "AMBIGUOUS" for row in rows)
    legacy_unverified = sum(row[4] == "LEGACY_UNVERIFIED" for row in rows)
    resolved = targets + stops
    return {
        "total_signals": total,
        "unfilled_signals": unfilled,
        "open_signals": unfilled,  # backwards-compatible alias for older dashboard/tests
        "entry_touched_open": entry_open,
        "target_touched": targets,
        "stop_touched": stops,
        "ambiguous": ambiguous,
        "legacy_unverified": legacy_unverified,
        "resolved_signals": resolved,
        "observed_target_rate_pct": round(targets * 100 / resolved, 2) if resolved else None,
        "by_timeframe": _group(rows, 1),
        "by_strategy": _group(rows, 3),
        "note": (
            "Observed touches in subsequent completed market candles from the configured data feed. "
            "Signals are not broker orders or verified fills; OHLC data cannot prove intrabar execution "
            "or account P&L. Signals are counted as eligible only after price touches their entry zone. "
            "If stop and target are both touched in one candle, the result is marked ambiguous."
        ),
    }


def _group(rows, index):
    buckets = {}
    for row in rows:
        key = row[index]
        bucket = buckets.setdefault(
            key, {"signals": 0, "unfilled": 0, "entry_open": 0, "targets": 0,
                  "stops": 0, "ambiguous": 0, "legacy_unverified": 0},
        )
        bucket["signals"] += 1
        status = row[4]
        if status == "OPEN":
            bucket["unfilled"] += 1
        elif status == "ENTRY_TOUCHED":
            bucket["entry_open"] += 1
        elif status == "TARGET_TOUCHED":
            bucket["targets"] += 1
        elif status == "STOP_TOUCHED":
            bucket["stops"] += 1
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
