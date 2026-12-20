"""Server-side SiftingIO market data access. API keys never reach the browser."""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

from market_quality import assess_candles, _gold_market_open

import pandas as pd
import requests

BASE_URL = "https://api.sifting.io/v1/hist"
INTERVALS = {
    "1min": ("1m", timedelta(minutes=1)),
    "5min": ("1m", timedelta(minutes=5)),
    "15min": ("15m", timedelta(minutes=15)),
    "30min": ("30m", timedelta(minutes=30)),
    "1h": ("1h", timedelta(hours=1)),
    # SiftingIO has no native 4h interval; 4h candles are aggregated from 1h bars.
    "4h": ("1h", timedelta(hours=4)),
    "1day": ("1d", timedelta(days=1)),
}
SYMBOLS = {
    "XAU/USD": ("commodities", "XAUUSD"),
    "BTC/USD": ("crypto", "BTCUSD"),
}

_CACHE: dict[tuple[str, str, int], tuple[float, pd.DataFrame]] = {}
_CACHE_TTL_SECONDS = 90


class MarketDataError(RuntimeError):
    pass


def _route_for_symbol(symbol: str) -> tuple[str, str]:
    try:
        return SYMBOLS[symbol]
    except KeyError as exc:
        raise MarketDataError(f"Unsupported market symbol: {symbol}") from exc


def _bars_to_frame(payload: dict) -> pd.DataFrame:
    """Convert SiftingIO's {data:[{t,o,h,l,c,v}]} response to analyzer columns."""
    bars = payload.get("data")
    if not isinstance(bars, list) or not bars:
        # Preserve provider diagnostics without exposing request headers or credentials.
        detail = payload.get("message") or payload.get("error") or payload.get("code") or "No historical bars returned."
        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        context = []
        if meta.get("symbol"):
            context.append(f"symbol={meta['symbol']}")
        if meta.get("interval"):
            context.append(f"interval={meta['interval']}")
        if meta.get("as_of"):
            context.append(f"provider_as_of={meta['as_of']}")
        suffix = f" ({', '.join(context)})" if context else ""
        raise MarketDataError(f"SiftingIO returned no historical bars: {detail}{suffix}. This does not by itself prove the market is closed; check M1 access and the requested time window.")

    frame = pd.DataFrame(bars).rename(columns={
        "t": "timestamp_ms", "o": "open", "h": "high",
        "l": "low", "c": "close", "v": "volume",
    })
    required = ["timestamp_ms", "open", "high", "low", "close"]
    missing = [name for name in required if name not in frame.columns]
    if missing:
        raise MarketDataError("SiftingIO response is missing fields: " + ", ".join(missing))

    frame["datetime"] = pd.to_datetime(frame.pop("timestamp_ms"), unit="ms", utc=True, errors="coerce")
    for column in ("open", "high", "low", "close", "volume"):
        if column not in frame:
            frame[column] = float("nan")
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    return frame[["datetime", "open", "high", "low", "close", "volume"]]


def derive_five_minute_candles(source: pd.DataFrame, outputsize: int = 300, symbol: str = "XAU/USD") -> pd.DataFrame:
    """Aggregate already-fetched, completed M1 candles into independent M5 bars."""
    if source is None or source.empty:
        raise MarketDataError("M5 cannot be derived because completed M1 candles are unavailable.")
    grouped = source.set_index("datetime").resample(
        "5min", origin="epoch", label="left", closed="left"
    ).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        source_bars=("close", "count"),
    )
    # A derived M5 candle is valid only when all five underlying M1 bars exist.
    frame = grouped.loc[grouped["source_bars"] == 5].drop(
        columns=["source_bars"]
    ).dropna(subset=["open", "high", "low", "close"]).reset_index()
    now_ts = pd.Timestamp.now(tz="UTC")
    frame = frame.loc[frame["datetime"] + pd.Timedelta(minutes=5) <= now_ts].reset_index(drop=True)
    if len(frame) < 50:
        raise MarketDataError(
            f"Only {len(frame)} completed internally-derived M5 candles are available; at least 50 are required."
        )
    frame = frame.tail(int(outputsize)).reset_index(drop=True)
    quality = assess_candles(frame, "5min", symbol=symbol)
    frame.attrs["quality"] = quality
    return frame



def aggregate_four_hour_candles(frame: pd.DataFrame, symbol: str = "XAU/USD") -> pd.DataFrame:
    """Aggregate H1 bars into UTC-aligned H4 bars, allowing the scheduled gold rollover hour."""
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["datetime","open","high","low","close","volume"])
    grouped=frame.set_index("datetime").resample(
        "4h",origin="epoch",label="left",closed="left"
    ).agg(
        open=("open","first"),high=("high","max"),low=("low","min"),
        close=("close","last"),volume=("volume","sum"),source_bars=("close","count")
    )
    if symbol=="XAU/USD":
        expected=[]
        for bucket_start in grouped.index:
            expected.append(sum(
                _gold_market_open(pd.Timestamp(bucket_start)+pd.Timedelta(hours=offset))
                for offset in range(4)
            ))
        expected_series=pd.Series(expected,index=grouped.index)
        complete=(expected_series>=3)&(grouped["source_bars"]==expected_series)
    else:
        complete=grouped["source_bars"]==4
    return grouped.loc[complete].drop(columns=["source_bars"]).dropna(
        subset=["open","high","low","close"]
    ).reset_index()

