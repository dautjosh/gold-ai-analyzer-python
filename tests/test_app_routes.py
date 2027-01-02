from app import server


def test_health_reports_quality_and_research_features():
    response=server.test_client().get("/health")
    assert response.status_code==200
    body=response.get_json()
    assert body["status"]=="ok"
    assert body["data_validation"]=="enabled"
    assert body["historical_backtest"]=="available"
    assert body["forward_tracking"]=="available"


def test_backtest_rejects_unknown_symbol_before_provider_access():
    response=server.test_client().get("/backtest?symbol=INVALID&timeframe=M15")
    assert response.status_code==400


def test_forward_performance_endpoint_returns_empty_safe_summary():
    response=server.test_client().get("/performance?symbol=BTC%2FUSD")
    assert response.status_code==200
    body=response.get_json()
    assert "total_signals" in body
    assert "by_strategy" in body


def test_historical_backtest_report_is_readable_html(monkeypatch):
    import app as app_module
    import pandas as pd
    monkeypatch.setattr(app_module,"fetch_candles",lambda *args,**kwargs: pd.DataFrame({
        "datetime":pd.date_range("2026-01-01",periods=260,freq="15min",tz="UTC"),
        "open":[100.0]*260,"high":[101.0]*260,"low":[99.0]*260,
        "close":[100.0]*260,"volume":[10]*260
    }))
    monkeypatch.setattr(app_module,"run_backtest",lambda *args,**kwargs:{
        "status":"READY","trades":[],"metrics":{"closed_trades":0,"sample_quality":"EARLY"},
        "method":"Test method","limitations":"Test limitations"
    })
    response=server.test_client().get("/backtest/report?symbol=XAU%2FUSD&timeframe=M15&mode=SCALP")
    assert response.status_code==200
    assert "Historical strategy report" in response.get_data(as_text=True)
    assert response.mimetype=="text/html"


def test_metaapi_status_is_safe_when_credentials_are_missing(monkeypatch):
    import app as app_module
    monkeypatch.delenv("METAAPI_TOKEN", raising=False)
    monkeypatch.delenv("METAAPI_ACCOUNT_ID", raising=False)
    response = server.test_client().get("/metaapi/status")
    assert response.status_code == 503
    body = response.get_json()
    assert body["status"] == "NOT_CONFIGURED"
    assert body["execution_enabled"] is False


def test_metaapi_status_returns_snapshot_without_exposing_credentials(monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "get_metaapi_snapshot", lambda: {
        "status": "CONNECTED", "server": "JustMarkets-Demo",
        "symbol": "XAUUSDm", "execution_enabled": False,
        "account": {"balance": 1000.0}, "positions": [], "price": {"bid": 2000.0, "ask": 2000.2},
    })
    response = server.test_client().get("/metaapi/status")
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "CONNECTED"
    assert body["server"] == "JustMarkets-Demo"
    assert body["symbol"] == "XAUUSDm"
    assert body["execution_enabled"] is False
    assert "token" not in str(body).lower()
