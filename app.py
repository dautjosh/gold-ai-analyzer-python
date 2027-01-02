from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from datetime import datetime, timezone
import time

import pandas as pd
import plotly.graph_objects as go
from dash import Dash, Input, Output, State, dcc, html, no_update, ctx
from flask import jsonify, request

from market_data import fetch_candles, derive_five_minute_candles, fetch_live_quote, MarketDataError
from analysis_engine import add_indicators
from research_engine import build_research
from top_down_engine import evaluate_top_down
from scalping_engine import evaluate_scalp
from multi_timeframe import INTERVALS, read_timeframe
from ai_research import add_ai_commentary, attach_trade_reading
from session_engine import build_session_context
from news_context import fetch_market_news
from backtest_engine import run_backtest
from backtest_report import render_backtest_html
from forward_tracker import record_signal, update_outcomes, performance_summary
from mt5_trade_journal import record_closed_trade, trade_summary
from metaapi_gateway import get_metaapi_snapshot, MetaApiConfigurationError

app = Dash(__name__, title="Gold AI Analyzer • Python", suppress_callback_exceptions=True)
server = app.server

BG = "#080d18"
PANEL = "#111a2b"
MUTED = "#8d9bb2"
ACCENT = "#a9b8ff"

# Keep long optional research work off the request-handling thread. A short
# polling callback publishes completed results without blocking chart refresh.
_RESEARCH_EXECUTOR = ThreadPoolExecutor(max_workers=2)
_RESEARCH_LOCK = Lock()
_RESEARCH_JOBS = {}
_RESEARCH_COMPLETED = {}
_RESEARCH_STARTED = {}
RESEARCH_TIMEOUT_SECONDS = 90

# Dedicated single-worker queue for read-only MetaApi connectivity checks.
_METAAPI_EXECUTOR = ThreadPoolExecutor(max_workers=1)
_METAAPI_LOCK = Lock()
_METAAPI_JOBS = {}


def card(children, class_name="panel"):
    return html.Div(children, className=class_name)


def metric(label, value, note=""):
    return card([html.Div(label, className="metric-label"), html.Div(value, className="metric-value"),
                 html.Div(note, className="muted")], "metric-card")


app.layout = html.Div([
    html.Header([
        html.Div([html.Div("G", className="logo-mark"), html.Div([html.Div("GOLD AI", className="brand"),
                    html.Div("ANALYZER • PYTHON EDITION", className="brand-sub")])], className="brand-wrap"),
        html.Div("ANALYSIS ONLY", className="status-pill")
    ], className="topbar"),
    html.Main([
        html.Section([html.Div("MARKET INTELLIGENCE", className="eyebrow"),
            html.H1("Your market, clearly understood."),
            html.P("Price action first. Evidence-led research. No automated execution.", className="intro")], className="hero"),
        card([html.Div("LIVE MARKET DATA", className="eyebrow"),
            html.Div([
                dcc.Dropdown(id="symbol", options=[{"label":"Gold • XAU/USD","value":"XAU/USD"},{"label":"Bitcoin • BTC/USD","value":"BTC/USD"}], value="XAU/USD", clearable=False),
                dcc.Dropdown(id="timeframe", options=[{"label":v,"value":k} for k,v in [("1min","M1"),("5min","M5"),("15min","M15"),("30min","M30"),("1h","H1"),("4h","H4"),("1day","D1"),("1week","W1")]], value="15min", clearable=False),
                dcc.Dropdown(id="mode", options=[{"label":"Scalping","value":"SCALP"},{"label":"Swing","value":"SWING"}], value="SCALP", clearable=False),
                html.Button("Refresh analysis", id="refresh", n_clicks=0)
            ], className="controls"),
            html.Div(id="feed-status", className="feed-status"),
            html.Div(id="live-quote", className="live-quote-panel",
                     children="Connecting to live market quote…")
        ]),
        html.Div(id="error-box"),
        html.Div(id="metrics", className="metrics-grid"),
        card([html.Div([html.Div("PRICE ACTION", className="eyebrow"), html.H2("Market chart", className="section-title")]),
              dcc.Loading(dcc.Graph(id="chart", config={"displayModeBar":False}, style={"height":"390px"}))]),
        html.Section([html.Div("AI & STRATEGY RESEARCH", className="eyebrow"), html.H2("Research brain", className="section-title"),
            html.Div(id="decision-card")]),
        html.Div([
            card([html.Div("TECHNICAL CONTEXT", className="eyebrow"), html.Div(id="indicators")]),
            card([html.Div("CANDLE PATTERNS", className="eyebrow"), html.Div(id="patterns")])
        ], className="two-col"),
        html.Div([
            card([html.Div("TRADING SESSIONS & LIQUIDITY", className="eyebrow"), html.Div(id="session-context")]),
            card([html.Div("TIMELY MARKET NEWS & USD CALENDAR", className="eyebrow"), html.Div(id="news-context")])
        ], className="two-col"),
        card([
            html.Div("METAAPI • JUSTMARKETS DEMO", className="eyebrow"),
            html.P("Connect and verify the configured MT5 demo account. This first integration is read-only; it cannot place or modify orders.", className="muted"),
            html.Button("Check MetaApi connection", id="metaapi-check", n_clicks=0),
            html.Div(id="metaapi-status", className="muted")
        ], class_name="panel"),
        card([
            html.Div("MT5 TRADE JOURNAL", className="eyebrow"),
            html.P("Record completed trades from your broker. These results stay separate from feed-based signal observations.", className="muted"),
            html.Div([
                dcc.Dropdown(id="mt5-journal-timeframe", options=[{"label":v,"value":v} for v in ["M1","M5","M15","M30","H1","H4","D1","W1"]], value="M1", clearable=False),
                dcc.Dropdown(id="mt5-journal-side", options=[{"label":"BUY","value":"BUY"},{"label":"SELL","value":"SELL"}], value="BUY", clearable=False),
                dcc.Input(id="mt5-journal-entry", type="number", placeholder="Entry price", min=0, step="any"),
                dcc.Input(id="mt5-journal-exit", type="number", placeholder="Exit price", min=0, step="any"),
                dcc.Input(id="mt5-journal-lots", type="number", placeholder="Lot size", min=0, step="any"),
                dcc.Input(id="mt5-journal-pnl", type="number", placeholder="Realized P&L (USD)", step="any"),
                dcc.Input(id="mt5-journal-strategy", type="text", placeholder="Analyzer strategy (optional)"),
                html.Button("Save completed trade", id="mt5-journal-save", n_clicks=0)
            ], className="controls"),
            html.Div(id="mt5-journal-status", className="muted"),
            html.Div(id="mt5-journal-summary")
        ], class_name="panel"),
        html.Footer(["GOLD AI ANALYZER • PYTHON EDITION", html.Span("Analysis only • No automated trade execution")])
    ], className="container"),
    # Refresh while the dashboard is open so forward observations accumulate
    # without requiring the user to press the manual refresh button.
    dcc.Interval(id="signal-poll", interval=60 * 1000, n_intervals=0),
    dcc.Interval(id="research-poll", interval=2 * 1000, n_intervals=0),
    dcc.Interval(id="metaapi-poll", interval=1500, n_intervals=0),
    # Independent lightweight quote polling: 30 seconds = at most 2 requests/minute,
    # leaving more provider capacity for historical candle and research requests.
    dcc.Interval(id="quote-poll", interval=30 * 1000, n_intervals=0),
    dcc.Store(id="market-store"),
    dcc.Store(id="research-store"),
    dcc.Store(id="metaapi-job-store")
], className="app-shell")


