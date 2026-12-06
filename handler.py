"""
handler.py
Core logic for Cloud‑Native Inventory Carrying Cost & Liquidity Optimizer.
All calculations are pure Python using only the standard library (and optional httpx).
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import math
import re
from typing import Any, Dict, Optional, Tuple

# Optional httpx for live BigQuery calls when an access token is supplied.
try:
    import httpx  # type: ignore
except Exception:  # pragma: no cover
    httpx = None  # type: ignore


# --------------------------------------------------------------------------- #
# Helper utilities
# --------------------------------------------------------------------------- #
def _parse_date(date_str: str) -> datetime.date:
    """Parse ISO‑8601 date string to a date object."""
    return datetime.datetime.strptime(date_str, "%Y-%m-%d").date()


def _days_between(start: datetime.date, end: datetime.date) -> int:
    """Return inclusive day count between two dates (non‑negative)."""
    return max((end - start).days, 0)


def _mod11_checksum(number: str) -> int:
    """
    Compute Mod‑11 checksum (used for CPF/CNPJ validation).
    Returns the checksum digit (0‑9 or 10 for 'X').
    """
    weights = list(range(len(number) + 1, 1, -1))
    total = sum(int(d) * w for d, w in zip(number, weights))
    remainder = total % 11
    return 0 if remainder < 2 else 11 - remainder


def validate_mod11(number: str) -> bool:
    """Validate a numeric string using Mod‑11 checksum (last digit is checksum)."""
    if not number.isdigit() or len(number) < 2:
        return False
    body, check = number[:-1], number[-1]
    return _mod11_checksum(body) == int(check)


def _crc16_ccitt(data: bytes) -> int:
    """Calculate CRC‑16‑CCITT (XModem) checksum."""
    crc = 0x0000
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = (crc << 1) ^ 0x1021 if (crc & 0x8000) else crc << 1
            crc &= 0xFFFF
    return crc


def compute_crc16_hex(payload: str) -> str:
    """Return CRC‑16‑CCITT checksum as 4‑character upper‑case hex."""
    return f"{_crc16_ccitt(payload.encode('utf-8')):04X}"


def verify_hmac(message: str, signature: str, secret: str) -> bool:
    """Verify HMAC‑SHA256 signature (hex encoded)."""
    mac = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, signature)


def _bigquery_sync(
    query: str,
    access_token: str,
    project: str = "my-gcp-project",
) -> Dict[str, Any]:
    """
    Minimal BigQuery REST call – returns JSON response.
    Offline tests ignore this; it only runs when httpx is available and a token is supplied.
    """
    if httpx is None:
        raise RuntimeError("httpx library not available for BigQuery sync")
    url = f"https://bigquery.googleapis.com/bigquery/v2/projects/{project}/queries"
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    body = {"query": query, "useLegacySql": False}
    resp = httpx.post(url, headers=headers, json=body, timeout=10.0)
    resp.raise_for_status()
    return resp.json()


# --------------------------------------------------------------------------- #
# Core action implementations
# --------------------------------------------------------------------------- #
def _forecast_sku_liquidity_velocity(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Forecast days to deplete stock and remaining units at target date.
    Simple linear projection based on avg_daily_sales_velocity.
    """
    today = datetime.date.today()
    target = _parse_date(payload["target_liquidity_date"])
    days_to_target = _days_between(today, target)

    avg_vel = float(payload["avg_daily_sales_velocity"])
    forecasted_sales = avg_vel * days_to_target
    projected_stock = max(payload["current_stock_units"] - forecasted_sales, 0)

    result = {
        "days_to_target": days_to_target,
        "forecasted_sales_units": round(forecasted_sales, 2),
        "projected_stock_units": round(projected_stock, 2),
        "liquidity_gap_units": max(projected_stock, 0),
        "status": "OK" if projected_stock >= 0 else "UNDERSTOCK",
    }

    # Optional live forecast via BigQuery AI.FORECAST (stubbed)
    token = payload.get("tenant_ctx", {}).get("access_token")
    if token:
        try:
            bq_query = (
                f"SELECT * FROM ML.FORECAST(MODEL `project.dataset.sku_forecast_model`, "
                f"STRUCT({avg_vel} AS avg_daily_sales, {payload['current_stock_units']} AS current_stock, "
                f"{days_to_target} AS days_ahead))"
            )
            bq_resp = _bigquery_sync(bq_query, token)
            result["bigquery_forecast"] = bq_resp
        except Exception:  # pragma: no cover
            result["bigquery_error"] = "Unable to fetch live forecast"

    return result


