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
_CACHE_TTL_BY_INTERVAL = {
    "1min": 30, "5min": 45, "15min": 90, "30min": 90,
    "1h": 180, "4h": 300, "1day": 600, "1week": 1800,
}
_QUOTE_CACHE: dict[str, tuple[float, dict]] = {}
_QUOTE_CACHE_TTL_SECONDS = 20


class MarketDataError(RuntimeError):
    pass


def fetch_live_quote(symbol: str = "XAU/USD") -> dict:
    """Fetch a current SiftingIO top-of-book quote separately from historical candles."""
    cached = _QUOTE_CACHE.get(symbol)
    if cached and time.monotonic() - cached[0] < _QUOTE_CACHE_TTL_SECONDS:
        return dict(cached[1])
    api_key = os.getenv("SIFTING_API_KEY", "").strip()
    if not api_key:
        return {"status": "UNAVAILABLE", "reason": "SIFTING_API_KEY is not configured."}
    try:
        venue, provider_symbol = _route_for_symbol(symbol)
        response = requests.get(
            f"https://api.sifting.io/v1/last/quote/{venue}/{provider_symbol}",
            headers={"X-API-Key": api_key, "Accept": "application/json", "Accept-Encoding": "gzip"},
            timeout=5,
        )
        if not response.ok:
            return {"status": "UNAVAILABLE", "reason": f"SiftingIO quote HTTP {response.status_code}."}
        payload = response.json()
        stamp = payload.get("t")
        quote_time = pd.to_datetime(stamp, unit="ms", utc=True, errors="coerce") if stamp is not None else pd.NaT
        now = pd.Timestamp.now(tz="UTC")
        age = max(0.0, (now - quote_time).total_seconds()) if pd.notna(quote_time) else None
        bid = pd.to_numeric(payload.get("b"), errors="coerce")
        ask = pd.to_numeric(payload.get("a"), errors="coerce")
        if pd.isna(bid) or pd.isna(ask) or bid <= 0 or ask < bid:
            return {"status": "UNAVAILABLE", "reason": "Quote response did not contain valid bid/ask values."}
        result = {
            "status": "FRESH" if age is not None and age <= 120 else "STALE" if age is not None else "TIME_UNKNOWN",
            "symbol": payload.get("s", provider_symbol), "bid": float(bid), "ask": float(ask),
            "spread": round(float(ask - bid), 6),
            "timestamp": quote_time.isoformat() if pd.notna(quote_time) else None,
            "age_seconds": round(age, 1) if age is not None else None,
            "source": "SiftingIO live quote; not broker MT5 quote",
        }
        _QUOTE_CACHE[symbol] = (time.monotonic(), result)
        return result
    except (requests.RequestException, ValueError, TypeError) as exc:
        return {"status": "UNAVAILABLE", "reason": f"Live quote request failed: {exc}"}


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


def derive_weekly_candles(daily: pd.DataFrame, outputsize: int = 100, symbol: str = "XAU/USD") -> pd.DataFrame:
    """Build W1 candles from complete, genuine daily OHLCV weeks only."""
    if daily is None or daily.empty:
        raise MarketDataError("Weekly candles require real completed daily candles.")
    daily_quality = dict(getattr(daily, "attrs", {}).get("quality") or {})
    if daily_quality.get("issues"):
        raise MarketDataError("Weekly aggregation blocked because the daily source has malformed or invalid candle data.")
    # Do not reject all weekly history because of older daily gaps. Each week
    # below is independently admitted only when all expected source sessions
    # are present; incomplete weeks are omitted, never filled or interpolated.
    x = daily.copy()
    x["datetime"] = pd.to_datetime(x["datetime"], utc=True)
    x["week_start"] = x["datetime"].dt.to_period("W-SUN").dt.start_time.dt.tz_localize("UTC")
    expected_days = 5 if symbol == "XAU/USD" else 7
    grouped = x.groupby("week_start", sort=True).agg(
        open=("open", "first"), high=("high", "max"), low=("low", "min"),
        close=("close", "last"), volume=("volume", "sum"), source_bars=("close", "count"))
    # Gold can have legitimate four-session weeks around public holidays.
    # Keep only full five-session weeks or four-session shortened weeks;
    # never fill/interpolate a missing daily candle.
    minimum_days = 4 if symbol == "XAU/USD" else expected_days
    eligible = grouped.loc[
        (grouped["source_bars"] >= minimum_days)
        & (grouped["source_bars"] <= expected_days)
    ].copy()
    shortened_weeks = int((eligible["source_bars"] < expected_days).sum())
    eligible = eligible.drop(columns=["source_bars"])
    # The weekly candle is usable only after its full calendar week has ended.
    eligible = eligible.loc[eligible.index + pd.Timedelta(days=7) <= pd.Timestamp.now(tz="UTC")]
    frame = eligible.reset_index().rename(columns={"week_start": "datetime"}).tail(int(outputsize)).reset_index(drop=True)
    if len(frame) < 50:
        raise MarketDataError(f"Only {len(frame)} complete weekly candles are available; at least 50 are required.")
    quality = assess_candles(frame, "1week", symbol=symbol)
    quality["shortened_weeks"] = shortened_weeks
    if shortened_weeks:
        quality.setdefault("warnings", []).append(
            f"{shortened_weeks} completed gold week(s) contain four genuine daily candles; "
            "these may be holiday-shortened weeks. No daily candles were fabricated."
        )
        if quality.get("status") == "GOOD":
            quality["status"] = "WARN"
    frame.attrs["quality"] = quality
    return frame


def fetch_candles(symbol: str = "XAU/USD", interval: str = "15min", outputsize: int = 300, force: bool = False) -> pd.DataFrame:
    cache_ttl = _CACHE_TTL_BY_INTERVAL.get(interval, 30)
    if interval == "1week":
        cache_key = (symbol, interval, outputsize)
        cached = _CACHE.get(cache_key)
        if not force and cached and time.monotonic() - cached[0] < cache_ttl:
            return cached[1].copy()
        daily = fetch_candles(symbol, "1day", max(400, int(outputsize) * 7))
        frame = derive_weekly_candles(daily, outputsize, symbol)
        _CACHE[cache_key] = (time.monotonic(), frame.copy())
        return frame
    if interval == "5min":
        cache_key = (symbol, interval, outputsize)
        cached = _CACHE.get(cache_key)
        if not force and cached and time.monotonic() - cached[0] < cache_ttl:
            return cached[1].copy()
        return _derive_five_minute(symbol, outputsize)
    cache_key = (symbol, interval, outputsize)
    cached = _CACHE.get(cache_key)
    if not force and cached and time.monotonic() - cached[0] < cache_ttl:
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
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    quality["provider_as_of"] = meta.get("as_of")
    quality["provider_symbol"] = meta.get("symbol", provider_symbol)
    quality["provider_interval"] = meta.get("interval", provider_interval)
    quality["provider_bars_returned"] = len(payload.get("data", []))
    quality["request_end_utc"] = now.isoformat()
    quality["response_date"] = response.headers.get("Date")
    quality["response_age_header"] = response.headers.get("Age")
    if meta.get("as_of"):
        provider_as_of = pd.to_datetime(meta.get("as_of"), utc=True, errors="coerce")
        quality["provider_as_of_age_seconds"] = round(max(0.0, (pd.Timestamp.now(tz="UTC") - provider_as_of).total_seconds()), 1) if pd.notna(provider_as_of) else None
    else:
        quality["provider_as_of_age_seconds"] = None
    frame.attrs["quality"] = quality
    _CACHE[cache_key] = (time.monotonic(), frame.copy())
    return frame