@app.callback(
    Output("market-store","data"), Output("feed-status","children"), Output("error-box","children"),
    Input("refresh","n_clicks"), Input("signal-poll","n_intervals"),
    State("symbol","value"), State("timeframe","value"), State("mode","value"),
    prevent_initial_call=True
)
def refresh_market(n, poll_count, symbol, timeframe, mode):
    """Load the selected chart first; never wait for unrelated intervals."""
    try:
        selected_label = next(label for label, interval in INTERVALS.items() if interval == timeframe)
        if selected_label == "M5":
            m1 = fetch_candles(symbol, "1min", 500, force=True)
            df = derive_five_minute_candles(m1, 300, symbol)
        else:
            requested = 500 if selected_label == "M1" else 300
            df = fetch_candles(symbol, timeframe, requested, force=True)

        # Only the selected timeframe is calculated in the critical path.
        selected_scan = read_timeframe(df, selected_label)
        result = build_research(df, {selected_label: selected_scan}, mode, timeframe_label=selected_label)
        result["timeframe_scans"] = {selected_label: selected_scan}
        result["timeframe_errors"] = {}
        result["session_context"] = {
            "status": "LOADING",
            "note": "Session ranges are loading separately from the selected chart.",
            "sessions": {},
        }
        result["ai_status"] = "LOADING"
        result["ai_commentary"] = "Selected-timeframe analysis is ready. Other timeframe research and AI commentary are loading separately."
        result["brain_research"] = None
        # A local setup is not a trade permission until the complete top-down scan finishes.
        result["decision"] = "WAIT"
        result["signal_tier"] = "WAIT"
        result["reason"] = "Top-down research is loading. No trade is authorized until Weekly through M1 have been checked."
        for key in ("entry_low", "entry_high", "stop_loss", "tp1", "tp2", "tp3"):
            result[key] = None
        result["strategy"] = "WAIT_FOR_TOP_DOWN_CONFIRMATION"
        result["top_down"] = {"authorization": "LOADING", "summary": result["reason"], "steps": [], "key_levels": {}}
        result["news_context"] = {
            "status": "LOADING",
            "provider": "Market research feeds",
            "window": "Recent headlines",
            "articles": [],
            "economic_calendar": {"status": "LOADING", "events": []},
            "note": "News and calendar research are loading separately.",
        }
        result = attach_trade_reading(result, mode)
        # Current quote is displayed separately from completed-candle analysis.
        # It is a SiftingIO quote, never represented as a JustMarkets MT5 quote.
        live_quote = fetch_live_quote(symbol)
        updated = datetime.now(timezone.utc).isoformat()
        payload = {
            "live_quote": live_quote,
            "candles": df.tail(300).assign(datetime=df.datetime.astype(str)).to_dict("records"),
            "analysis": result,
            "symbol": symbol,
            "timeframe": timeframe,
            "mode": mode,
            "selected_label": selected_label,
            "timeframe_scans": {selected_label: selected_scan},
            "timeframe_analyses": {selected_label: result},
            "timeframe_errors": {},
            "updated": updated,
        }
        quality_status = (result.get("data_quality") or {}).get("status", "NOT REPORTED")
        status = f"SELECTED TIMEFRAME READY • DATA {quality_status} • {len(df)} completed {selected_label} candles • OTHER RESEARCH LOADING"
        return payload, status, ""
    except Exception as exc:
        return no_update, "DATA UNAVAILABLE", html.Div(str(exc), className="error")


@app.callback(
    Output("live-quote", "children"),
    Input("symbol", "value"),
    Input("quote-poll", "n_intervals"),
)
def refresh_live_quote(symbol, _poll_count):
    """Publish the live quote independently of candle and strategy research."""
    quote = fetch_live_quote(symbol)
    status = quote.get("status", "UNAVAILABLE")
    if quote.get("bid") is None:
        return html.Div([
            html.Div("LIVE MARKET PRICE", className="eyebrow"),
            html.Strong("QUOTE UNAVAILABLE"),
            html.P(quote.get("reason", "Waiting for a valid provider quote."), className="muted"),
        ])
    stamp = quote.get("timestamp") or "timestamp unavailable"
    age = quote.get("age_seconds")
    age_text = f"{age:.1f}s old" if age is not None else "age unavailable"
    return html.Div([
        html.Div([
            html.Div("LIVE MARKET PRICE • SIFTINGIO", className="eyebrow"),
            html.Span(status, className="quote-status " + status.lower()),
        ], className="quote-heading"),
        html.Div([
            html.Div([html.Div("BID", className="metric-label"),
                      html.Div(f"{quote['bid']:.4f}", className="quote-price")]),
            html.Div([html.Div("ASK", className="metric-label"),
                      html.Div(f"{quote['ask']:.4f}", className="quote-price")]),
            html.Div([html.Div("SPREAD", className="metric-label"),
                      html.Div(f"{quote['spread']:.4f}", className="quote-price")]),
        ], className="quote-values"),
        html.P(f"Quote time (UTC): {stamp} • {age_text} • Updates independently every 10 seconds. Not a broker MT5 quote.", className="muted"),
    ], className="live-quote-inner")


