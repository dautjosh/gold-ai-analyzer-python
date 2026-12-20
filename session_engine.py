"""Forex trading-session ranges and liquidity context.

Session windows use IANA time zones so London/New York daylight-saving changes
are handled by zoneinfo. Ranges are derived only from supplied completed M15 bars.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

SESSIONS = {
    "ASIA": {"zone": "UTC", "start": time(0, 0), "end": time(8, 0), "label": "Asia range"},
    "TOKYO": {"zone": "Asia/Tokyo", "start": time(9, 0), "end": time(18, 0), "label": "Tokyo active session"},
    "LONDON": {"zone": "Europe/London", "start": time(8, 0), "end": time(17, 0), "label": "London session"},
    "NEW_YORK": {"zone": "America/New_York", "start": time(8, 0), "end": time(17, 0), "label": "New York session"},
}


def _window(session: dict, day: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    zone = ZoneInfo(session["zone"])
    start = pd.Timestamp(datetime.combine(day, session["start"], tzinfo=zone)).tz_convert("UTC")
    end = pd.Timestamp(datetime.combine(day, session["end"], tzinfo=zone)).tz_convert("UTC")
    return start, end


def _range_for_day(frame: pd.DataFrame, session: dict, day: date, now: pd.Timestamp) -> dict | None:
    start, end = _window(session, day)
    bars = frame[(frame["datetime"] >= start) & (frame["datetime"] < min(end, now))]
    if bars.empty:
        return None

    # A session range is trusted only when the feed covers its opening boundary.
    first = pd.Timestamp(bars["datetime"].iloc[0])
    if first > start + pd.Timedelta(minutes=20):
        return {"status": "INCOMPLETE", "reason": "The available candles do not cover the session open."}

    complete = now >= end
    if complete:
        last = pd.Timestamp(bars["datetime"].iloc[-1])
        if last + pd.Timedelta(minutes=15) < end - pd.Timedelta(minutes=15):
            return {"status": "INCOMPLETE", "reason": "The available candles do not cover the full session."}

    return {
        "status": "COMPLETE" if complete else "ACTIVE",
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "high": float(bars["high"].max()),
        "low": float(bars["low"].min()),
        "bars": int(len(bars)),
        "date": day.isoformat(),
    }


def build_session_context(m15: pd.DataFrame, last_price: float | None = None,
                          atr: float | None = None, now: datetime | None = None) -> dict:
    """Return active/most-recent session ranges and price interaction context."""
    if m15 is None or m15.empty or "datetime" not in m15:
        return {"status": "UNAVAILABLE", "reason": "M15 session candles are unavailable.", "sessions": {}}

    frame = m15.copy()
    frame["datetime"] = pd.to_datetime(frame["datetime"], utc=True, errors="coerce")
    for col in ("high", "low"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame = frame.dropna(subset=["datetime", "high", "low"]).sort_values("datetime")
    if frame.empty:
        return {"status": "UNAVAILABLE", "reason": "No valid completed M15 candles for session analysis.", "sessions": {}}

    current = pd.Timestamp(now or datetime.now(tz=ZoneInfo("UTC")))
    if current.tzinfo is None:
        current = current.tz_localize("UTC")
    else:
        current = current.tz_convert("UTC")

    output = {}
    active_names = []
    for name, session in SESSIONS.items():
        local_today = current.tz_convert(ZoneInfo(session["zone"])).date()
        primary = None
        previous_complete = None
        incomplete = None
        for offset in range(0, 5):
            day = local_today - timedelta(days=offset)
            candidate = _range_for_day(frame, session, day, current)
            if not candidate:
                continue
            status = candidate.get("status")
            if status == "INCOMPLETE":
                if incomplete is None:
                    incomplete = candidate
                if offset == 0 and primary is None:
                    primary = candidate
            elif status in ("ACTIVE", "COMPLETE"):
                if primary is None:
                    primary = candidate
                elif status == "COMPLETE" and previous_complete is None:
                    previous_complete = candidate
            if primary is not None and previous_complete is not None:
                break
        chosen = primary or incomplete or {
            "status": "UNAVAILABLE",
            "reason": "Not enough M15 history to calculate this session range.",
        }
        if previous_complete:
            chosen["previous_completed"] = previous_complete
        output[name] = chosen
        if chosen.get("status") == "ACTIVE":
            active_names.append(name)

    # Compare live price to the most recent completed session boundaries.
    interactions = []
    if last_price is not None:
        for name, item in output.items():
            reference = item.get("previous_completed")
            if reference is None and item.get("status") == "COMPLETE":
                reference = item
            if not reference or reference.get("status") != "COMPLETE":
                continue
            high, low = reference["high"], reference["low"]
            near = max(float(atr or 0) * 0.15, abs(float(last_price)) * 0.00015)
            recent = frame.iloc[-1]
            candle_high = float(recent["high"])
            candle_low = float(recent["low"])
            candle_close = float(recent["close"]) if "close" in recent else float(last_price)
            if candle_high > high and candle_close < high:
                state = "SWEEP_ABOVE_PREVIOUS_HIGH"
            elif candle_low < low and candle_close > low:
                state = "SWEEP_BELOW_PREVIOUS_LOW"
            elif candle_close > high:
                state = "BREAKOUT_ABOVE_PREVIOUS_HIGH"
            elif candle_close < low:
                state = "BREAKDOWN_BELOW_PREVIOUS_LOW"
            elif high - last_price <= near:
                state = "NEAR_PREVIOUS_HIGH"
            elif last_price - low <= near:
                state = "NEAR_PREVIOUS_LOW"
            else:
                state = "INSIDE_PREVIOUS_RANGE"
            interactions.append({"session": name, "state": state, "high": high, "low": low, "last_candle_high": candle_high, "last_candle_low": candle_low, "last_candle_close": candle_close})

    overlaps = []
    if "LONDON" in active_names and "NEW_YORK" in active_names:
        overlaps.append("LONDON_NEW_YORK")
    if "ASIA" in active_names and "TOKYO" in active_names:
        overlaps.append("ASIA_TOKYO")

    return {
        "status": "READY" if any(x.get("status") in ("ACTIVE", "COMPLETE") for x in output.values()) else "INCOMPLETE",
        "timezone_note": "Session times use UTC, Asia/Tokyo, Europe/London and America/New_York with daylight-saving adjustments.",
        "active_sessions": active_names,
        "overlaps": overlaps,
        "sessions": output,
        "price_interactions": interactions,
        "method": "Ranges use completed M15 OHLC candles only. INCOMPLETE ranges must not be treated as confirmed highs/lows. Active sessions are compared with the latest completed session range when available.",
    }
