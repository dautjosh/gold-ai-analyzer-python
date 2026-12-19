# Gold AI Analyzer — Python Edition

This is an independent Python implementation of the Gold AI Analyzer. It lives in the standalone `dautjosh/gold-ai-analyzer-python` repository. It has its own history, default branch, configuration and deployment, completely separate from the TypeScript/Vercel repository.

## Stack
- Python 3.11+
- Plotly Dash for the responsive dashboard
- Plotly candlestick charts
- Pandas / NumPy for market calculations
- SiftingIO for server-side gold and Bitcoin OHLCV data
- Optional OpenAI evidence-only research commentary; deterministic engine retains control of the decision and all price levels

## Implemented in this first Python build
- Gold XAU/USD and BTC/USD selector
- M1, M15, M30, H1, H4 and D1 chart intervals
- Manual refresh only; no background polling
- Server-side SiftingIO requests and 60-second candle cache
- EMA 20/50/200, RSI 14 and ATR 14
- Price-pattern evidence: engulfing candles, pin bars and completed range breakouts
- SMC research: swing structure, BOS/CHoCH context, fair-value gaps, order-block candidates and liquidity sweeps
- Fibonacci confirmed-swing retracement context
- Adaptive strategy candidate ranking
- Fresh six-timeframe directional confirmation for scalp and swing modes
- Entry zone, stop loss and three targets only when minimum evidence and timeframe confirmation pass
- WAIT with no levels when evidence or timeframe data is incomplete
- Responsive dark mobile-first dashboard
- Analysis only; no broker connection or order execution

## Setup
1. Create a Python 3.11+ environment.
2. Install: `pip install -r requirements.txt`
3. Set the following environment variables on the host (never put keys in source code):
   - `SIFTING_API_KEY` (required for market data)
   - `OPENAI_API_KEY` (optional; enables constrained commentary only)
   - `OPENAI_MODEL` (optional; defaults to `gpt-5.4-mini`)
4. Run locally: `python app.py`
5. Open `http://localhost:8050`.

## SiftingIO data mapping
- Gold uses `/v1/hist/commodities/XAUUSD/bars`.
- Bitcoin uses `/v1/hist/crypto/BTCUSD/bars`.
- The app maps M1/M15/M30/H1/H4/D1 to SiftingIO's 1m/15m/30m/1h/4h/1d intervals. M1 is a filtered scalping trigger; swing confirmation excludes M1.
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
A manual refresh obtains six timeframe series for the selected instrument. A short in-process cache prevents duplicate calls within 60 seconds. This is designed for manual research, not continuous polling. Avoid repeated refresh taps. Check the SiftingIO dashboard for your actual market access and current request allowance.

## Important limitations in this initial build
- The local research engine is deterministic and heuristic; it is not a proven profitable system.
- Historical backtesting, persistent trade journal, DXY/real-yield/news context and automated forward outcome tracking are not yet ported.
- Pattern recognition is evidence, not a prediction.
- Confidence is evidence quality, not probability of profit.
- No orders are placed.