def _run_enrichment(data):
    """Perform optional multi-timeframe and external research away from Dash workers."""
    result = dict(data.get("analysis") or {})
    symbol = data.get("symbol", "XAU/USD")
    mode = data.get("mode", "SCALP")
    selected_label = data.get("selected_label") or next(
        (label for label, interval in INTERVALS.items() if interval == data.get("timeframe")),
        "M15",
    )
    frames = {}
    errors = {}
    remaining = [(label, interval) for label, interval in INTERVALS.items()
                 if label not in (selected_label, "M5")]

    def fetch_named(item):
        label, interval = item
        try:
            return label, fetch_candles(symbol, interval, 500 if label == "M1" else 300), None
        except Exception as exc:
            return label, None, f"{label} data unavailable: {exc}"

    # Limit concurrent provider requests to reduce HTTP 429 rate-limit responses.
    with ThreadPoolExecutor(max_workers=min(3, max(1, len(remaining)))) as pool:
        outcomes = list(pool.map(fetch_named, remaining))
    frames.update({label: frame for label, frame, error in outcomes if frame is not None})
    errors.update({label: error for label, frame, error in outcomes if error})

    selected_frame = pd.DataFrame(data["candles"])
    selected_frame["datetime"] = pd.to_datetime(selected_frame["datetime"], utc=True)
    selected_frame.attrs["quality"] = (data.get("analysis") or {}).get("data_quality", {})
    frames[selected_label] = selected_frame
    if "M1" in frames:
        try:
            frames["M5"] = derive_five_minute_candles(frames["M1"], 300, symbol)
        except MarketDataError as exc:
            errors["M5"] = f"M5 aggregation unavailable: {exc}"
    else:
        errors["M5"] = "M5 aggregation unavailable because M1 data is missing."

    scans = dict(data.get("timeframe_scans") or {})
    analyses = dict(data.get("timeframe_analyses") or {})
    for label, frame in frames.items():
        try:
            quality = dict(getattr(frame, "attrs", {}).get("quality") or {})
            if quality and not quality.get("trade_eligible", False):
                # Do not publish a directional timeframe bias from candles
                # already flagged stale, closed, malformed or gap-affected.
                scans[label] = "UNAVAILABLE"
            else:
                scans[label] = read_timeframe(frame, label)
        except Exception as exc:
            errors[label] = f"{label} scan failed: {exc}"

    def analyze_named(item):
        label, frame = item
        try:
            return label, build_research(frame, scans, mode, timeframe_label=label), None
        except Exception as exc:
            return label, None, f"{label} analysis failed: {exc}"

    ready_frames = [(label, frame) for label, frame in frames.items() if label in scans]
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(ready_frames)))) as pool:
        for label, analysis, error in pool.map(analyze_named, ready_frames):
            if analysis is not None:
                analyses[label] = analysis
            elif error:
                errors[label] = error

    for label in INTERVALS:
        if label not in analyses and label not in errors:
            errors[label] = f"{label} scan did not return a usable result."

    if "M15" in frames:
        session_context = build_session_context(
            frames["M15"], float(frames["M15"]["close"].iloc[-1]), result.get("atr")
        )
    else:
        session_context = {"status": "UNAVAILABLE", "note": errors.get("M15", "M15 candles unavailable.")}

    top_down = evaluate_top_down(scans, frames, analyses, selected_label)
    result["top_down"] = top_down
    if mode == "SCALP":
        scalp = evaluate_scalp(frames, analyses)
        # Keep the scalp research layer balanced: historical/recent gap warnings
        # are disclosed, not treated as an automatic veto. Only malformed,
        # stale, or scheduled-closure data is withheld from a live candidate.
        bad_quality = []
        quality_warnings = []
        for tf in ("M15", "M5", "M1"):
            if tf not in frames:
                bad_quality.append(tf)
                continue
            quality = getattr(frames[tf], "attrs", {}).get("quality") or {}
            status = str(quality.get("status", "")).upper()
            if status in ("INVALID", "STALE", "MARKET_CLOSED"):
                bad_quality.append(tf)
            if quality.get("warnings"):
                quality_warnings.extend(f"{tf}: {warning}" for warning in quality["warnings"][:2])
        if bad_quality:
            scalp = {"status": "UNAVAILABLE", "side": "WAIT",
                     "reason": "Live scalp research is withheld because data is invalid, stale, closed, or missing for: " + ", ".join(bad_quality),
                     "evidence": [], "warnings": quality_warnings}
        else:
            scalp.setdefault("warnings", []).extend(quality_warnings[:4])
        result["scalping_research"] = scalp
    if top_down["authorization"] != "CONFIRMED":
        result["decision"] = "WAIT"
        result["signal_tier"] = "WAIT"
        result["reason"] = top_down["summary"]
        for key in ("entry_low", "entry_high", "stop_loss", "tp1", "tp2", "tp3"):
            result[key] = None
        result["strategy"] = "WAIT_FOR_TOP_DOWN_CONFIRMATION"
    else:
        selected = analyses.get(selected_label, {})
        for key in ("decision", "signal_tier", "entry_low", "entry_high", "stop_loss", "tp1", "tp2", "tp3", "strategy", "confidence", "reason"):
            if key in selected:
                result[key] = selected[key]
    result["timeframe_scans"] = scans
    result["timeframe_errors"] = errors
    result["session_context"] = session_context
    result = attach_trade_reading(result, mode)
    try:
        result["news_context"] = fetch_market_news(symbol)
    except Exception as exc:
        result["news_context"] = {"status": "UNAVAILABLE", "error": f"News research unavailable: {exc}", "articles": []}

    for label, frame in frames.items():
        try:
            update_outcomes(symbol, label, frame)
            candle_time = pd.Timestamp(frame["datetime"].iloc[-1]).isoformat()
            record_signal(symbol, label, candle_time, analyses.get(label, {}))
        except Exception:
            pass
    # Track the independent M1 scalp candidate as its own strategy observation.
    # Targets are deterministic R-multiples of the candidate's structural risk,
    # not predictions or claims of likely price movement.
    scalp = result.get("scalping_research") or {}
    if mode == "SCALP" and scalp.get("status") == "CANDIDATE" and scalp.get("side") in ("BUY", "SELL"):
        try:
            entry_mid = (float(scalp["entry_low"]) + float(scalp["entry_high"])) / 2
            stop = float(scalp["stop_loss"])
            risk = abs(entry_mid - stop)
            direction = 1 if scalp["side"] == "BUY" else -1
            if risk > 0 and "M1" in frames:
                m1_time = pd.Timestamp(frames["M1"]["datetime"].iloc[-1]).isoformat()
                scalp_signal = {
                    "decision": scalp["side"],
                    "strategy": "SMART_SCALP_M1",
                    "entry_low": float(scalp["entry_low"]),
                    "entry_high": float(scalp["entry_high"]),
                    "stop_loss": stop,
                    "tp1": round(entry_mid + direction * risk * 1.5, 3),
                    "tp2": round(entry_mid + direction * risk * 2.0, 3),
                    "tp3": round(entry_mid + direction * risk * 3.0, 3),
                }
                record_signal(symbol, "M1", m1_time, scalp_signal)
        except (KeyError, TypeError, ValueError):
            pass
    result["forward_performance"] = performance_summary(symbol)
    try:
        result = add_ai_commentary(result, symbol, data.get("timeframe", "15min"), mode)
    except Exception:
        result["ai_status"] = "UNAVAILABLE"
        result["ai_commentary"] = "Optional AI commentary is unavailable; deterministic analysis remains available."
    return {
        "updated": data.get("updated"),
        "analysis": result,
        "timeframe_scans": scans,
        "timeframe_analyses": analyses,
        "timeframe_errors": errors,
    }


