"""
Tests for purchase order API endpoints.
"""
import pytest

import mock_data


@pytest.fixture(autouse=True)
def clean_purchase_orders():
    """Purchase orders live in a module-level list; isolate every test from the others."""
    original = list(mock_data.purchase_orders)
    mock_data.purchase_orders.clear()
    yield
    mock_data.purchase_orders[:] = original


def valid_payload(backlog_item_id="1", **overrides):
    payload = {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Acme Supply Co",
        "quantity": 350,
        "unit_cost": 12.5,
        "expected_delivery_date": "2025-11-15",
        "notes": "Rush order",
    }
    payload.update(overrides)
    return payload


class TestPurchaseOrderEndpoints:
    """Test suite for purchase order endpoints."""

    def test_create_purchase_order(self, client):
        """Test creating a purchase order for a backlog item."""
        response = client.post("/api/purchase-orders", json=valid_payload())
        assert response.status_code == 201

        po = response.json()
        assert po["id"] == "PO-0001"
        assert po["backlog_item_id"] == "1"
        assert po["supplier_name"] == "Acme Supply Co"
        assert po["quantity"] == 350
        assert po["unit_cost"] == 12.5
        assert po["expected_delivery_date"] == "2025-11-15"
        assert po["status"] == "Pending"
        assert po["notes"] == "Rush order"
        assert len(po["created_date"]) == 10

    def test_create_purchase_order_without_notes(self, client):
        """Test that notes are optional."""
        payload = valid_payload()
        del payload["notes"]
        response = client.post("/api/purchase-orders", json=payload)
        assert response.status_code == 201
        assert response.json()["notes"] is None

    def test_supplier_name_is_trimmed(self, client):
        """Test that surrounding whitespace is stripped from the supplier name."""
        response = client.post("/api/purchase-orders", json=valid_payload(supplier_name="  Acme  "))
        assert response.status_code == 201
        assert response.json()["supplier_name"] == "Acme"

    def test_po_numbers_increment(self, client):
        """Test that each new purchase order gets the next number."""
        first = client.post("/api/purchase-orders", json=valid_payload("1")).json()
        second = client.post("/api/purchase-orders", json=valid_payload("2")).json()
        assert first["id"] == "PO-0001"
        assert second["id"] == "PO-0002"

    def test_get_purchase_order_by_backlog_item(self, client):
        """Test fetching the purchase order raised for a backlog item."""
        created = client.post("/api/purchase-orders", json=valid_payload()).json()

        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 200
        assert response.json() == created

    def test_get_purchase_order_not_found(self, client):
        """Test fetching a purchase order for an item that has none."""
        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 404
        assert "no purchase order" in response.json()["detail"].lower()

    def test_create_for_unknown_backlog_item(self, client):
        """Test creating a purchase order for a backlog item that doesn't exist."""
        response = client.post("/api/purchase-orders", json=valid_payload("nonexistent-999"))
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_duplicate_purchase_order_rejected(self, client):
        """Test that a backlog item can only have one purchase order."""
        assert client.post("/api/purchase-orders", json=valid_payload()).status_code == 201

        response = client.post("/api/purchase-orders", json=valid_payload(supplier_name="Other"))
        assert response.status_code == 409
        assert len(mock_data.purchase_orders) == 1

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_non_positive_quantity_rejected(self, client, quantity):
        """Test that quantity must be greater than zero."""
        response = client.post("/api/purchase-orders", json=valid_payload(quantity=quantity))
        assert response.status_code == 400
        assert mock_data.purchase_orders == []

    @pytest.mark.parametrize("supplier", ["", "   "])
    def test_blank_supplier_rejected(self, client, supplier):
        """Test that a blank supplier name is rejected."""
        response = client.post("/api/purchase-orders", json=valid_payload(supplier_name=supplier))
        assert response.status_code == 400

    def test_negative_unit_cost_rejected(self, client):
        """Test that a negative unit cost is rejected."""
        response = client.post("/api/purchase-orders", json=valid_payload(unit_cost=-1))
        assert response.status_code == 400

    @pytest.mark.parametrize("raw_cost", ["Infinity", "-Infinity", "NaN"])
    def test_non_finite_unit_cost_rejected(self, client, raw_cost):
        """Test that Infinity/NaN costs give a clean 400 (not a 500 from the 422 echo)."""
        body = (
            '{"backlog_item_id": "1", "supplier_name": "Acme", "quantity": 10, '
            f'"unit_cost": {raw_cost}, "expected_delivery_date": "2025-11-15"}}'
        )
        response = client.post(
            "/api/purchase-orders", content=body, headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 400
        assert mock_data.purchase_orders == []

    @pytest.mark.parametrize("bad_date", ["15/11/2025", "tomorrow", "2025-13-45", ""])
    def test_invalid_delivery_date_rejected(self, client, bad_date):
        """Test that the delivery date must be an ISO date."""
        response = client.post("/api/purchase-orders", json=valid_payload(expected_delivery_date=bad_date))
        assert response.status_code == 400

    def test_missing_required_field_returns_422(self, client):
        """Test that Pydantic rejects a payload missing required fields."""
        response = client.post("/api/purchase-orders", json={"backlog_item_id": "1"})
        assert response.status_code == 422

    def test_rejected_request_does_not_consume_po_number(self, client):
        """Test that a failed request doesn't leave a gap in PO numbering."""
        client.post("/api/purchase-orders", json=valid_payload(quantity=0))
        response = client.post("/api/purchase-orders", json=valid_payload())
        assert response.json()["id"] == "PO-0001"


class TestBacklogPurchaseOrderStatus:
    """Test that the backlog endpoint reflects purchase orders."""

    def test_backlog_without_purchase_orders(self, client):
        """Test that items have no PO before one is created."""
        for item in client.get("/api/backlog").json():
            assert item["has_purchase_order"] is False
            assert item["purchase_order_id"] is None

    def test_backlog_reflects_created_purchase_order(self, client):
        """Test that only the item with a PO is flagged, with its PO id."""
        po = client.post("/api/purchase-orders", json=valid_payload("1")).json()

        items = {item["id"]: item for item in client.get("/api/backlog").json()}
        assert items["1"]["has_purchase_order"] is True
        assert items["1"]["purchase_order_id"] == po["id"]
        for item_id, item in items.items():
            if item_id != "1":
                assert item["has_purchase_order"] is False
                assert item["purchase_order_id"] is None
