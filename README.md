# Gold AI Analyzer — Python Edition

This is an independent Python implementation of the Gold AI Analyzer. It lives in the standalone `dautjosh/gold-ai-analyzer-python` repository. It has its own history, default branch, configuration and deployment, completely separate from the TypeScript/Vercel repository.

## Stack
- Python 3.11+
- Plotly Dash for the responsive dashboard
- Plotly candlestick charts
- Pandas / NumPy for market calculations
- Twelve Data for server-side OHLCV data
- Optional OpenAI evidence-only research commentary; deterministic engine retains control of decision and all price levels

## Implemented in this first Python build
- Gold XAU/USD and BTC/USD selector
- M5, M15, M30, H1, H4 and D1 chart intervals
- Manual refresh only; no background polling
- Server-side Twelve Data requests and 60-second candle cache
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
3. Set environment variables on the host (never put keys in source code):
   - `TWELVE_DATA_API_KEY` (required)
   - `OPENAI_API_KEY` (optional; enables constrained commentary only)
   - `OPENAI_MODEL` (optional; defaults to `gpt-5.4-mini`)
4. Run locally: `python app.py`
5. Open `http://localhost:8050`.

## Deploy separately on Render
1. Create a new Web Service from `dautjosh/gold-ai-analyzer-python`.
2. Select branch `main`.
3. Leave Root Directory blank (repository root).
4. Build command: `pip install -r requirements.txt`
5. Start command: `gunicorn app:server --bind 0.0.0.0:$PORT`
6. Add `TWELVE_DATA_API_KEY` as a secret environment variable.
7. Deploy and check `/health`.

The included `render.yaml` describes this configuration. This Python repository deploys independently. It has no connection to the TypeScript Vercel project.

## Provider usage
A manual refresh obtains six timeframe series. A short in-process cache prevents duplicate calls within 60 seconds. This is designed for manual research, not continuous polling. A full six-timeframe refresh can consume six provider requests, so avoid repeated taps.

## Important limitations in this initial build
- The local research engine is deterministic and heuristic; it is not a proven profitable system.
- Historical backtesting, persistent trade journal, DXY/real-yield/news context and automated forward outcome tracking are not yet ported.
- Pattern recognition is evidence, not a prediction.
- Confidence is evidence quality, not probability of profit.
- No orders are placed.