@app.callback(
    Output("research-store", "data"),
    Input("market-store", "data"),
    Input("research-poll", "n_intervals"),
    prevent_initial_call=True,
)
def enrich_research(data, poll_count):
    """Queue optional research and publish it only after it has completed."""
    if not data:
        return no_update
    key = f"{data.get('symbol')}|{data.get('timeframe')}"
    token = data.get("updated")
    if not token:
        return no_update

    with _RESEARCH_LOCK:
        job = _RESEARCH_JOBS.get(key)
        if job and job[0] == token:
            future = job[1]
            if not future.done():
                started = _RESEARCH_STARTED.get(key, time.monotonic())
                if time.monotonic() - started >= RESEARCH_TIMEOUT_SECONDS:
                    _RESEARCH_COMPLETED[key] = token
                    return {
                        "updated": token,
                        "analysis": {"ai_status":"TIMEOUT",
                                     "ai_commentary":"Background research exceeded 90 seconds. Refresh to retry; selected-timeframe data remains available."},
                        "timeframe_scans": {},
                        "timeframe_analyses": {},
                        "timeframe_errors": {label: f"{label} research timed out after 90 seconds. Refresh to retry." for label in INTERVALS},
                        "session_context": {"status":"UNAVAILABLE","note":"Background research timed out."},
                        "news_context": {"status":"UNAVAILABLE","articles":[],"error":"Research timed out; no news conclusion is available."}
                    }
                return no_update
            _RESEARCH_JOBS.pop(key, None)
            _RESEARCH_STARTED.pop(key, None)
            try:
                result = future.result()
            except Exception as exc:
                _RESEARCH_COMPLETED[key] = token
                return {
                    "updated": token,
                    "analysis": {
                        "timeframe_errors": {"RESEARCH": f"Background research failed: {exc}"},
                        "session_context": {"status": "UNAVAILABLE", "note": "Background research failed."},
                        "news_context": {"status": "UNAVAILABLE", "articles": [], "note": "Background research failed."},
                        "ai_status": "UNAVAILABLE",
                        "ai_commentary": "Background research failed; selected-timeframe analysis remains available."
                    },
                    "timeframe_scans": {},
                    "timeframe_analyses": {},
                    "timeframe_errors": {label: f"Research failed: {exc}" for label in INTERVALS}
                }
            _RESEARCH_COMPLETED[key] = token
            return result

        if job and not job[1].done():
            # Do not leave timeframe cards in LOADING indefinitely when a provider
            # or optional research task stalls. Preserve the running job and report
            # the timeout; the next refresh can publish a new token after it ends.
            started = _RESEARCH_STARTED.get(key, time.monotonic())
            if time.monotonic() - started >= RESEARCH_TIMEOUT_SECONDS:
                _RESEARCH_COMPLETED[key] = token
                return {
                    "updated": token,
                    "analysis": {"ai_status":"TIMEOUT",
                                 "ai_commentary":"Background research exceeded 90 seconds. Refresh to retry; selected-timeframe data remains available."},
                    "timeframe_scans": {},
                    "timeframe_analyses": {},
                    "timeframe_errors": {label: f"{label} research timed out after 90 seconds. Refresh to retry." for label in INTERVALS},
                    "session_context": {"status":"UNAVAILABLE","note":"Background research timed out."},
                    "news_context": {"status":"UNAVAILABLE","articles":[],"error":"Research timed out; no news conclusion is available."}
                }
            return no_update
        if job and job[1].done():
            _RESEARCH_JOBS.pop(key, None)

        if _RESEARCH_COMPLETED.get(key) == token:
            return no_update
        future = _RESEARCH_EXECUTOR.submit(_run_enrichment, dict(data))
        _RESEARCH_JOBS[key] = (token, future)
        _RESEARCH_STARTED[key] = time.monotonic()
    return no_update