def _calculate_carrying_cost_impact(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Compute total carrying cost = cost of capital + storage cost.
    Cost of capital is annualized (default 8 %); storage cost prorated to months remaining.
    """
    today = datetime.date.today()
    target = _parse_date(payload["target_liquidity_date"])
    months_remaining = max(((target.year - today.year) * 12 + target.month - today.month), 0)

    stock_units = float(payload["current_stock_units"])
    unit_cost = float(payload["unit_acquisition_cost"])
    storage_per_unit = float(payload["storage_cost_per_unit_monthly"])

    capital_tied = stock_units * unit_cost
    cost_of_capital_rate = 0.08  # 8 % annual
    cost_of_capital = capital_tied * cost_of_capital_rate * (months_remaining / 12)

    storage_cost = stock_units * storage_per_unit * months_remaining

    total_carrying = cost_of_capital + storage_cost

    return {
        "capital_tied_usd": round(capital_tied, 2),
        "months_remaining": months_remaining,
        "cost_of_capital_usd": round(cost_of_capital, 2),
        "storage_cost_usd": round(storage_cost, 2),
        "total_carrying_cost_usd": round(total_carrying, 2),
        "status": "OK",
    }


def _generate_executive_liquidity_report(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Produce a high‑level KPI report for executives.
    Aggregates stock value, projected liquidity gap, and risk score.
    """
    # Base calculations
    forecast = _forecast_sku_liquidity_velocity(payload)
    carrying = _calculate_carrying_cost_impact(payload)

    # Risk scoring (simple heuristic)
    gap = forecast["liquidity_gap_units"]
    risk_score = min(100, max(0, int((gap / payload["current_stock_units"]) * 100)))
    if payload.get("enable_ai_anomaly_detection"):
        risk_score = min(100, risk_score + 15)  # bump risk if anomalies enabled

    report = {
        "sku_id": payload["sku_id"],
        "total_stock_value_usd": carrying["capital_tied_usd"],
        "projected_liquidity_gap_units": gap,
        "total_carrying_cost_usd": carrying["total_carrying_cost_usd"],
        "risk_score_percent": risk_score,
        "forecast_details": forecast,
        "carrying_cost_details": carrying,
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
    }
    return report


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def execute_action(action: str, payload: dict, tenant_ctx: dict) -> dict:
    """
    Dispatches the requested action and returns a structured result.
    Raises ValueError for unknown actions or malformed payloads.
    """
    # Basic payload validation
    required_keys = {
        "forecast_sku_liquidity_velocity": {
            "sku_id",
            "current_stock_units",
            "avg_daily_sales_velocity",
            "unit_acquisition_cost",
            "storage_cost_per_unit_monthly",
            "target_liquidity_date",
        },
        "calculate_carrying_cost_impact": {
            "sku_id",
            "current_stock_units",
            "unit_acquisition_cost",
            "storage_cost_per_unit_monthly",
            "target_liquidity_date",
        },
        "generate_executive_liquidity_report": {
            "sku_id",
            "current_stock_units",
            "avg_daily_sales_velocity",
            "unit_acquisition_cost",
            "storage_cost_per_unit_monthly",
            "target_liquidity_date",
        },
    }

    if action not in required_keys:
        raise ValueError(f"Unsupported action: {action}")

    missing = required_keys[action] - payload.keys()
    if missing:
        raise ValueError(f"Payload missing required fields for {action}: {missing}")

    # Attach tenant context for internal helpers that may need it
    payload["tenant_ctx"] = tenant_ctx

    if action == "forecast_sku_liquidity_velocity":
        return _forecast_sku_liquidity_velocity(payload)
    if action == "calculate_carrying_cost_impact":
        return _calculate_carrying_cost_impact(payload)
    if action == "generate_executive_liquidity_report":
        return _generate_executive_liquidity_report(payload)

    # Should never reach here
    raise ValueError(f"Unhandled action: {action}")


def handle_webhook(event_type: str, payload: dict, tenant_ctx: dict) -> dict:
    """
    Interpret BigQuery‑related webhook events and trigger the appropriate action.
    Returns a dict indicating handling status and the action result.
    """
    # Mapping of webhook events to actions
    event_action_map = {
        "order.created": "forecast_sku_liquidity_velocity",
        "order.paid": "forecast_sku_liquidity_velocity",
        "invoice.payment_failed": "calculate_carrying_cost_impact",
        "PAYMENT_OVERDUE": "calculate_carrying_cost_impact",
        "liquidity.report_requested": "generate_executive_liquidity_report",
    }

    action = event_action_map.get(event_type)
    if not action:
        return {"handled": False, "event_type": event_type, "reason": "unmapped_event"}

    try:
        result = execute_action(action, payload, tenant_ctx)
        return {
            "handled": True,
            "event_type": event_type,
            "action": action,
            "result": result,
        }
    except Exception as exc:  # pragma: no cover
        return {
            "handled": False,
            "event_type": event_type,
            "error": str(exc),
        }


# --------------------------------------------------------------------------- #
# Example usage (removed in production; kept for clarity in tests)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":  # pragma: no cover
    sample_payload = {
        "sku_id": "BR-99283-X",
        "current_stock_units": 450,
        "avg_daily_sales_velocity": 12.5,
        "unit_acquisition_cost": 89.9,
        "storage_cost_per_unit_monthly": 2.45,
        "target_liquidity_date": "2024-12-31",
        "enable_ai_anomaly_detection": True,
    }
    ctx = {}
    print(json.dumps(execute_action("generate_executive_liquidity_report", sample_payload, ctx), indent=2))