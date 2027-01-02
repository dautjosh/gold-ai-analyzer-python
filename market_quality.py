"""OHLCV integrity and market-session-aware freshness checks."""
from __future__ import annotations

from datetime import timedelta
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

DURATIONS = {
    "1min": timedelta(minutes=1), "5min": timedelta(minutes=5),
    "15min": timedelta(minutes=15), "30min": timedelta(minutes=30),
    "1h": timedelta(hours=1), "4h": timedelta(hours=4),
    "1day": timedelta(days=1), "1week": timedelta(days=7),
}
FRESHNESS_LIMITS = {
    "1min": timedelta(minutes=20), "5min": timedelta(minutes=30),
    "15min": timedelta(minutes=60), "30min": timedelta(minutes=90),
    "1h": timedelta(hours=3), "4h": timedelta(hours=12),
    "1day": timedelta(days=3), "1week": timedelta(days=10),
}
GOLD_WEEKEND_GRACE = timedelta(hours=72)


def _gold_market_open(ts: pd.Timestamp) -> bool:
    """Approximate global spot-gold dealing hours using New York local time."""
    local = ts.to_pydatetime().astimezone(ZoneInfo("America/New_York"))
    weekday = local.weekday()  # Monday=0, Sunday=6
    minute = local.hour * 60 + local.minute
    if weekday == 5:  # Saturday
        return False
    if weekday == 6 and minute < 18 * 60:  # Sunday opens around 18:00 New York time
        return False
    if weekday == 4 and minute >= 17 * 60:  # Friday close around 17:00 New York time
        return False
    if 17 * 60 <= minute < 18 * 60:  # daily maintenance/rollover break
        return False
    return True


def _active_elapsed(start: pd.Timestamp, end: pd.Timestamp, symbol: str) -> pd.Timedelta:
    wall = end - start
    if symbol != "XAU/USD" or wall <= pd.Timedelta(0):
        return wall
    # Estimate elapsed tradable time, excluding known gold weekend and rollover closures.
    samples = pd.date_range(start, end, freq="5min", inclusive="left")
    if len(samples) == 0:
        return pd.Timedelta(0)
    open_fraction = sum(_gold_market_open(ts) for ts in samples) / len(samples)
    return wall * open_fraction