@app.callback(
    Output("chart","figure"), Output("metrics","children"), Output("decision-card","children"),
    Output("indicators","children"), Output("patterns","children"),
    Output("session-context","children"), Output("news-context","children"),
    Input("market-store","data"), Input("research-store","data")
)
def render_market(data, research_data=None):
    if not data:
        blank = go.Figure().update_layout(template="plotly_dark", paper_bgcolor=PANEL, plot_bgcolor=PANEL,
            annotations=[{"text":"Tap Refresh analysis to load validated market data","showarrow":False,"font":{"color":MUTED}}])
        return (
            blank,
            [metric("LAST PRICE","—","Waiting for live data"), metric("RSI 14","—"), metric("ATR 14","—"), metric("MARKET BIAS","WAIT")],
            card("No market analysis yet. Refresh to fetch completed candles."),
            "Awaiting market data.",
            "No patterns detected yet.",
            html.P("Session data will appear after a successful market-data refresh.", className="muted"),
            html.P("News and calendar data will appear after a successful market-data refresh.", className="muted"),
        )
    df = pd.DataFrame(data["candles"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    x = add_indicators(df)
    a = dict(data["analysis"])
    if research_data and research_data.get("updated") == data.get("updated"):
        a.update(research_data.get("analysis") or {})
        data = {**data,
            "timeframe_scans": research_data.get("timeframe_scans", data.get("timeframe_scans", {})),
            "timeframe_analyses": research_data.get("timeframe_analyses", data.get("timeframe_analyses", {})),
            "timeframe_errors": research_data.get("timeframe_errors", data.get("timeframe_errors", {})),
        }
    fig = go.Figure()
    fig.add_trace(go.Candlestick(x=x.datetime, open=x.open, high=x.high, low=x.low, close=x.close, name="Price"))
    for col, name in [("ema20","EMA 20"),("ema50","EMA 50"),("ema200","EMA 200")]:
        fig.add_trace(go.Scatter(x=x.datetime, y=x[col], mode="lines", name=name, line={"width":1.2}))
    fig.update_layout(template="plotly_dark", paper_bgcolor=PANEL, plot_bgcolor=PANEL, font={"color":"#dce5f5"},
        margin={"l":8,"r":8,"t":12,"b":8}, xaxis_rangeslider_visible=False, legend={"orientation":"h","y":1.08},
        hovermode="x unified")
    price = f"{a.get('last_price', x.close.iloc[-1]):,.2f}"
    rsi_value = a.get("rsi", x.rsi.iloc[-1] if "rsi" in x else None)
    atr_value = a.get("atr", x.atr.iloc[-1] if "atr" in x else None)
    rsi_display = f"{rsi_value:.1f}" if rsi_value is not None and pd.notna(rsi_value) else "—"
    atr_display = f"{atr_value:.2f}" if atr_value is not None and pd.notna(atr_value) else "—"
    metrics = [metric("LAST PRICE",price,data["symbol"]), metric("RSI 14",rsi_display,"Momentum context"),
        metric("ATR 14",atr_display,"Volatility measure"), metric("MARKET BIAS",a["decision"],a.get("market_regime",(a.get("smc") or {}).get("trend","Trend unavailable")) )]
    decision = a["decision"]
    colour = "#40d99a" if decision == "BUY" else "#ff718b" if decision == "SELL" else "#f5c96a"
    details = [html.Div([html.Div("PYTHON RESEARCH ENGINE",className="eyebrow"), html.H2(decision,style={"color":colour}),
        html.P(a.get("reason",""))])]
    scalp = a.get("scalping_research")
    if scalp:
        scalp_colour = "#40d99a" if scalp.get("side") == "BUY" else "#ff718b" if scalp.get("side") == "SELL" else "#f5c96a"
        scalp_items = [html.Li(item) for item in scalp.get("evidence", []) + scalp.get("warnings", [])]
        scalp_children = [
            html.Div("SMART SCALPING RESEARCH • M15 / M5 / M1", className="eyebrow"),
            html.H3(scalp.get("status", "WAIT") + " • " + scalp.get("side", "WAIT"), style={"color": scalp_colour}),
            html.P(scalp.get("reason", "No scalp research available.")),
        ]
        if scalp.get("entry_low") is not None:
            scalp_children.append(html.P(
                f"Reference zone: {scalp['entry_low']:.2f} – {scalp['entry_high']:.2f} • "
                f"Structural SL: {scalp['stop_loss']:.2f} • Last completed M1 close: {scalp['reference_price']:.2f}"
            ))
        if scalp_items:
            scalp_children.append(html.Ul(scalp_items))
        scalp_children.append(html.P(scalp.get("score_note", "Local research only; no win probability claimed."), className="muted"))
        details.append(html.Div(scalp_children, className="ai-note"))
    details.append(html.Div([html.Div("AI RESEARCH BRAIN",className="eyebrow"),
        html.P(a.get("ai_commentary","OpenAI research has not been requested.")),
        html.P("AI status: " + a.get("ai_status","NOT REQUESTED"),className="muted")],className="ai-note"))
    brain = a.get("brain_research")
    if brain:
        brain_items = [
            html.Li("Strategy assessment: " + brain.get("strategy_view","WAIT_FOR_CONFIRMATION").replace("_"," ")),
            html.Li("Session reading: " + brain.get("session_assessment","No session assessment supplied.")),
            html.Li("News reading: " + brain.get("news_assessment","No news assessment supplied.")),
            html.Li("Economic calendar: " + brain.get("calendar_assessment","No calendar assessment supplied.")),
            html.Li("Evidence supporting: " + ("; ".join(brain.get("evidence_for",[])) or "None stated")),
            html.Li("Evidence against: " + ("; ".join(brain.get("evidence_against",[])) or "None stated")),
            html.Li("Next confirmation: " + brain.get("next_confirmation","Not specified")),
            html.Li("Risk flags: " + ("; ".join(brain.get("risk_flags",[])) or "None stated")),
            html.Li("Qualitative research confidence: " + brain.get("confidence_label","LOW") + " (not win probability)")
        ]
        details.append(html.Div([html.Div("BRAIN EVIDENCE REVIEW",className="eyebrow"),
            html.P(brain.get("strategy_reason","")),
            html.Ul(brain_items)],className="ai-note"))
    reading = a.get("trade_reading") or {}
    reading_decision = reading.get("decision", "WAIT")
    reading_colour = "#40d99a" if reading_decision == "BUY" else "#ff718b" if reading_decision == "SELL" else "#f5c96a"
    plan = [
        html.Div("FINAL TRADE READING", className="eyebrow"),
        html.H2(reading.get("status", "NO CONFIRMED TRADE"), style={"color": reading_colour}),
        html.P(f"{reading_decision} • {reading.get('mode', data.get('mode', 'SCALP'))}"),
        html.P(reading.get("reason", a.get("reason", "No confirmed setup."))),
    ]
    if reading_decision in ("BUY", "SELL") and reading.get("entry") is not None:
        plan.extend([
            html.Div([
                metric("REFERENCE ENTRY", f"{reading['entry']:.2f}", "Entry-zone midpoint; not a live quote"),
                metric("ENTRY ZONE", f"{reading['entry_low']:.2f} – {reading['entry_high']:.2f}"),
                metric("STOP LOSS", f"{reading['stop_loss']:.2f}"),
                metric("TAKE PROFIT 1", f"{reading['tp1']:.2f}"),
                metric("TAKE PROFIT 2", f"{reading['tp2']:.2f}"),
                metric("TAKE PROFIT 3", f"{reading['tp3']:.2f}"),
                metric("RISK : REWARD TO TP1",
                    (f"1 : {abs(reading['tp1'] - reading['entry']) / abs(reading['entry'] - reading['stop_loss']):.2f}"
                     if abs(reading['entry'] - reading['stop_loss']) > 0 else "—"),
                    "Calculated from entry-zone midpoint")
            ], className="metrics-grid"),
            html.P(reading.get("instruction", ""), className="muted"),
            html.Div([
                html.Div("MT5 MANUAL ORDER PLAN", className="eyebrow"),
                html.P("Three separate positions • 0.01 lot each • 0.03 lots total", className="muted"),
                html.Table([
                    html.Thead(html.Tr([html.Th("POSITION"), html.Th("VOLUME"), html.Th("STOP LOSS"), html.Th("TAKE PROFIT")])),
                    html.Tbody([
                        html.Tr([html.Td(f"{reading_decision} 1"), html.Td("0.01"), html.Td(f"{reading['stop_loss']:.2f}"), html.Td(f"{reading['tp1']:.2f}")]),
                        html.Tr([html.Td(f"{reading_decision} 2"), html.Td("0.01"), html.Td(f"{reading['stop_loss']:.2f}"), html.Td(f"{reading['tp2']:.2f}")]),
                        html.Tr([html.Td(f"{reading_decision} 3"), html.Td("0.01"), html.Td(f"{reading['stop_loss']:.2f}"), html.Td(f"{reading['tp3']:.2f}")]),
                    ])
                ], className="data-table"),
                html.P("Enter each position manually in MT5 using the same valid entry zone. Check the broker's minimum volume, volume step, spread and margin first. These are instructions only; no orders are sent.", className="muted")
            ], className="ai-note"),
            html.P(f"Evidence confidence: {a.get('confidence', 'N/A')}% • Evidence score, not a probability of profit.", className="muted")
        ])
    else:
        plan.append(html.Ul([html.Li(item) for item in reading.get("next_steps", [])]))
        plan.append(html.P(reading.get("instruction", "No trade levels are available until confirmation."), className="muted"))
    details.append(html.Div(plan, className="trade-reading"))
    quality = a.get("data_quality") or {}
    q_status = quality.get("status", "NOT REPORTED")
    q_notes = quality.get("issues", []) + quality.get("warnings", [])
    latest_candle = quality.get("latest_candle_open") or quality.get("latest_candle")
    expected_close = quality.get("expected_candle_close")
    age_seconds = quality.get("age_seconds")
    age_text = f"{age_seconds/60:.1f} minutes after candle close" if age_seconds is not None else "age unavailable"
    missing_opens = quality.get("missing_candle_opens", [])
    missing_text = (
        "Missing candle opens (UTC): " + ", ".join(missing_opens[:5])
        + (f" • plus {len(missing_opens)-5} more" if len(missing_opens)>5 else "")
        if missing_opens else "No expected candle opens are missing."
    )
    quote = data.get("live_quote") or {}
    quote_text = (
        f"SiftingIO live quote: Bid {quote.get('bid', '—')} • Ask {quote.get('ask', '—')} • "
        f"Spread {quote.get('spread', '—')} • Quote age {quote.get('age_seconds', '—')} sec • "
        f"Quote time (UTC): {quote.get('timestamp') or 'unavailable'} • Status: {quote.get('status', 'UNAVAILABLE')}"
        if quote.get("bid") is not None else
        f"SiftingIO live quote unavailable: {quote.get('reason', 'No quote returned.')}"
    )
    provider_as_of = quality.get("provider_as_of") or "not supplied"
    provider_age = quality.get("provider_as_of_age_seconds")
    provider_age_text = f"{provider_age/60:.1f} min old" if provider_age is not None else "age unavailable"
    details.append(html.Div([html.Div("DATA QUALITY", className="eyebrow"),
        html.Strong(f"{q_status} • {quality.get('bars', len(df))} candles • {quality.get('gap_count', 0)} gaps"),
        html.P(f"Historical source: SiftingIO • Feed symbol: {quality.get('provider_symbol', data.get('symbol','XAU/USD').replace('/',''))} • Latest candle OPEN (UTC): {latest_candle or 'unavailable'} • Expected CLOSE (UTC): {expected_close or 'unavailable'} • Age after close: {age_text}", className="muted"),
        html.P(f"Provider snapshot as_of (UTC): {provider_as_of} • Snapshot age: {provider_age_text} • Bars returned: {quality.get('provider_bars_returned', 'unknown')} • Response Date: {quality.get('response_date', 'not supplied')}", className="muted"),
        html.P(f"Gap events: {quality.get('gap_count', 0)} • Missing expected candles: {quality.get('missing_candle_count', 0)} • {missing_text}", className="muted"),
        html.P(quote_text + " • This is a SiftingIO quote, not a JustMarkets MT5 quote.", className="muted"),
        html.P("; ".join(q_notes) if q_notes else "OHLC bounds and freshness checks passed for the selected candle series.", className="muted")], className="ai-note"))
    perf = a.get("forward_performance") or performance_summary(data.get("symbol"))
    perf_summary = [
        html.Div("LIVE SIGNAL OBSERVATIONS", className="eyebrow"),
        html.Div([
            metric("RECORDED SIGNALS", str(perf.get("total_signals", 0))),
            metric("ENTRY ZONE TOUCHED", str(perf.get("entry_touched_open", 0) + perf.get("target_touched", 0) + perf.get("stop_touched", 0) + perf.get("ambiguous", 0))),
            metric("TP1 / TP2 / TP3 TOUCHED", f"{perf.get('target_touched', 0)} / {perf.get('target2_touched', 0)} / {perf.get('target3_touched', 0)}", "Feed-candle observations"),
            metric("STOP BEFORE TP1", str(perf.get("stop_touched", 0))),
            metric("OBSERVED TP1 RATE", f"{perf['observed_target_rate_pct']}%" if perf.get("observed_target_rate_pct") is not None else "—",
                   "Resolved level touches only")
        ], className="metrics-grid"),
        html.P(f"Unfilled signals: {perf.get('unfilled_signals', 0)} • Entry touched, still open: {perf.get('entry_touched_open', 0)} • Stops after partial TP: {perf.get('stop_after_partial', 0)} • Ambiguous OHLC sequence: {perf.get('ambiguous', 0)} • Legacy simulated records excluded: {perf.get('legacy_unverified', 0)}", className="muted")
    ]
    if perf.get("by_strategy"):
        perf_summary.append(html.H4("BY STRATEGY"))
        for strategy, stats in perf["by_strategy"].items():
            rate = f"{stats['observed_target_rate_pct']}% target-touch rate" if stats.get("observed_target_rate_pct") is not None else "No resolved observations"
            perf_summary.append(html.Div([
                html.Strong(strategy.replace("_", " ")),
                html.P(f"{stats['signals']} signals • {stats['targets']} target touches • {stats['stops']} stop touches • {stats['ambiguous']} ambiguous • {rate}", className="muted")
            ], className="session-row"))
    if perf.get("by_timeframe"):
        perf_summary.append(html.H4("BY TIMEFRAME"))
        for tf, stats in perf["by_timeframe"].items():
            rate = f"{stats['observed_target_rate_pct']}% target-touch rate" if stats.get("observed_target_rate_pct") is not None else "No resolved observations"
            perf_summary.append(html.Div([
                html.Strong(tf),
                html.P(f"{stats['signals']} signals • {stats['targets']} target touches • {stats['stops']} stop touches • {stats['ambiguous']} ambiguous • {rate}", className="muted")
            ], className="session-row"))
    perf_summary.append(html.P(perf.get("note", ""), className="muted"))
    perf_summary.append(html.P("Forward tracking records TP1, TP2 and TP3 touches separately from completed feed candles. Historical backtests use a simplified three-part exit model.", className="muted"))
    details.append(html.Div(perf_summary, className="ai-note"))
    independent_cards = []
    top_down = a.get("top_down") or {}
    timeframe_order = ["W1", "D1", "H4", "H1", "M30", "M15", "M5", "M1"]
    timeframe_analyses = data.get("timeframe_analyses", {})
    timeframe_errors = data.get("timeframe_errors", {})
    for label in timeframe_order:
        scan = timeframe_analyses.get(label)
        if scan:
            side = scan.get("decision", "WAIT")
            side_colour = "#40d99a" if side == "BUY" else "#ff718b" if side == "SELL" else "#f5c96a"
            display_side = f"{side} • LOCAL ONLY" if side in ("BUY", "SELL") else side
            levels = []
            if side in ("BUY", "SELL") and scan.get("entry_low") is not None:
                entry_mid = (float(scan["entry_low"]) + float(scan["entry_high"])) / 2
                risk = abs(entry_mid - float(scan["stop_loss"]))
                rr = abs(float(scan["tp1"]) - entry_mid) / risk if risk else None
                level_prefix = "LOCAL CANDIDATE • NOT FINAL — "
                levels = [
                    html.P(level_prefix + f"Entry zone  {scan['entry_low']:.2f} – {scan['entry_high']:.2f}"),
                    html.P(level_prefix + f"Stop loss  {scan['stop_loss']:.2f}   •   TP1  {scan['tp1']:.2f}"),
                    html.P(level_prefix + (f"TP2  {scan['tp2']:.2f}   •   TP3  {scan['tp3']:.2f}   •   R:R  1:{rr:.2f}" if rr is not None else "Risk/reward unavailable"))
                ]
            else:
                levels = [html.P(scan.get("reason", "No validated local setup."), className="muted")]
            independent_cards.append(html.Div([
                html.Div([html.Strong(label), html.Strong(display_side, style={"color": side_colour})],
                         className="timeframe-card-head"),
                html.P(f"{scan.get('strategy', 'WAIT_FOR_CONFIRMATION').replace('_', ' ')} • "
                       f"{scan.get('market_regime', 'Regime unavailable')}", className="muted"),
                *levels,
                html.P(f"Evidence score {scan.get('confidence', '—')}% • not a win probability", className="muted"),
                html.P(
                    f"Candle open (UTC): {(scan.get('data_quality') or {}).get('latest_candle_open') or (scan.get('data_quality') or {}).get('latest_candle') or 'timestamp unavailable'} • "
                    f"Expected close: {(scan.get('data_quality') or {}).get('expected_candle_close') or 'unavailable'} • "
                    f"Age after close: {((scan.get('data_quality') or {}).get('age_seconds')/60):.1f} min" 
                    if (scan.get('data_quality') or {}).get('age_seconds') is not None
                    else "Candle age unavailable; verify feed freshness.",
                    className="muted"
                )
            ], className="timeframe-card"))
        elif label in timeframe_errors:
            independent_cards.append(html.Div([
                html.Div([html.Strong(label), html.Strong("UNAVAILABLE", className="unavailable")],
                         className="timeframe-card-head"),
                html.P(timeframe_errors[label], className="muted")
            ], className="timeframe-card"))
        else:
            independent_cards.append(html.Div([
                html.Div([html.Strong(label), html.Strong("LOADING", className="muted")],
                         className="timeframe-card-head"),
                html.P("Independent scan has not returned yet.", className="muted")
            ], className="timeframe-card"))
    top_down_rows = []
    for step in top_down.get("steps", []):
        top_down_rows.append(html.Div([
            html.Strong(f"{step['timeframe']} • {step['bias']}"),
            html.Span(step["answer"]),
            html.P(step["question"], className="muted")
        ], className="session-row"))
    level_rows = []
    for label, levels in (top_down.get("key_levels") or {}).items():
        level_rows.append(html.P(
            f"{label} • 20-candle range high {levels['range_high']:.2f} / low {levels['range_low']:.2f} • latest close {levels['latest_close']:.2f}",
            className="muted"))
    stage = top_down.get("stage", top_down.get("authorization", "WAIT"))
    aligned = top_down.get("aligned") or {}
    aligned_path = aligned.get("path", [])
    conflicts = aligned.get("conflicts", [])
    stage_note = (
        "Aligned path: " + (" → ".join(aligned_path) if aligned_path else "waiting for a directional reading")
        + " • Conflicts: " + (", ".join(conflicts) if conflicts else "none detected")
    )
    details.append(html.Div([
        html.Div("STAGED TOP-DOWN TRADE PERMISSION", className="eyebrow"),
        html.Strong(stage),
        html.P(top_down.get("summary", "Waiting for timeframe research."), className="muted"),
        html.P(stage_note, className="muted"),
        *top_down_rows,
        html.H4("HIGHER-TIMEFRAME KEY LEVELS"),
        *(level_rows or [html.P("Weekly, daily and H4 levels are not available yet.", className="muted")]),
        html.P(top_down.get("method", ""), className="muted")
    ], className="ai-note"))
    details.append(html.Div([
        html.Div("INDEPENDENT TIMEFRAME RESEARCH", className="eyebrow"),
        html.P("Independent timeframe readings are research candidates only. Unless top-down permission is CONFIRMED, BUY/SELL labels and all displayed levels are provisional and are NOT trade authorization.", className="muted"),
        html.Div(independent_cards, className="timeframe-grid")
    ], className="ai-note"))
    details.append(html.P("Rule-based analysis • Live signals observed against subsequent completed market candles • No broker orders or automated execution.",className="disclaimer"))
    indicators = html.Ul([html.Li(f"EMA 20: {x.ema20.iloc[-1]:.2f}"),html.Li(f"EMA 50: {x.ema50.iloc[-1]:.2f}"),
        html.Li(f"EMA 200: {x.ema200.iloc[-1]:.2f}"),html.Li(f"RSI 14: {rsi_display}"),
        html.Li(f"ATR 14: {atr_display}"),
        html.Li(f"Structure trend: {a.get('market_regime', (a.get('smc') or {}).get('trend','Not confirmed'))}"),
        html.Li(f"Adaptive strategy: {a.get('strategy','WAIT_FOR_CONFIRMATION')}"),
        html.Li(f"Volatility regime: {(a.get('market_context') or {}).get('volatility_regime','Not available')}"),
        html.Li(f"EMA20 slope: {(a.get('market_context') or {}).get('ema20_slope_bias','Not available')}"),
        html.Li(f"Fibonacci: {(a.get('fibonacci') or {}).get('retracement_status','Unavailable')}"),
        html.Li('Timeframe scan: ' + ', '.join(k + ' ' + v for k,v in data.get('timeframe_scans',{}).items()))])
    patterns = html.Ul([html.Li(f"{p['name']} • {p['direction']} • {p.get('strength','evidence')}") for p in a.get("patterns",[])]) if a.get("patterns") else html.P("No completed-candle pattern met the current recognition rules.",className="muted")
    session_data = a.get("session_context") or {}
    session_cards = []
    active = session_data.get("active_sessions", [])
    session_cards.append(html.P(
        "Active: " + (", ".join(active).replace("_", " ") if active else "No tracked session currently active"),
        className="muted"
    ))
    if session_data.get("overlaps"):
        session_cards.append(html.P("Overlap: " + ", ".join(session_data["overlaps"]).replace("_", " / "), className="muted"))
    for name, item in session_data.get("sessions", {}).items():
        label = name.replace("_", " ")
        if item.get("status") in ("ACTIVE", "COMPLETE"):
            session_cards.append(html.Div([
                html.Strong(f"{label} • {item['status']}"),
                html.P(f"High {item['high']:.2f} | Low {item['low']:.2f} • {item['bars']} completed M15 bars"),
                html.P(
                    f"Previous completed range: H {item['previous_completed']['high']:.2f} / L {item['previous_completed']['low']:.2f}"
                    if item.get("previous_completed") else "Previous completed range not available.",
                    className="muted"
                )
            ], className="session-row"))
        else:
            session_cards.append(html.P(f"{label}: {item.get('reason', 'Range unavailable')}", className="muted"))
    for interaction in session_data.get("price_interactions", []):
        session_cards.append(html.P(
            f"{interaction['session'].replace('_',' ')}: {interaction['state'].replace('_',' ')}",
            className="muted"
        ))
    session_cards.append(html.P(session_data.get("method", session_data.get("reason", "")), className="muted"))

    news_data = a.get("news_context") or {}
    news_cards = [
        html.P(f"{news_data.get('provider', 'News feed')} • {news_data.get('window', 'Recent headlines')} • {news_data.get('status', 'UNAVAILABLE')}", className="muted")
    ]
    for article in news_data.get("articles", []):
        news_cards.append(html.Div([
            html.A(article["title"], href=article["url"], target="_blank", rel="noopener noreferrer"),
            html.P(f"{article.get('source', 'Source unavailable')} • Seen by GDELT: {article.get('seen_at_utc') or 'Time unavailable'}", className="muted")
        ], className="news-row"))
    if not news_data.get("articles"):
        news_message = (
            "News research is loading separately from the market analysis."
            if news_data.get("status") == "LOADING"
            else news_data.get("error", "No matching headlines were returned. Do not infer a news catalyst.")
        )
        news_cards.append(html.P(news_message, className="muted"))
    news_cards.append(html.P(news_data.get("timestamp_note", ""), className="muted"))
    calendar = news_data.get("economic_calendar") or {}
    news_cards.append(html.H4("UPCOMING USD ECONOMIC EVENTS"))
    news_cards.append(html.P(
        f"{calendar.get('provider', 'Calendar feed')} • {calendar.get('status', 'UNAVAILABLE')}",
        className="muted"
    ))
    for event in calendar.get("events", []):
        news_cards.append(html.Div([
            html.Strong(f"{event['impact'].upper()} • {event['title']}"),
            html.P(f"{event['time_eat']} • {event['time_utc']}"),
            html.P(
                f"Forecast: {event.get('forecast') or '—'} • Previous: {event.get('previous') or '—'}",
                className="muted"
            )
        ], className="news-row"))
    if not calendar.get("events"):
        calendar_message = (
            "Economic calendar is loading."
            if calendar.get("status") == "LOADING"
            else calendar.get("error", "No verified upcoming USD medium/high-impact events in the feed window.")
        )
        news_cards.append(html.P(calendar_message, className="muted"))
    news_cards.append(html.P(calendar.get("note", ""), className="muted"))
    return fig, metrics, card(details), indicators, patterns, html.Div(session_cards), html.Div(news_cards)


@server.get("/backtest/report")
def backtest_report_page():
    """Human-readable report; the existing JSON /backtest API remains unchanged."""
    symbol=request.args.get("symbol","XAU/USD")
    label=request.args.get("timeframe","M15").upper()
    mode=request.args.get("mode","SCALP").upper()
    if symbol not in ("XAU/USD","BTC/USD") or label not in INTERVALS or mode not in ("SCALP","SWING"):
        return "Unsupported symbol, timeframe or mode.",400
    try:
        if label=="M5":
            source=fetch_candles(symbol,"1min",1500)
            frame=derive_five_minute_candles(source,300,symbol)
        else:
            frame=fetch_candles(symbol,INTERVALS[label],600)
        report=run_backtest(frame,label,mode,max_signals=50,warmup=220)
        report.update({"symbol":symbol,"timeframe":label,"mode":mode,"candles_tested":len(frame)})
        return render_backtest_html(report)
    except Exception as exc:
        return f"Historical report unavailable: {str(exc)}",503


@server.get("/backtest")
def backtest_report():
    symbol=request.args.get("symbol","XAU/USD")
    label=request.args.get("timeframe","M15").upper()
    mode=request.args.get("mode","SCALP").upper()
    if symbol not in ("XAU/USD","BTC/USD") or label not in INTERVALS or mode not in ("SCALP","SWING"):
        return jsonify({"error":"Unsupported symbol, timeframe or mode."}),400
    interval=INTERVALS[label]
    try:
        if label=="M5":
            source=fetch_candles(symbol,"1min",1500)
            frame=derive_five_minute_candles(source,300,symbol)
        else:
            frame=fetch_candles(symbol,interval,600)
        report=run_backtest(frame,label,mode,max_signals=50,warmup=220)
        report.update({"symbol":symbol,"timeframe":label,"mode":mode,"candles_tested":len(frame)})
        return jsonify(report)
    except Exception as exc:
        return jsonify({"status":"UNAVAILABLE","error":str(exc)}),503


@server.get("/performance")
def forward_performance():
    symbol=request.args.get("symbol")
    if symbol and symbol not in ("XAU/USD","BTC/USD"):
        return jsonify({"error":"Unsupported symbol."}),400
    return jsonify(performance_summary(symbol))


@server.get("/metaapi/status")
def metaapi_status():
    """Read-only connectivity check for the explicitly configured demo account."""
    try:
        return jsonify(get_metaapi_snapshot())
    except MetaApiConfigurationError as exc:
        return jsonify({"status":"NOT_CONFIGURED","execution_enabled":False,"error":str(exc)}), 503
    except Exception as exc:
        return jsonify({"status":"UNAVAILABLE","execution_enabled":False,"error":str(exc)}), 503


@server.get("/health")
def health():
    return jsonify({"status":"ok","application":"Gold AI Analyzer Python Edition","data_validation":"enabled","historical_backtest":"available","forward_tracking":"available"})


@app.callback(
    Output("metaapi-status", "children"),
    Output("metaapi-job-store", "data"),
    Output("metaapi-check", "disabled"),
    Output("metaapi-check", "children"),
    Input("metaapi-check", "n_clicks"),
    Input("metaapi-poll", "n_intervals"),
    State("metaapi-job-store", "data"),
    prevent_initial_call=True,
)
def check_metaapi_connection(n_clicks, _poll_count, job_data):
    # Start the SDK work off the request thread and return visible progress
    # immediately. The polling branch only reads the Future's completion state.
    if ctx.triggered_id == "metaapi-check":
        with _METAAPI_LOCK:
            existing_id = (job_data or {}).get("job_id")
            existing = _METAAPI_JOBS.get(existing_id) if existing_id else None
            if existing and not existing.done():
                return html.Div("MetaApi check is already running…", className="muted"), job_data, True, "Checking…"
            job_id = str(time.time_ns())
            future = _METAAPI_EXECUTOR.submit(get_metaapi_snapshot)
            _METAAPI_JOBS[job_id] = future
        return html.Div("Checking MetaApi demo connection… this can take up to 45 seconds.", className="muted"), {"job_id": job_id}, True, "Checking…"

    job_id = (job_data or {}).get("job_id")
    if not job_id:
        return no_update, no_update, no_update, no_update
    with _METAAPI_LOCK:
        future = _METAAPI_JOBS.get(job_id)
    if future is None:
        return html.Div("Connection check expired. Tap the button to try again.", className="muted"), None, False, "Check MetaApi connection"
    if not future.done():
        return no_update, no_update, True, "Checking…"
    try:
        snapshot = future.result()
        account = snapshot.get("account") or {}
        price = snapshot.get("price") or {}
        positions = snapshot.get("positions") or []
        content = html.Div([
            html.Strong("CONNECTED • JustMarkets-Demo"),
            html.P(f"Symbol: {snapshot.get('symbol')} • Bid: {price.get('bid')} • Ask: {price.get('ask')}", className="muted"),
            html.P(f"Balance: {account.get('balance')} {account.get('currency') or ''} • Equity: {account.get('equity')}", className="muted"),
            html.P(f"Open positions: {len(positions)} • Trading permission: {account.get('trade_allowed')}", className="muted"),
            html.P("Read-only verification complete. Automatic execution remains disabled.", className="muted"),
        ])
    except Exception as exc:
        content = html.Div([
            html.Strong("MetaApi connection not verified"),
            html.P(str(exc), className="muted"),
            html.P("Check that the account is deployed and connected in MetaApi, and that XAUUSDm is available in the broker terminal.", className="muted"),
        ])
    finally:
        with _METAAPI_LOCK:
            _METAAPI_JOBS.pop(job_id, None)
    return content, None, False, "Check MetaApi connection"


@app.callback(
    Output("mt5-journal-status", "children"),
    Output("mt5-journal-summary", "children"),
    Input("mt5-journal-save", "n_clicks"),
    State("mt5-journal-timeframe", "value"),
    State("mt5-journal-side", "value"),
    State("mt5-journal-entry", "value"),
    State("mt5-journal-exit", "value"),
    State("mt5-journal-lots", "value"),
    State("mt5-journal-pnl", "value"),
    State("mt5-journal-strategy", "value"),
    prevent_initial_call=True,
)
def save_mt5_journal_trade(n_clicks, timeframe, side, entry, exit_price, lots, pnl, strategy):
    if not n_clicks:
        return no_update, no_update
    try:
        if any(value is None for value in (entry, exit_price, lots, pnl)):
            raise ValueError("Enter entry, exit, lot size and realized P&L after the trade is closed.")
        record_closed_trade(
            timeframe=timeframe, side=side, entry_price=entry, exit_price=exit_price,
            lot_size=lots, realized_pnl=pnl, strategy=strategy or "",
        )
        summary = trade_summary("XAU/USD")
        setup_lines = [
            html.P(f"{key}: {value['trades']} trades • {value['wins']} wins • Net P&L ${value['net_pnl']:.2f}")
            for key, value in summary["by_setup"].items()
        ]
        summary_view = html.Div([
            html.Div([
                metric("CLOSED MT5 TRADES", str(summary["total_trades"])),
                metric("WIN RATE", f"{summary['win_rate_pct']}%" if summary["win_rate_pct"] is not None else "—"),
                metric("NET REALIZED P&L", f"${summary['net_pnl']:.2f}"),
                metric("WINS / LOSSES", f"{summary['wins']} / {summary['losses']}"),
            ], className="metrics-grid"),
            *setup_lines,
            html.P(summary["note"], className="muted"),
        ])
        return "Completed MT5 trade saved.", summary_view
    except Exception as exc:
        return f"Trade not saved: {exc}", no_update


if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=int(os.getenv("PORT","8050")))
