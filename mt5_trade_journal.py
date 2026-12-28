"""Manual journal of completed MT5 trades; kept separate from feed-observed signals."""
from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timezone

DB_PATH = os.getenv("FORWARD_JOURNAL_PATH", "/tmp/gold_ai_forward_journal.sqlite3")


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mt5_trades (
            trade_id TEXT PRIMARY KEY,
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),
            entry_price REAL NOT NULL,
            exit_price REAL NOT NULL,
            lot_size REAL NOT NULL,
            realized_pnl REAL NOT NULL,
            strategy TEXT,
            closed_at TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        )
    """)
    return conn


def record_closed_trade(*, timeframe, side, entry_price, exit_price, lot_size,
                        realized_pnl, strategy="", symbol="XAU/USD"):
    timeframe = str(timeframe).upper().strip()
    side = str(side).upper().strip()
    if timeframe not in {"M1", "M5", "M15", "M30", "H1", "H4", "D1"}:
        raise ValueError("Choose a supported timeframe.")
    if side not in {"BUY", "SELL"}:
        raise ValueError("Side must be BUY or SELL.")
    entry, exit_, lots, pnl = map(float, (entry_price, exit_price, lot_size, realized_pnl))
    if not all(map(lambda v: v == v and abs(v) != float("inf"), (entry, exit_, lots, pnl))):
        raise ValueError("Enter valid finite numbers.")
    if entry <= 0 or exit_ <= 0 or lots <= 0:
        raise ValueError("Entry, exit and lot size must be greater than zero.")
    now = datetime.now(timezone.utc).isoformat()
    trade_id = str(uuid.uuid4())
    with _connect() as conn:
        conn.execute(
            """INSERT INTO mt5_trades
            (trade_id,symbol,timeframe,side,entry_price,exit_price,lot_size,
             realized_pnl,strategy,closed_at,recorded_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (trade_id, symbol, timeframe, side, entry, exit_, lots, pnl,
             str(strategy or "").strip()[:80], now, now),
        )
    return trade_id


def trade_summary(symbol="XAU/USD"):
    with _connect() as conn:
        rows = conn.execute(
            """SELECT timeframe,side,strategy,realized_pnl FROM mt5_trades
               WHERE symbol=? ORDER BY recorded_at DESC""", (symbol,)
        ).fetchall()
    total = len(rows)
    wins = sum(float(r["realized_pnl"]) > 0 for r in rows)
    losses = sum(float(r["realized_pnl"]) < 0 for r in rows)
    net = sum(float(r["realized_pnl"]) for r in rows)
    groups = {}
    for row in rows:
        key = f'{row["timeframe"]} • {row["side"]} • {row["strategy"] or "Strategy not recorded"}'
        item = groups.setdefault(key, {"trades": 0, "wins": 0, "net_pnl": 0.0})
        item["trades"] += 1
        item["wins"] += int(float(row["realized_pnl"]) > 0)
        item["net_pnl"] += float(row["realized_pnl"])
    return {
        "total_trades": total, "wins": wins, "losses": losses,
        "win_rate_pct": round(wins * 100 / total, 1) if total else None,
        "net_pnl": round(net, 2),
        "by_setup": {k: {**v, "net_pnl": round(v["net_pnl"], 2)} for k, v in groups.items()},
        "note": "Manually entered closed MT5 trades and realized P&L. Separate from SiftingIO signal observations; not independently verified against broker history."
    }