def _derive_five_minute(symbol: str, outputsize: int) -> pd.DataFrame:
    """Build M5 candles only from completed provider M1 candles."""
    frame = derive_five_minute_candles(fetch_candles(symbol, "1min", 500), outputsize, symbol)
    _CACHE[(symbol, "5min", outputsize)] = (time.monotonic(), frame.copy())
    return frame


def fetch_candles(symbol: str = "XAU/USD", interval: str = "15min", outputsize: int = 300) -> pd.DataFrame:
    if interval == "5min":
        cache_key = (symbol, interval, outputsize)
        cached = _CACHE.get(cache_key)
        if cached and time.monotonic() - cached[0] < _CACHE_TTL_SECONDS:
            return cached[1].copy()
        return _derive_five_minute(symbol, outputsize)
    cache_key = (symbol, interval, outputsize)
    cached = _CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < _CACHE_TTL_SECONDS:
        return cached[1].copy()

    api_key = os.getenv("SIFTING_API_KEY", "").strip()
    if not api_key:
        raise MarketDataError("SIFTING_API_KEY is not configured on the Python host.")

    if interval not in INTERVALS:
        raise MarketDataError("Unsupported interval: " + interval)

    venue, provider_symbol = _route_for_symbol(symbol)
    provider_interval, duration = INTERVALS[interval]
    aggregation = 4 if interval == "4h" else 1
    # SiftingIO supports up to 2,000 bars per historical-bars page. For M1,
    # request a wider sample so weekend/session gaps do not leave the analyzer
    # with too few candles simply because the market is currently closed.
    limit = min(max(int(outputsize) * aggregation, 50), 2000)
    now = datetime.now(timezone.utc)
    lookback_multiplier = 4 if interval != "1min" else 8
    start = now - duration * (limit * lookback_multiplier)

    url = f"{BASE_URL}/{venue}/{provider_symbol}/bars"
    try:
        response = requests.get(
            url,
            headers={
                "X-API-Key": api_key,
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
            },
            params={
                "start": start.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "end": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "interval": provider_interval,
                "order": "desc",
                "limit": limit,
            },
            timeout=12,
        )
        if not response.ok:
            try:
                error_payload = response.json()
                detail = (error_payload.get("message") or error_payload.get("error")
                          or error_payload.get("code") or response.reason)
            except ValueError:
                detail = response.reason
            status_hint = {
                401: "Check the SIFTING_API_KEY configured on Render.",
                403: "The SiftingIO account may not have access to this market or interval.",
                406: "The provider requires gzip compression; verify the response headers.",
                429: "The provider rate limit was reached; wait before refreshing.",
            }.get(response.status_code, "")
            suffix = f" {status_hint}" if status_hint else ""
            raise MarketDataError(f"SiftingIO HTTP {response.status_code}: {detail}.{suffix}")
        payload = response.json()
    except requests.RequestException as exc:
        raise MarketDataError(f"Could not reach SiftingIO: {exc}") from exc
    except ValueError as exc:
        raise MarketDataError("SiftingIO returned an unreadable JSON response.") from exc

    frame = _bars_to_frame(payload)
    frame = frame.sort_values("datetime", na_position="last").reset_index(drop=True)
    raw_quality = assess_candles(frame, "1h" if interval == "4h" else interval, symbol=symbol)
    if raw_quality["status"] == "INVALID":
        raise MarketDataError("Raw provider candles failed integrity checks: " + "; ".join(raw_quality["issues"]))

    # Provider timestamps mark candle opens. Aggregate H4 from hourly OHLCV.
    if interval == "4h":
        frame = aggregate_four_hour_candles(frame, symbol)

    # Exclude any still-forming candle.
    now_ts = pd.Timestamp.now(tz="UTC")
    frame = frame.loc[frame["datetime"] + pd.Timedelta(duration) <= now_ts].reset_index(drop=True)
    if len(frame) < 50:
        raise MarketDataError(
            f"Only {len(frame)} completed candles received for {symbol} {interval}; at least 50 are required."
        )

    frame = frame.tail(int(outputsize)).reset_index(drop=True)
    quality = assess_candles(frame, interval, symbol=symbol)
    if quality["status"] == "INVALID":
        raise MarketDataError("Market data failed integrity checks: " + "; ".join(quality["issues"]))
    frame.attrs["quality"] = quality
    _CACHE[cache_key] = (time.monotonic(), frame.copy())
    return frame
