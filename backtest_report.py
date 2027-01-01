"""Responsive, dependency-light HTML renderer for historical backtest reports."""
from __future__ import annotations
from html import escape


def _fmt(value, suffix=""):
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:,.3f}{suffix}"
    return f"{escape(str(value))}{suffix}"


def render_backtest_html(report: dict) -> str:
    symbol = escape(str(report.get("symbol", "Market")))
    timeframe = escape(str(report.get("timeframe", "—")))
    mode = escape(str(report.get("mode", "—")))
    metrics = report.get("metrics") or {}
    strategies = report.get("metrics", {}).get("by_strategy") or {}
    trades = report.get("trades") or []
    status = escape(str(report.get("status", "UNAVAILABLE")))
    sample = metrics.get("sample_quality", "EARLY")
    sample_note = {
        "EARLY": "Fewer than 10 closed trades: treat these results as preliminary, not a reliable strategy ranking.",
        "DEVELOPING": "10–29 closed trades: useful for monitoring, but more observations are needed.",
        "LARGER SAMPLE": "30 or more closed trades: a larger sample, but still not a guarantee of future performance.",
    }.get(sample, "Sample size is limited.")
    def metric_card(label, value, note=""):
        return (f'<div class="metric"><span>{escape(label)}</span><strong>{value}</strong>'
                f'<small>{escape(note)}</small></div>')
    cards = "".join([
        metric_card("Closed trades", _fmt(metrics.get("closed_trades"), ""), f"{metrics.get('wins',0)} wins / {metrics.get('losses',0)} losses"),
        metric_card("Observed win rate", _fmt(metrics.get("win_rate_pct"), "%"), "Historical simulation only"),
        metric_card("Profit factor", _fmt(metrics.get("profit_factor")), "Gross wins ÷ gross losses"),
        metric_card("Expectancy", _fmt(metrics.get("expectancy_r"), " R"), "Average R per closed trade"),
        metric_card("Max drawdown", _fmt(metrics.get("max_drawdown_r"), " R"), "Peak-to-trough in cumulative R"),
        metric_card("Net result", _fmt(metrics.get("net_pnl_price_units")), "Price units; not account currency"),
        metric_card("TP1 / TP2 / TP3", f"{metrics.get('tp1_hits',0)} / {metrics.get('tp2_hits',0)} / {metrics.get('tp3_hits',0)}", "Partial exits reached"),
    ])
    strategy_rows = []
    for name, stats in sorted(strategies.items(), key=lambda item: (item[1].get("expectancy_r") is None, -(item[1].get("expectancy_r") or 0))):
        strategy_rows.append(
            "<tr>" + "".join([
                f"<td>{escape(str(name).replace('_',' '))}</td>",
                f"<td>{stats.get('closed',0)}</td>",
                f"<td>{stats.get('wins',0)} / {stats.get('losses',0)}</td>",
                f"<td>{_fmt(stats.get('win_rate_pct'), '%')}</td>",
                f"<td>{_fmt(stats.get('expectancy_r'), ' R')}</td>",
                f"<td>{_fmt(stats.get('profit_factor'))}</td>",
                f"<td>{escape(str(stats.get('sample_quality','EARLY')))}</td>",
            ]) + "</tr>"
        )
    strategy_body = "".join(strategy_rows) or '<tr><td colspan="7">No closed strategy results yet.</td></tr>'
    trade_rows = []
    for trade in reversed(trades):
        trade_rows.append("<tr>" + "".join([
            f"<td>{escape(str(trade.get('signal_time','—'))[:19])}</td>",
            f"<td>{escape(str(trade.get('side','—')))}</td>",
            f"<td>{escape(str(trade.get('strategy','—')).replace('_',' '))}</td>",
            f"<td>{_fmt(trade.get('entry'))}</td>",
            f"<td>{_fmt(trade.get('stop'))}</td>",
            f"<td>{_fmt(trade.get('target'))}</td>",
            f"<td>{'Y' if trade.get('tp1_hit') else '—'} / {'Y' if trade.get('tp2_hit') else '—'} / {'Y' if trade.get('tp3_hit') else '—'}</td><td>{escape(str(trade.get('outcome','—')))}</td>",
            f"<td>{_fmt(trade.get('r_multiple'), ' R')}</td>",
        ]) + "</tr>")
    trade_body = "".join(trade_rows) or '<tr><td colspan="9">No qualifying historical signals were found in this sample.</td></tr>'
    limitations = escape(str(report.get("limitations", "")))
    method = escape(str(report.get("method", "")))
    note = escape(str(report.get("note", "")))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Historical Strategy Report • {symbol}</title>
