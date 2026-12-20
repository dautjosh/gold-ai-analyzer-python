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
