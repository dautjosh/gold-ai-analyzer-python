from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pandas as pd
import plotly.graph_objects as go
from dash import Dash, Input, Output, State, dcc, html, no_update
from flask import jsonify

from market_data import fetch_candles, MarketDataError
from analysis_engine import add_indicators
from research_engine import build_research
from multi_timeframe import INTERVALS, read_timeframe
from ai_research import add_ai_commentary

app = Dash(__name__, title="Gold AI Analyzer • Python", suppress_callback_exceptions=True)
server = app.server

BG = "#080d18"
PANEL = "#111a2b"
MUTED = "#8d9bb2"
ACCENT = "#a9b8ff"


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
                dcc.Dropdown(id="timeframe", options=[{"label":v,"value":k} for k,v in [("1min","M1"),("15min","M15"),("30min","M30"),("1h","H1"),("4h","H4"),("1day","D1")]], value="15min", clearable=False),
                dcc.Dropdown(id="mode", options=[{"label":"Scalping","value":"SCALP"},{"label":"Swing","value":"SWING"}], value="SCALP", clearable=False),
                html.Button("Refresh analysis", id="refresh", n_clicks=0)
            ], className="controls"),
            html.Div(id="feed-status", className="feed-status")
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
        html.Footer(["GOLD AI ANALYZER • PYTHON EDITION", html.Span("Analysis only • No automated trade execution")])
    ], className="container"),
    dcc.Store(id="market-store")
], className="app-shell")


@app.callback(
    Output("market-store","data"), Output("feed-status","children"), Output("error-box","children"),
    Input("refresh","n_clicks"), State("symbol","value"), State("timeframe","value"), State("mode","value"),
    prevent_initial_call=True
)
def refresh_market(n, symbol, timeframe, mode):
    try:
        # Fetch the six timeframe datasets concurrently. A small worker cap
        # reduces serial waiting without creating a large provider request burst.
        items = list(INTERVALS.items())
        with ThreadPoolExecutor(max_workers=3) as pool:
            frames = list(pool.map(
                lambda item: fetch_candles(symbol, item[1], 300), items
            ))
        scan_frames = {label: frame for (label, _), frame in zip(items, frames)}
        scans = {label: read_timeframe(scan_frames[label], label) for label, _ in items}
        selected_label = next(label for label, interval in INTERVALS.items() if interval == timeframe)
        df = scan_frames[selected_label]
        result = build_research(df, scans, mode)
        result["timeframe_scans"] = scans
        result = add_ai_commentary(result, symbol, timeframe, mode)
        payload = {"candles": df.tail(300).assign(datetime=df.datetime.astype(str)).to_dict("records"),
                   "analysis": result, "symbol": symbol, "timeframe": timeframe, "mode": mode,
                   "timeframe_scans": scans, "updated": datetime.now(timezone.utc).isoformat()}
        return payload, f"FRESH • {len(df)} completed candles • ANALYSED MODE: {mode} • Updated {datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}", ""
    except (MarketDataError, Exception) as exc:
        return no_update, "DATA UNAVAILABLE", html.Div(str(exc), className="error")


