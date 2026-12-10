"""
Tests for the low-stock alerts endpoint.
"""
import pytest


class TestLowStockAlerts:
    """Test suite for /api/alerts/low-stock."""

    def test_returns_only_items_at_or_below_reorder_point(self, client):
        alerts = client.get("/api/alerts/low-stock").json()
        assert len(alerts) > 0
        assert all(a["quantity_on_hand"] <= a["reorder_point"] for a in alerts)

    def test_includes_every_low_stock_item(self, client):
        inventory = client.get("/api/inventory").json()
        expected = {i["sku"] for i in inventory if i["quantity_on_hand"] <= i["reorder_point"]}
        alerts = client.get("/api/alerts/low-stock").json()
        assert {a["sku"] for a in alerts} == expected

    def test_count_matches_dashboard_summary(self, client):
        alerts = client.get("/api/alerts/low-stock").json()
        summary = client.get("/api/dashboard/summary").json()
        assert len(alerts) == summary["low_stock_items"]

    def test_shortfall_is_reorder_point_minus_quantity(self, client):
        for a in client.get("/api/alerts/low-stock").json():
            assert a["shortfall"] == a["reorder_point"] - a["quantity_on_hand"]
            assert a["shortfall"] >= 0

    def test_sorted_most_depleted_first(self, client):
        alerts = client.get("/api/alerts/low-stock").json()
        ratios = [a["quantity_on_hand"] / a["reorder_point"] for a in alerts]
        assert ratios == sorted(ratios)

    def test_ratio_beats_absolute_shortfall(self, client, monkeypatch):
        """A nearly empty small bin outranks a large bin with a bigger raw shortfall."""
        import main
        base = main.inventory_items[0]
        big = {**base, "sku": "BIG", "quantity_on_hand": 900, "reorder_point": 1000}
        small = {**base, "sku": "SMALL", "quantity_on_hand": 1, "reorder_point": 10}
        monkeypatch.setattr(main, "inventory_items", [big, small])
        skus = [a["sku"] for a in client.get("/api/alerts/low-stock").json()]
        assert skus == ["SMALL", "BIG"]

    def test_warehouse_filter(self, client):
        alerts = client.get("/api/alerts/low-stock?warehouse=Tokyo").json()
        assert alerts and all(a["warehouse"] == "Tokyo" for a in alerts)

    def test_category_filter_is_case_insensitive(self, client):
        alerts = client.get("/api/alerts/low-stock?category=actuators").json()
        assert alerts and all(a["category"] == "Actuators" for a in alerts)

    def test_all_means_no_filter(self, client):
        unfiltered = client.get("/api/alerts/low-stock").json()
        with_all = client.get("/api/alerts/low-stock?warehouse=all&category=all").json()
        assert unfiltered == with_all

    def test_filters_with_no_match_return_empty_list(self, client):
        response = client.get("/api/alerts/low-stock?warehouse=San Francisco&category=Actuators")
        assert response.status_code == 200
        assert response.json() == []

    def test_item_exactly_at_reorder_point_is_included(self, client, monkeypatch):
        import main
        item = {**main.inventory_items[0], "sku": "EDGE-1", "quantity_on_hand": 10, "reorder_point": 10}
        monkeypatch.setattr(main, "inventory_items", [item])
        alerts = client.get("/api/alerts/low-stock").json()
        assert [a["sku"] for a in alerts] == ["EDGE-1"]
        assert alerts[0]["shortfall"] == 0

    def test_zero_reorder_point_does_not_crash(self, client, monkeypatch):
        import main
        item = {**main.inventory_items[0], "sku": "EDGE-2", "quantity_on_hand": 0, "reorder_point": 0}
        monkeypatch.setattr(main, "inventory_items", [item])
        response = client.get("/api/alerts/low-stock")
        assert response.status_code == 200
        assert [a["sku"] for a in response.json()] == ["EDGE-2"]
