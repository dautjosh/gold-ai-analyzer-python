# Gold AI Analyzer — Python Edition

This is the independent Python application in `dautjosh/gold-ai-analyzer-python`. It remains separate from the TypeScript/Vercel app. It is analysis-only and never places broker orders.

## Data sources
- SiftingIO supplies XAU/USD and BTC/USD OHLCV candles through a server-side API key.
- M1, M15, M30, H1 and D1 are provider intervals. M5 is aggregated only from five complete M1 candles; H4 only from four complete H1 candles. No missing bars are fabricated.
- GDELT supplies recent headline discovery. Its seen-time is not necessarily the publisher's publication time.
- Forex Factory's weekly calendar JSON supplies third-party USD event context. Confirm important release times with the issuing institution.
- Session ranges are calculated from completed M15 candles and timezone-aware session definitions.
- There is currently no independent broker quote, DXY or US real-yield feed. SiftingIO is the sole live OHLCV provider; cross-checking against JustMarkets requires a separately authorized broker market-data connection.

## Accuracy and data-quality controls
- Rejects malformed/non-finite candles, duplicate timestamps, impossible OHLC ranges, negative volume and future-dated bars.
- Reports unexpected gaps during estimated trading hours without filling them with synthetic candles. Gold weekend and daily rollover closures are excluded from missing-bar counts; Bitcoin remains treated as a 24/7 market.
- During known gold market closures, stale candles are labelled MARKET_CLOSED rather than STALE. Trade levels remain withheld until the market resumes and a fresh completed candle is available.
- Approximate gold session hours are used for quality diagnostics only; confirm exact broker-specific trading hours with the data provider.
- Reports last-candle age and blocks new trade levels when the latest candle is stale for its timeframe.
- Shows data-quality state, bar count and gap diagnostics in the dashboard. Indicators remain visible as historical context when freshness checks prevent new trade levels; unavailable values display as a dash, never a fabricated zero.
- RSI handles zero-loss and flat-market cases correctly.
- Trade levels must pass directional entry/stop/target geometry checks before they can be shown.
- H4 and M5 aggregation require complete source-candle groups.
- Cache retains provider data only briefly; refresh remains manual.

## Analysis and interpretation
- EMA20/50/200, RSI14 and ATR14 are calculated from completed candles.
- Candlestick patterns, swing structure, BOS/CHoCH, FVGs, order-block candidates, liquidity sweeps and Fibonacci context are evidence, not predictions.
- Strategy ranking adapts to ranging/trending structure, ATR expansion/contraction and EMA20 slope. Scores are heuristic ranking weights, not win probabilities.
- Each timeframe retains an independent decision. Other timeframes provide optional context and cannot automatically veto a valid local setup.
- OpenAI commentary is optional and evidence-constrained. It cannot change the deterministic BUY/SELL/WAIT decision or price levels.
- If data is stale, malformed, incomplete or evidence is mixed, the analyzer should return WAIT and explain why.

## Historical backtesting
Open `/backtest?symbol=XAU%2FUSD&timeframe=M15&mode=SCALP` on the deployed app. Supported symbols: `XAU/USD`, `BTC/USD`; timeframes: `M1`, `M5`, `M15`, `M30`, `H1`, `H4`, `D1`; modes: `SCALP`, `SWING`.

- Uses completed-candle decisions and next-bar-open fills; never fills on the signal candle.
- Uses conservative stop-first handling when a bar touches both stop and target.
- Reports closed trades, win rate, net price-unit PnL, profit factor, max drawdown and average R.
- Backtest costs default to zero because the app does not yet have a verified broker spread/slippage feed. Results are research diagnostics, not proof of profitability.
- The engine is heuristic and may overfit. Test multiple market regimes and avoid optimizing only one sample.

## Forward signal tracking
- `/performance?symbol=XAU%2FUSD` returns recorded simulated signal outcomes.
- Signals are deduplicated by symbol, timeframe, completed candle, direction and strategy.
- Outcomes are evaluated only on candles after the signal candle; if stop and target are touched in one candle, stop is counted first.
- These are candle-based hypothetical outcomes, not actual broker fills or account returns.
- The default SQLite journal is stored at `/tmp/gold_ai_forward_journal.sqlite3`, which is ephemeral on many Render instances. To retain it across restarts, configure a Render persistent disk and set `FORWARD_JOURNAL_PATH` to that mounted disk path.

## Render deployment
- Repository: `dautjosh/gold-ai-analyzer-python`
- Branch: `main` after the upgrade PR is reviewed and merged
- Root directory: blank
- Build: `pip install -r requirements.txt`
- Start: `gunicorn app:server --bind 0.0.0.0:$PORT`
- Required secret: `SIFTING_API_KEY`
- Optional secrets: `OPENAI_API_KEY`, `OPENAI_MODEL`, `FORWARD_JOURNAL_PATH`

Do not paste API keys into GitHub files or chat. Keep the existing Render environment variables private.

## Important limitations
- The app currently uses SiftingIO as its only live OHLCV provider. No independent broker price verification is claimed.
- Historical backtest excludes realistic bid/ask spread and slippage unless a cost assumption is added in code; the default is zero.
- Forward tracking simulates candle outcomes, not broker execution.
- DXY and US real-yield feeds are not connected.
- No automated trade execution is present.
- Evidence scores are not win probabilities, and no strategy is guaranteed profitable.


## MetaApi demo-account connection (read-only first stage)

The dashboard includes a manual **Check MetaApi connection** action. It uses the official
`metaapi-cloud-sdk` RPC API to verify the configured MetaTrader account and read account
information, open positions, XAUUSDm quote and contract volume/stop specifications.

Configure these Render environment variables (never commit them to Git):

- `METAAPI_TOKEN`: the newly generated MetaApi API token.
- `METAAPI_ACCOUNT_ID`: the JustMarkets Gold Demo account ID.
- `METAAPI_EXPECTED_SERVER`: must be exactly `JustMarkets-Demo`.
- `METAAPI_SYMBOL`: must be exactly `XAUUSDm`.

The bridge fails closed if the expected server or symbol differs. The dashboard status check
does not submit, modify or close orders. The SDK's streaming connection and an explicitly
armed demo-only execution controller are a separate follow-up stage; do not enable live
trading or paste tokens into source code, chat, screenshots or GitHub.

The user's selected execution sizing target for a future demo-only controller is 0.01 lots
total per position. TP1 and TP2 are management milestones (for example, stop adjustments);
TP3 closes the remaining position. This is not three separate 0.01-lot entries. Broker
volume-step, minimum-volume, stop-distance and trade-permission checks must pass before any
future execution is permitted.
