# Gold AI Analyzer — Python Edition

This is an independent Python implementation of the Gold AI Analyzer. It lives in the standalone `dautjosh/gold-ai-analyzer-python` repository. It has its own history, default branch, configuration and deployment, completely separate from the TypeScript/Vercel repository.

## Stack
- Python 3.11+
- Plotly Dash for the responsive dashboard
- Plotly candlestick charts
- Pandas / NumPy for market calculations
- SiftingIO for server-side gold and Bitcoin OHLCV data
- Optional OpenAI structured research brain: interprets supplied market evidence, compares deterministic strategy candidates and explains conflicts; deterministic engine retains control of the decision and all price levels

## Implemented in this first Python build
- Gold XAU/USD and BTC/USD selector
- M1, internally-derived M5, M15, M30, H1, H4 and D1 chart intervals
- Independent analysis and BUY/SELL/WAIT plus entry/SL/TP plans for every available timeframe; cross-timeframe agreement is optional confluence, never a veto
- Manual refresh only; no background polling
- Server-side SiftingIO requests and 60-second candle cache
- EMA 20/50/200, RSI 14 and ATR 14
- Price-pattern evidence: engulfing candles, pin bars and completed range breakouts
- SMC research: swing structure, BOS/CHoCH context, fair-value gaps, order-block candidates and liquidity sweeps
- Fibonacci confirmed-swing retracement context
- Adaptive strategy candidate ranking
- Independent per-timeframe strategy decisions; cross-timeframe alignment is reported as context only
- Trading-session context: Asia range (00:00–08:00 UTC), Tokyo (09:00–18:00 JST), London (08:00–17:00 local) and New York (08:00–17:00 local), with daylight-saving-aware London/New York times
- Completed-M15 session highs/lows, active-session state, London/New York overlap and price interaction with previous session boundaries
- Recent gold/USD or BTC/macro headlines from GDELT DOC 2.0, cached for 15 minutes with source links and GDELT-seen timestamps
- Upcoming USD medium/high-impact economic-calendar events from the Forex Factory weekly JSON feed, cached for 10 minutes and shown in UTC and East Africa Time
- Each timeframe calculates its own entry zone, stop loss and three targets only when its local evidence and trigger rules pass
- WAIT with no levels when local evidence is incomplete; missing data on one timeframe does not disable the others
- Responsive dark mobile-first dashboard
- Analysis only; no broker connection or order execution

## Setup
1. Create a Python 3.11+ environment.
2. Install: `pip install -r requirements.txt`
3. Set the following environment variables on the host (never put keys in source code):
   - `SIFTING_API_KEY` (required for market data)
   - `OPENAI_API_KEY` (optional; enables structured AI research brain)
   - `OPENAI_MODEL` (optional; defaults to `gpt-5.4-mini`)
4. Run locally: `python app.py`
5. Open `http://localhost:8050`.

## SiftingIO data mapping
- Gold uses `/v1/hist/commodities/XAUUSD/bars`.
- Bitcoin uses `/v1/hist/crypto/BTCUSD/bars`.
- M1/M15/M30/H1/D1 use provider intervals. M5 is aggregated internally from completed M1 candles; no separate M5 provider request is made. H4 is aggregated from completed H1 bars.
- Every timeframe runs its own local analysis. M1 and M5 share the same completed-candle continuation/pullback-reclaim structure rules. Other timeframe readings add confluence but do not veto local setups.
- The API key is sent only in the server-side `X-API-Key` header.
- Historical bars require gzip; the Python HTTP client requests gzip and transparently decompresses it.
- SiftingIO's gold volume field is a tick count, while BTC volume is base-asset volume. The analyzer preserves the field but does not treat these as equivalent traded-volume measures.
- Access to commodities and crypto may depend on the markets enabled for your SiftingIO account. The first live test must confirm both symbols are authorized and returning sufficient candles.

## Deploy separately on Render
1. Create a new Web Service from `dautjosh/gold-ai-analyzer-python`.
2. Select branch `main`.
3. Leave Root Directory blank (repository root).
4. Build command: `pip install -r requirements.txt`
5. Start command: `gunicorn app:server --bind 0.0.0.0:$PORT`
6. Add `SIFTING_API_KEY` as a secret environment variable in Render.
7. Deploy and check `/health`.

The included `render.yaml` describes this configuration. This Python repository deploys independently. It has no connection to the TypeScript Vercel project.

## Provider usage
A manual refresh obtains the five provider series needed for the selected instrument; M5 is aggregated from the M1 series locally. A short in-process cache prevents duplicate calls within 60 seconds. This is designed for manual research, not continuous polling. Avoid repeated refresh taps. Check the SiftingIO dashboard for your actual market access and current request allowance.

## AI research brain safeguards
- Uses the OpenAI Responses API with a strict JSON schema.
- Receives only the engine's supplied completed-candle facts, timeframe scans, SMC/Fibonacci context and ranked strategy candidates.
- Compares only strategy candidates generated by the deterministic strategy engine; an unsupported AI strategy is rejected.
- AI output is explanatory research. It cannot change BUY/SELL/WAIT, selected deterministic strategy, entry zone, stop loss or targets.
- After analysis, the dashboard displays a final trade reading: BUY/SELL or WAIT, reference entry (entry-zone midpoint), entry zone, stop loss and TP1/TP2/TP3 when the deterministic engine confirms a setup. When the engine says WAIT, all trade levels are withheld and the missing confirmations are shown.
- If the deterministic engine says WAIT, the dashboard continues to show WAIT and no trade levels are authorized.
- OpenAI is optional. Missing keys, quota failures, timeouts or invalid responses leave the deterministic engine running.
- The model receives recent headline metadata from GDELT and upcoming USD medium/high-impact events from a third-party Forex Factory weekly calendar feed. The calendar feed may be delayed or unavailable; verify critical event times against the official issuing institution.
- GDELT's seen timestamp is not guaranteed to be the publisher's original publication time. Headlines are context, not proof of causation or a directional trading signal.
- DXY and US real-yield feeds are not yet connected.

## Important limitations in this initial build
- The local research engine is deterministic and heuristic; it is not a proven profitable system.
- Historical backtesting, persistent trade journal, DXY/real-yield feeds and automated forward outcome tracking are not yet ported.
- Pattern recognition is evidence, not a prediction.
- Confidence is evidence quality, not probability of profit.
- No orders are placed.