def assess_candles(frame: pd.DataFrame, interval: str, now=None, symbol: str = "XAU/USD") -> dict:
    """Return OHLCV diagnostics without treating scheduled market closures as missing bars."""
    if interval not in DURATIONS:
        raise ValueError(f"Unsupported quality interval: {interval}")
    now = pd.Timestamp(now or pd.Timestamp.now(tz="UTC"))
    if now.tzinfo is None:
        now = now.tz_localize("UTC")
    else:
        now = now.tz_convert("UTC")
    issues, warnings = [], []
    required = ["datetime", "open", "high", "low", "close", "volume"]
    missing = [c for c in required if c not in frame.columns]
    if missing:
        issues.append("Missing columns: " + ", ".join(missing))
        return {"status":"INVALID","trade_eligible":False,"issues":issues,"warnings":warnings,
                "bars":0,"latest_candle":None,"age_seconds":None,"gap_count":0}
    if frame.empty:
        return {"status":"INVALID","trade_eligible":False,"issues":["No candles returned."],
                "warnings":warnings,"bars":0,"latest_candle":None,"age_seconds":None,"gap_count":0}

    x=frame.copy()
    x["datetime"]=pd.to_datetime(x["datetime"],utc=True,errors="coerce")
    for col in ("open","high","low","close","volume"):
        x[col]=pd.to_numeric(x[col],errors="coerce")
    numeric=x[["open","high","low","close","volume"]].to_numpy(dtype=float)
    if x["datetime"].isna().any() or not np.isfinite(numeric).all():
        issues.append("One or more timestamps or OHLCV values are missing or non-finite.")
    if x["datetime"].duplicated().any():
        issues.append("Duplicate candle timestamps detected.")
    if not x["datetime"].is_monotonic_increasing:
        issues.append("Candle timestamps are not in ascending order.")
    valid=x.dropna(subset=required)
    if not valid.empty:
        bad=((valid.high < valid[["open","close","low"]].max(axis=1)) |
             (valid.low > valid[["open","close","high"]].min(axis=1)) |
             (valid.high < valid.low) | (valid.volume < 0) |
             (valid[["open","high","low","close"]] <= 0).any(axis=1))
        if bad.any():
            issues.append(f"{int(bad.sum())} candle(s) violate OHLC/volume bounds.")
        if (valid.datetime > now + pd.Timedelta(minutes=2)).any():
            issues.append(f"{int((valid.datetime > now + pd.Timedelta(minutes=2)).sum())} candle(s) have future timestamps.")

    ordered=x.dropna(subset=["datetime"]).sort_values("datetime")
    step=pd.Timedelta(DURATIONS[interval])
    gap_count=0
    missing_candle_opens=[]
    gap_details=[]
    # Check each expected candle-open timestamp against the actual market
    # schedule. This avoids counting the known daily rollover and weekend
    # closures as missing bars, while identifying the exact missing opens.
    for i in range(1,len(ordered)):
        previous=pd.Timestamp(ordered.datetime.iloc[i-1])
        current=pd.Timestamp(ordered.datetime.iloc[i])
        candidate=previous+step
        pair_missing=[]
        guard=0
        while candidate < current and guard < 5000:
            market_expected = symbol != "XAU/USD" or _gold_market_open(candidate)
            if market_expected:
                pair_missing.append(candidate)
            candidate += step
            guard += 1
        if pair_missing:
            gap_count += 1
            missing_candle_opens.extend(pair_missing)
            gap_details.append({
                "after": previous.isoformat(),
                "before": current.isoformat(),
                "missing_count": len(pair_missing),
                "missing_opens": [stamp.isoformat() for stamp in pair_missing[:12]],
            })
    missing_candle_count=len(missing_candle_opens)
    # Historical gaps remain visible as warnings, but only recent gaps block
    # fresh trade permission. This prevents an old holiday/provider outage from
    # disabling an otherwise current chart indefinitely.
    recent_cutoff = now - max(FRESHNESS_LIMITS[interval] * 2, step * 3)
    # A long historical outage can contain missing opens close to the present
    # even when fresh candles have since resumed. Only a short gap episode
    # close to the latest completed candle is treated as a current data issue.
    recent_gap_count = sum(
        detail["missing_count"]
        for detail in gap_details
        if detail["missing_count"] <= 2
        and pd.Timestamp(detail["before"]) >= recent_cutoff
    )
    if gap_count:
        preview=", ".join(stamp.isoformat() for stamp in missing_candle_opens[:5])
        suffix=" ..." if missing_candle_count>5 else ""
        warnings.append(
            f"{missing_candle_count} expected candle(s) missing across {gap_count} gap(s); "
            f"first missing open(s): {preview}{suffix}. No candles were fabricated."
        )

    latest=ordered.datetime.iloc[-1] if not ordered.empty else None
    candle_close = latest + pd.Timedelta(DURATIONS[interval]) if latest is not None else None
    age=max(0.0,(now-candle_close).total_seconds()) if candle_close is not None else None
    stale=age is None or age > FRESHNESS_LIMITS[interval].total_seconds()
    market_closed=False
    if symbol=="XAU/USD" and candle_close is not None and not _gold_market_open(now):
        local_now=now.to_pydatetime().astimezone(ZoneInfo("America/New_York"))
        weekday=local_now.weekday()
        minute=local_now.hour*60+local_now.minute
        if weekday in (4,5,6) and (weekday in (4,5) or minute<18*60):
            days_since_friday=(weekday-4)%7
            friday_date=local_now.date()-timedelta(days=days_since_friday)
            friday_close=pd.Timestamp(friday_date).tz_localize("America/New_York")+pd.Timedelta(hours=17)
            friday_close=friday_close.tz_convert("UTC")
            # A weekend pause is expected only if the last candle actually reached Friday's close.
            near_friday_close=abs((friday_close-candle_close).total_seconds()) <= 4*3600
            market_closed=near_friday_close and now-candle_close <= pd.Timedelta(GOLD_WEEKEND_GRACE)
        elif 17*60 <= minute < 18*60:
            # Allow the known daily rollover, but do not mask hours of missing data.
            market_closed=age is not None and age <= FRESHNESS_LIMITS[interval].total_seconds()+3600
    if market_closed:
        stale=False
        warnings.append("Gold market is currently in its scheduled weekend or daily closure; the last completed candle is retained.")
    elif stale:
        warnings.append("Latest completed candle is older than the freshness limit for this timeframe.")

    status="INVALID" if issues else "MARKET_CLOSED" if market_closed else "STALE" if stale else "WARN" if warnings else "GOOD"
    # An unexplained intraday gap is acceptable for context, but not for fresh trade levels.
    trade_eligible = not issues and not stale and not market_closed and recent_gap_count == 0
    return {"status":status,"trade_eligible":trade_eligible,
            "issues":issues,"warnings":warnings,"bars":int(len(frame)),
            "latest_candle":latest.isoformat() if latest is not None else None,
            "latest_candle_open":latest.isoformat() if latest is not None else None,
            "expected_candle_close":candle_close.isoformat() if candle_close is not None else None,
            "age_seconds":round(age,1) if age is not None else None,
            "gap_count":gap_count,"recent_gap_count":recent_gap_count,
            "missing_candle_count":missing_candle_count,
            "gap_details":gap_details[:20],
            "missing_candle_opens":[stamp.isoformat() for stamp in missing_candle_opens[:50]],
            "interval":interval,"symbol":symbol,"market_closed":market_closed}
