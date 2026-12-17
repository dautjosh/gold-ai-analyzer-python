"""Server-side Twelve Data access. API keys are never sent to the browser."""
from __future__ import annotations

import os
import requests
import pandas as pd
import time

_CACHE: dict[tuple[str, str, int], tuple[float, pd.DataFrame]] = {}
_CACHE_TTL_SECONDS = 60

BASE_URL = "https://api.twelvedata.com/time_series"


class MarketDataError(RuntimeError):
    pass


def fetch_candles(symbol: str = "XAU/USD", interval: str = "15min", outputsize: int = 300) -> pd.DataFrame:
    cache_key = (symbol, interval, outputsize)
    cached = _CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < _CACHE_TTL_SECONDS:
        return cached[1].copy()
    api_key = os.getenv("TWELVE_DATA_API_KEY", "").strip()
    if not api_key:
        raise MarketDataError("TWELVE_DATA_API_KEY is not configured on the Python host.")
    response = requests.get(
        BASE_URL,
        params={"symbol": symbol, "interval": interval, "outputsize": min(max(outputsize, 50), 500),
                "apikey": api_key, "format": "JSON", "timezone": "UTC"},
        timeout=25,
    )
    response.raise_for_status()
    payload = response.json()
    if "values" not in payload:
        message = payload.get("message") or payload.get("code") or "No candle data returned."
        raise MarketDataError(str(message))
    frame = pd.DataFrame(payload["values"])
    for column in ("open", "high", "low", "close", "volume"):
        if column not in frame:
            frame[column] = 0
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["datetime"] = pd.to_datetime(frame["datetime"], utc=True, errors="coerce")
    frame = frame.dropna(subset=["datetime", "open", "high", "low", "close"])
    frame = frame.sort_values("datetime").drop_duplicates("datetime").reset_index(drop=True)
    # Provider timestamps mark candle opens. Exclude the still-forming final bar.
    duration = {"5min": pd.Timedelta(minutes=5), "15min": pd.Timedelta(minutes=15),
                "30min": pd.Timedelta(minutes=30), "1h": pd.Timedelta(hours=1),
                "4h": pd.Timedelta(hours=4), "1day": pd.Timedelta(days=1)}.get(interval)
    if duration is None:
        raise MarketDataError("Unsupported interval: " + interval)
    now = pd.Timestamp.now(tz="UTC")
    frame = frame.loc[frame["datetime"] + duration <= now].reset_index(drop=True)
    if len(frame) < 50:
        raise MarketDataError(f"Only {len(frame)} valid candles received; at least 50 are required.")
    _CACHE[cache_key] = (time.monotonic(), frame.copy())
    return frame
