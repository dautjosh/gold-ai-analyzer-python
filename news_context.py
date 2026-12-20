"""Timely market headlines and upcoming USD economic events.

GDELT headlines and the weekly Forex Factory calendar are contextual feeds, not
proof of a price catalyst. GDELT seendate is when GDELT saw an article, not
necessarily the publisher's original publication time.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

import requests

ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
_CACHE = {}
_CACHE_TTL = 900
CALENDAR_ENDPOINT = 'https://nfs.faireconomy.media/ff_calendar_thisweek.json'
_CALENDAR_CACHE = None
_CALENDAR_CACHE_AT = 0.0

QUERY = '("gold" OR bullion OR XAU OR "Federal Reserve" OR Fed OR "US dollar" OR inflation OR CPI OR PCE OR payrolls OR "nonfarm payrolls" OR NFP OR "Treasury yields" OR "interest rates" OR "central bank")'
RELEVANCE = {
    "gold": 4, "bullion": 4, "xau": 4, "federal reserve": 4, "fed": 2,
    "us dollar": 3, "inflation": 3, "cpi": 3, "pce": 3, "payroll": 3,
    "nfp": 3, "treasury yields": 3, "interest rates": 2, "central bank": 2,
    "powell": 3, "fomc": 4, "ecb": 1, "geopolitical": 2, "sanctions": 2,
    "bitcoin": 4, "btc": 4, "cryptocurrency": 3, "crypto": 2, "spot etf": 3, "sec": 2,
}


def _seen_at(value: str):
    if not value:
        return None
    try:
        parsed = datetime.strptime(value, "%Y%m%dT%H%M%SZ")
        return parsed.replace(tzinfo=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


def _score(title: str) -> tuple[int, list[str]]:
    text = title.lower()
    hits = [term for term in RELEVANCE if re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", text)]
    return sum(RELEVANCE[term] for term in hits), hits



def fetch_us_economic_calendar() -> dict:
    """Fetch upcoming USD high/medium-impact calendar events from the weekly FF feed."""
    global _CALENDAR_CACHE, _CALENDAR_CACHE_AT
    now_mono = time.monotonic()
    if _CALENDAR_CACHE is not None and now_mono - _CALENDAR_CACHE_AT < 600:
        return _CALENDAR_CACHE
    now = datetime.now(timezone.utc)
    try:
        response = requests.get(
            CALENDAR_ENDPOINT,
            headers={"User-Agent": "GoldAIAnalyzer/1.0 (economic calendar context)"},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise ValueError("Calendar feed returned an unexpected format.")
        events = []
        for event in payload:
            if not isinstance(event, dict) or str(event.get("country", "")).upper() != "USD":
                continue
            impact = str(event.get("impact", "")).title()
            if impact not in ("High", "Medium"):
                continue
            try:
                event_time = datetime.fromisoformat(str(event.get("date", "")).replace("Z", "+00:00"))
                if event_time.tzinfo is None:
                    continue
                event_time = event_time.astimezone(timezone.utc)
            except (TypeError, ValueError):
                continue
            if event_time < now - timedelta(minutes=30) or event_time > now + timedelta(days=7):
                continue
            events.append({
                "title": str(event.get("title", "Untitled USD event"))[:180],
                "currency": "USD",
                "impact": impact,
                "time_utc": event_time.isoformat(),
                "time_eat": event_time.astimezone(ZoneInfo("Africa/Nairobi")).strftime("%Y-%m-%d %H:%M EAT"),
                "forecast": str(event.get("forecast") or ""),
                "previous": str(event.get("previous") or ""),
            })
        events.sort(key=lambda item: item["time_utc"])
        result = {
            "status": "READY" if events else "NO_UPCOMING_EVENTS",
            "provider": "Forex Factory weekly calendar feed",
            "retrieved_at_utc": now.isoformat(),
            "events": events[:20],
            "note": "USD medium/high-impact events only. Times are converted from the feed to UTC and East Africa Time. Verify important release times against the official issuing institution.",
        }
    except (requests.RequestException, ValueError, TypeError) as exc:
        result = {
            "status": "UNAVAILABLE",
            "provider": "Forex Factory weekly calendar feed",
            "retrieved_at_utc": now.isoformat(),
            "events": [],
            "error": str(exc)[:240],
            "note": "Scheduled USD event times could not be verified; no upcoming event is assumed.",
        }
    _CALENDAR_CACHE = result
    _CALENDAR_CACHE_AT = now_mono
    return result


def fetch_market_news(symbol: str = "XAU/USD") -> dict:
    """Fetch recent gold/USD macro headlines, cache for 15 minutes, fail safely."""
    key = symbol
    cached = _CACHE.get(key)
    now_mono = time.monotonic()
    if cached and now_mono - cached[0] < _CACHE_TTL:
        return cached[1]

    try:
        response = requests.get(
            ENDPOINT,
            params={
                "query": (
                    QUERY if symbol == "XAU/USD" else
                    '(bitcoin OR BTC OR cryptocurrency OR crypto OR "spot ETF" OR "SEC" OR "Federal Reserve" OR Fed OR inflation OR CPI OR "interest rates")'
                ),
                "mode": "ArtList",
                "format": "json",
                "maxrecords": 25,
                "timespan": "24h",
                "sort": "DateDesc",
            },
            headers={"User-Agent": "GoldAIAnalyzer/1.0 (market research context)"},
            timeout=4,
        )
        response.raise_for_status()
        payload = response.json()
        articles = payload.get("articles", []) if isinstance(payload, dict) else []
        now = datetime.now(timezone.utc)
        normalized = []
        seen = set()
        for article in articles:
            if not isinstance(article, dict):
                continue
            title = str(article.get("title") or "").strip()
            url = str(article.get("url") or "").strip()
            domain = str(article.get("domain") or (urlparse(url).hostname or "")).strip()
            seen_at = _seen_at(article.get("seendate"))
            score, topics = _score(title)
            if not title or not url.startswith(("https://", "http://")) or score < 2:
                continue
            if url in seen:
                continue
            seen.add(url)
            normalized.append({
                "title": title[:240],
                "url": url,
                "source": domain[:100],
                "seen_at_utc": seen_at,
                "relevance_score": score,
                "topics": topics[:6],
            })
        normalized.sort(key=lambda item: (item["relevance_score"], item["seen_at_utc"] or ""), reverse=True)
        result = {
            "status": "READY" if normalized else "NO_MATCHES",
            "provider": "GDELT DOC 2.0",
            "retrieved_at_utc": now.isoformat(),
            "window": "Last 24 hours",
            "timestamp_note": "Times shown are when GDELT saw the article; they may differ from the publisher's original publication time.",
            "articles": normalized[:12],
            "economic_calendar": fetch_us_economic_calendar(),
        }
    except (requests.RequestException, ValueError, TypeError) as exc:
        result = {
            "status": "UNAVAILABLE",
            "provider": "GDELT DOC 2.0",
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "window": "Last 24 hours",
            "articles": [],
            "error": str(exc)[:240],
            "economic_calendar": fetch_us_economic_calendar(),
        }

    _CACHE[key] = (now_mono, result)
    return result
