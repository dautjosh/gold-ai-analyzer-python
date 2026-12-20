"""Timely market-news context via GDELT DOC 2.0.

Headlines are context, not a scheduled economic calendar or verified price catalyst.
The feed's seendate is labelled as the time GDELT saw the article, not publisher time.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
_CACHE = {}
_CACHE_TTL = 900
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
            timeout=8,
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
            "calendar_status": "NOT_CONNECTED",
            "calendar_note": "This is a news-headline feed, not a scheduled economic calendar. Upcoming CPI, PCE, NFP and central-bank release times are not verified here.",
        }
    except (requests.RequestException, ValueError, TypeError) as exc:
        result = {
            "status": "UNAVAILABLE",
            "provider": "GDELT DOC 2.0",
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "window": "Last 24 hours",
            "articles": [],
            "error": str(exc)[:240],
            "calendar_status": "NOT_CONNECTED",
            "calendar_note": "News could not be retrieved. No current headline or upcoming event is assumed.",
        }

    _CACHE[key] = (now_mono, result)
    return result
