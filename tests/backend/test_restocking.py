"""
Tests for restocking order API endpoints.
"""
from datetime import datetime, timedelta

import pytest

import mock_data


@pytest.fixture(autouse=True)
def clear_restocking_orders():
    """Restocking orders live in a module-level list; reset it so tests stay independent."""
    mock_data.restocking_orders.clear()
    yield
    mock_data.restocking_orders.clear()


def get_forecast(client, sku):
    forecasts = client.get("/api/demand").json()
    return next(f for f in forecasts if f["item_sku"] == sku)


class TestRestockingEndpoints:
    """Test suite for restocking order endpoints."""

    def test_get_restocking_orders_empty(self, client):
        """Test that no restocking orders exist initially."""
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restocking_order(self, client):
        """Test creating a restocking order with valid items."""
        payload = {
            "budget": 100000,
            "items": [
                {"item_sku": "WDG-001", "quantity": 150},
                {"item_sku": "MTR-304", "quantity": 10},
            ],
        }
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["order_number"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert order["budget"] == 100000
        assert len(order["items"]) == 2

        for field in ["id", "items", "total_cost", "lead_time_days", "submitted_at", "expected_delivery"]:
            assert field in order

    def test_restocking_order_total_calculation(self, client):
        """Test that line totals and order total use server-side unit costs."""
        widget = get_forecast(client, "WDG-001")
        gasket = get_forecast(client, "GSK-203")

        payload = {
            "budget": 100000,
            "items": [
                {"item_sku": "WDG-001", "quantity": 150},
                {"item_sku": "GSK-203", "quantity": 100},
            ],
        }
        order = client.post("/api/restocking-orders", json=payload).json()

        expected_total = widget["unit_cost"] * 150 + gasket["unit_cost"] * 100
        assert abs(order["total_cost"] - expected_total) < 0.01

        for item in order["items"]:
            assert abs(item["line_total"] - item["unit_cost"] * item["quantity"]) < 0.01

    def test_restocking_order_lead_time_is_max(self, client):
        """Test that order lead time equals the slowest item's lead time."""
        filters = get_forecast(client, "FLT-405")
        motor = get_forecast(client, "MTR-304")

        payload = {
            "budget": 100000,
            "items": [
                {"item_sku": "FLT-405", "quantity": 10},
                {"item_sku": "MTR-304", "quantity": 1},
            ],
        }
        order = client.post("/api/restocking-orders", json=payload).json()

        assert order["lead_time_days"] == max(filters["lead_time_days"], motor["lead_time_days"])

        submitted_at = datetime.fromisoformat(order["submitted_at"])
        expected_delivery = datetime.fromisoformat(order["expected_delivery"])
        assert expected_delivery - submitted_at == timedelta(days=order["lead_time_days"])

    def test_restocking_order_appears_in_list(self, client):
        """Test that created orders are listed newest first."""
        client.post("/api/restocking-orders", json={"budget": 10000, "items": [{"item_sku": "WDG-001", "quantity": 1}]})
        client.post("/api/restocking-orders", json={"budget": 10000, "items": [{"item_sku": "GSK-203", "quantity": 1}]})

        data = client.get("/api/restocking-orders").json()
        assert [o["order_number"] for o in data] == ["RST-0002", "RST-0001"]

    def test_restocking_order_ignores_client_price(self, client):
        """Test that a client-supplied unit_cost cannot lower the order total."""
        widget = get_forecast(client, "WDG-001")
        payload = {
            "budget": 100000,
            "items": [{"item_sku": "WDG-001", "quantity": 10, "unit_cost": 0.01}],
        }
        order = client.post("/api/restocking-orders", json=payload).json()

        assert order["items"][0]["unit_cost"] == widget["unit_cost"]
        assert abs(order["total_cost"] - widget["unit_cost"] * 10) < 0.01

    def test_restocking_order_over_budget(self, client):
        """Test that an order exceeding the budget is rejected and not stored."""
        payload = {"budget": 10, "items": [{"item_sku": "MTR-304", "quantity": 5}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
        assert "exceeds budget" in response.json()["detail"].lower()

        assert client.get("/api/restocking-orders").json() == []

    def test_restocking_order_unknown_sku(self, client):
        """Test that an unknown SKU is rejected."""
        payload = {"budget": 10000, "items": [{"item_sku": "NOPE-999", "quantity": 1}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
        assert "unknown sku" in response.json()["detail"].lower()

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_restocking_order_non_positive_quantity(self, client, quantity):
        """Test that zero or negative quantities are rejected."""
        payload = {"budget": 10000, "items": [{"item_sku": "WDG-001", "quantity": quantity}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
        assert "quantity" in response.json()["detail"].lower()

    def test_restocking_order_duplicate_sku(self, client):
        """Test that the same SKU cannot appear twice in one order."""
        payload = {
            "budget": 10000,
            "items": [
                {"item_sku": "WDG-001", "quantity": 1},
                {"item_sku": "WDG-001", "quantity": 2},
            ],
        }
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
        assert "duplicate" in response.json()["detail"].lower()

    def test_restocking_order_empty_items(self, client):
        """Test that an order with no items fails validation."""
        response = client.post("/api/restocking-orders", json={"budget": 10000, "items": []})
        assert response.status_code == 422

    @pytest.mark.parametrize("budget", ["Infinity", "-Infinity", "NaN"])
    def test_restocking_order_non_finite_budget_rejected(self, client, budget):
        """Test that Infinity/NaN budgets can't bypass the budget check."""
        # json= would refuse to serialise these, so send the raw literal.
        response = client.post(
            "/api/restocking-orders",
            content='{"budget": %s, "items": [{"item_sku": "MTR-304", "quantity": 1000}]}' % budget,
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 400
        assert client.get("/api/restocking-orders").json() == []

    def test_restocking_order_budget_equal_to_total_accepted(self, client):
        """Test the boundary: an order costing exactly the budget is accepted."""
        widget = get_forecast(client, "WDG-001")
        budget = round(widget["unit_cost"] * 10, 2)
        payload = {"budget": budget, "items": [{"item_sku": "WDG-001", "quantity": 10}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 201

    def test_restocking_order_zero_budget(self, client):
        """Test that a zero budget can't buy anything."""
        payload = {"budget": 0, "items": [{"item_sku": "WDG-001", "quantity": 1}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400

    def test_restocking_order_rejected_does_not_consume_order_number(self, client):
        """Test that a failed order doesn't leave a gap in order numbers."""
        client.post("/api/restocking-orders", json={"budget": 1, "items": [{"item_sku": "MTR-304", "quantity": 1}]})
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 10000, "items": [{"item_sku": "WDG-001", "quantity": 1}]},
        )
        assert response.json()["order_number"] == "RST-0001"

    @pytest.mark.parametrize("quantity", [1.5, "ten"])
    def test_restocking_order_invalid_quantity_type(self, client, quantity):
        """Test that non-integer quantities fail validation with a list-shaped detail."""
        payload = {"budget": 10000, "items": [{"item_sku": "WDG-001", "quantity": quantity}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 422
        # The frontend formats 422s differently from 400s because detail is a list here.
        assert isinstance(response.json()["detail"], list)

    def test_restocking_order_negative_budget(self, client):
        """Test that a negative budget is rejected."""
        payload = {"budget": -1, "items": [{"item_sku": "WDG-001", "quantity": 1}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