<style>
:root{{--bg:#080d18;--panel:#111a2b;--line:#26344a;--text:#e7edf7;--muted:#94a3b8;--gold:#d8b45a;--green:#42d6a0;--red:#ff718b}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 Inter,system-ui,Arial,sans-serif}}
main{{max-width:1120px;margin:auto;padding:28px 18px 60px}}a{{color:var(--gold)}}.top{{display:flex;justify-content:space-between;gap:16px;align-items:center;flex-wrap:wrap}}
.kicker{{color:var(--gold);font-size:11px;font-weight:800;letter-spacing:.16em}}h1{{font-size:clamp(25px,5vw,38px);margin:8px 0}}h2{{font-size:17px;margin:0 0 14px}}.muted,small{{color:var(--muted)}}
.meta{{color:var(--muted);margin:4px 0 22px}}.pill{{border:1px solid var(--line);border-radius:999px;padding:6px 11px;color:var(--gold);font-weight:700}}
.metrics{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:20px 0}}
.metric,.panel{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px}}
.metric span,.metric small{{display:block;color:var(--muted)}}.metric strong{{display:block;font-size:25px;margin:6px 0;overflow-wrap:anywhere}}
.panel{{margin:16px 0;overflow:hidden}}.notice{{border-left:3px solid var(--gold);padding:12px 14px;background:#171f2c;color:#e7edf7;border-radius:8px;margin:14px 0}}
.table-wrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;min-width:720px}}th,td{{padding:11px 10px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap}}th{{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.08em}}td{{font-size:13px}}
footer{{color:var(--muted);font-size:12px;margin-top:20px}}@media(max-width:650px){{main{{padding:20px 12px 40px}}.metrics{{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}.metric{{padding:12px}}.metric strong{{font-size:20px}}}}
</style></head><body><main>
<div class="top"><div><div class="kicker">GOLD AI ANALYZER • PYTHON EDITION</div><h1>Historical strategy report</h1>
<div class="meta">{symbol} · {timeframe} · {mode} · {report.get('candles_tested',0)} candles tested</div></div><span class="pill">{status}</span></div>
<div class="notice"><strong>Sample assessment: {escape(str(sample))}.</strong> {sample_note}</div>
<section class="metrics">{cards}</section>
<section class="panel"><h2>Strategy comparison</h2><p class="muted">Ranked by historical expectancy (R). Strategies with no closed trades are not ranked. R is normalized to the initial stop distance.</p>
<div class="table-wrap"><table><thead><tr><th>Strategy</th><th>Closed</th><th>Wins / losses</th><th>Win rate</th><th>Expectancy</th><th>Profit factor</th><th>Sample</th></tr></thead><tbody>{strategy_body}</tbody></table></div></section>
<section class="panel"><h2>Historical signal log</h2><div class="table-wrap"><table><thead><tr><th>Signal time (UTC)</th><th>Side</th><th>Strategy</th><th>Entry</th><th>Stop</th><th>TP1</th><th>TP1 / TP2 / TP3 hit</th><th>Outcome</th><th>Result</th></tr></thead><tbody>{trade_body}</tbody></table></div></section>
<section class="panel"><h2>Method & limitations</h2><p>{method}</p><p class="muted">{limitations}</p><p class="muted">{note}</p></section>
<footer>Research simulation only. Historical outcomes are not broker fills, account returns, or a promise of future performance. No orders are placed.</footer>
<p><a href="/">← Return to dashboard</a></p></main></body></html>"""
