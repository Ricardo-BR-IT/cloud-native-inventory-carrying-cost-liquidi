import pytest
import datetime
from handler import execute_action, handle_webhook

@pytest.fixture
def base_payload():
    return {
        "sku_id": "BR-99283-X",
        "current_stock_units": 450,
        "avg_daily_sales_velocity": 12.5,
        "unit_acquisition_cost": 89.9,
        "storage_cost_per_unit_monthly": 2.45,
        "target_liquidity_date": "2024-12-31",
        "enable_ai_anomaly_detection": True,
    }

def test_forecast_sku_liquidity_velocity_invariants(base_payload):
    """Test primary action with sample payload and verify numeric invariants."""
    result = execute_action("forecast_sku_liquidity_velocity", base_payload, {})
    
    assert "days_to_target" in result
    assert result["status"] == "OK"
    assert isinstance(result["forecasted_sales_units"], float)
    assert result["projected_stock_units"] >= 0
    assert result["liquidity_gap_units"] == result["projected_stock_units"]

def test_secondary_actions_edge_cases():
    """Test carrying cost impact with B2B edge-case values (zero stock)."""
    payload = {
        "sku_id": "ZERO-STOCK-001",
        "current_stock_units": 0,
        "unit_acquisition_cost": 100.0,
        "storage_cost_per_unit_monthly": 5.0,
        "target_liquidity_date": (datetime.date.today() + datetime.timedelta(days=30)).isoformat()
    }
    result = execute_action("calculate_carrying_cost_impact", payload, {})
    
    assert result["capital_tied_usd"] == 0.0
    assert result["total_carrying_cost_usd"] == 0.0
    assert result["status"] == "OK"

def test_handle_webhook_success(base_payload):
    """Verify handle_webhook correctly routes and processes an event."""
    response = handle_webhook("order.created", base_payload, {})
    
    assert response["handled"] is True
    assert response["event_type"] == "order.created"
    assert "result" in response
    assert "days_to_target" in response["result"]

def test_boundary_and_invalid_values():
    """Test resilience against invalid actions and missing payload fields."""
    # Test unsupported action
    with pytest.raises(ValueError, match="Unsupported action"):
        execute_action("invalid_action", {}, {})
        
    # Test missing fields
    incomplete_payload = {"sku_id": "TEST"}
    with pytest.raises(ValueError, match="Payload missing required fields"):
        execute_action("forecast_sku_liquidity_velocity", incomplete_payload, {})

    # Test unmapped webhook
    webhook_res = handle_webhook("unknown.event", {}, {})
    assert webhook_res["handled"] is False
    assert webhook_res["reason"] == "unmapped_event"

def test_executive_report_risk_score(base_payload):
    """Verify risk score calculation logic."""
    # Force high risk by setting stock to 10 and velocity to 100
    high_risk_payload = base_payload.copy()
    high_risk_payload["current_stock_units"] = 10
    high_risk_payload["avg_daily_sales_velocity"] = 100
    
    report = execute_action("generate_executive_liquidity_report", high_risk_payload, {})
    
    assert 0 <= report["risk_score_percent"] <= 100
    assert report["risk_score_percent"] > 0
    assert "forecast_details" in report
    assert "carrying_cost_details" in report