@app.callback(
    Output("chart","figure"), Output("metrics","children"), Output("decision-card","children"),
    Output("indicators","children"), Output("patterns","children"),
    Input("market-store","data")
)
def render_market(data):
    if not data:
        blank = go.Figure().update_layout(template="plotly_dark", paper_bgcolor=PANEL, plot_bgcolor=PANEL,
            annotations=[{"text":"Tap Refresh analysis to load validated market data","showarrow":False,"font":{"color":MUTED}}])
        return blank, [metric("LAST PRICE","—","Waiting for live data"), metric("RSI 14","—"), metric("ATR 14","—"), metric("MARKET BIAS","WAIT")], card("No market analysis yet. Refresh to fetch completed candles."), "Awaiting market data.", "No patterns detected yet."
    df = pd.DataFrame(data["candles"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    x = add_indicators(df)
    a = data["analysis"]
    fig = go.Figure()
    fig.add_trace(go.Candlestick(x=x.datetime, open=x.open, high=x.high, low=x.low, close=x.close, name="Price"))
    for col, name in [("ema20","EMA 20"),("ema50","EMA 50"),("ema200","EMA 200")]:
        fig.add_trace(go.Scatter(x=x.datetime, y=x[col], mode="lines", name=name, line={"width":1.2}))
    fig.update_layout(template="plotly_dark", paper_bgcolor=PANEL, plot_bgcolor=PANEL, font={"color":"#dce5f5"},
        margin={"l":8,"r":8,"t":12,"b":8}, xaxis_rangeslider_visible=False, legend={"orientation":"h","y":1.08},
        hovermode="x unified")
    price = f"{a.get('last_price', x.close.iloc[-1]):,.2f}"
    metrics = [metric("LAST PRICE",price,data["symbol"]), metric("RSI 14",f"{a.get('rsi',0):.1f}","Momentum context"),
        metric("ATR 14",f"{a.get('atr',0):.2f}","Volatility measure"), metric("MARKET BIAS",a["decision"],a.get("market_regime",(a.get("smc") or {}).get("trend","Trend unavailable")) )]
    decision = a["decision"]
    colour = "#40d99a" if decision == "BUY" else "#ff718b" if decision == "SELL" else "#f5c96a"
    details = [html.Div([html.Div("PYTHON RESEARCH ENGINE",className="eyebrow"), html.H2(decision,style={"color":colour}),
        html.P(a.get("reason",""))])]
    details.append(html.Div([html.Div("AI RESEARCH BRAIN",className="eyebrow"),
        html.P(a.get("ai_commentary","OpenAI research has not been requested.")),
        html.P("AI status: " + a.get("ai_status","NOT REQUESTED"),className="muted")],className="ai-note"))
    brain = a.get("brain_research")
    if brain:
        brain_items = [
            html.Li("Strategy assessment: " + brain.get("strategy_view","WAIT_FOR_CONFIRMATION").replace("_"," ")),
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
                metric("TAKE PROFIT 3", f"{reading['tp3']:.2f}")
            ], className="metrics-grid"),
            html.P(reading.get("instruction", ""), className="muted"),
            html.P(f"Evidence confidence: {a.get('confidence', 'N/A')}% • Not a probability of profit.", className="muted")
        ])
    else:
        plan.append(html.Ul([html.Li(item) for item in reading.get("next_steps", [])]))
        plan.append(html.P(reading.get("instruction", "No trade levels are available until confirmation."), className="muted"))
    details.append(html.Div(plan, className="trade-reading"))
    details.append(html.P("Rule-based analysis • Not independently backtested • No orders are placed.",className="disclaimer"))
    indicators = html.Ul([html.Li(f"EMA 20: {x.ema20.iloc[-1]:.2f}"),html.Li(f"EMA 50: {x.ema50.iloc[-1]:.2f}"),
        html.Li(f"EMA 200: {x.ema200.iloc[-1]:.2f}"),html.Li(f"RSI 14: {a.get('rsi',0):.1f}"),
        html.Li(f"ATR 14: {a.get('atr',0):.2f}"),
        html.Li(f"Structure trend: {a.get('market_regime', (a.get('smc') or {}).get('trend','Not confirmed'))}"),
        html.Li(f"Adaptive strategy: {a.get('strategy','WAIT_FOR_CONFIRMATION')}"),
        html.Li(f"Fibonacci: {(a.get('fibonacci') or {}).get('retracement_status','Unavailable')}"),
        html.Li('Timeframe scan: ' + ', '.join(k + ' ' + v for k,v in data.get('timeframe_scans',{}).items()))])
    patterns = html.Ul([html.Li(f"{p['name']} • {p['direction']} • {p.get('strength','evidence')}") for p in a.get("patterns",[])]) if a.get("patterns") else html.P("No completed-candle pattern met the current recognition rules.",className="muted")
    return fig, metrics, card(details), indicators, patterns


@server.get("/health")
def health():
    return jsonify({"status":"ok","application":"Gold AI Analyzer Python Edition"})


if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=int(os.getenv("PORT","8050")))
