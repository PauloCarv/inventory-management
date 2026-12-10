"""
Tests for report API endpoints (quarterly performance and monthly trends).
"""
import pytest

import mock_data


def totals_from_orders(client, query=""):
    """Independent oracle: aggregate /api/orders with the same filters."""
    orders = client.get(f"/api/orders{query}").json()
    return {
        "count": len(orders),
        "revenue": sum(o["total_value"] for o in orders),
        "delivered": sum(1 for o in orders if o["status"] == "Delivered"),
    }


class TestQuarterlyReports:
    """Test suite for /api/reports/quarterly."""

    def test_quarterly_structure(self, client):
        """Test the shape and types of quarterly rows."""
        response = client.get("/api/reports/quarterly")
        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, list)
        assert len(data) > 0

        for row in data:
            for field in ("quarter", "total_orders", "total_revenue", "delivered_orders",
                          "avg_order_value", "fulfillment_rate"):
                assert field in row
            assert isinstance(row["total_orders"], int)
            assert isinstance(row["total_revenue"], (int, float))
            assert 0 <= row["fulfillment_rate"] <= 100

    def test_quarters_sorted(self, client):
        """Test that quarters come back in chronological order."""
        quarters = [row["quarter"] for row in client.get("/api/reports/quarterly").json()]
        assert quarters == sorted(quarters, key=lambda q: (q[3:], q[:2]))

    def test_unfiltered_totals_match_orders(self, client):
        """Test that quarterly totals add up to every order."""
        rows = client.get("/api/reports/quarterly").json()
        expected = totals_from_orders(client)

        assert sum(r["total_orders"] for r in rows) == expected["count"]
        assert abs(sum(r["total_revenue"] for r in rows) - expected["revenue"]) < 0.05
        assert sum(r["delivered_orders"] for r in rows) == expected["delivered"]

    def test_calculated_fields(self, client):
        """Test average order value and fulfillment rate against the row's own counts."""
        for row in client.get("/api/reports/quarterly").json():
            assert abs(row["avg_order_value"] - row["total_revenue"] / row["total_orders"]) < 0.01
            expected_rate = row["delivered_orders"] / row["total_orders"] * 100
            assert abs(row["fulfillment_rate"] - expected_rate) < 0.1

    def test_money_is_rounded_to_cents(self, client):
        """Test that float noise from summing is rounded away."""
        for row in client.get("/api/reports/quarterly").json():
            assert round(row["total_revenue"], 2) == row["total_revenue"]
            assert round(row["avg_order_value"], 2) == row["avg_order_value"]

    @pytest.mark.parametrize("query", [
        "warehouse=Tokyo",
        "category=Sensors",
        "status=Delivered",
        "warehouse=London&category=Power Supplies",
        "warehouse=San Francisco&status=Shipped",
    ])
    def test_filters_match_orders_endpoint(self, client, query):
        """Test that report filters mean the same thing as the orders filters."""
        rows = client.get(f"/api/reports/quarterly?{query}").json()
        expected = totals_from_orders(client, f"?{query}")

        assert sum(r["total_orders"] for r in rows) == expected["count"]
        assert abs(sum(r["total_revenue"] for r in rows) - expected["revenue"]) < 0.05

    def test_quarter_filter(self, client):
        """Test filtering by a quarter keeps only that quarter."""
        rows = client.get("/api/reports/quarterly?month=Q1-2025").json()
        assert [r["quarter"] for r in rows] == ["Q1-2025"]
        assert rows[0]["total_orders"] == totals_from_orders(client, "?month=Q1-2025")["count"]

    def test_single_month_filter(self, client):
        """Test that a month filter aggregates only that month into its quarter."""
        rows = client.get("/api/reports/quarterly?month=2025-03").json()
        assert [r["quarter"] for r in rows] == ["Q1-2025"]
        assert rows[0]["total_orders"] == totals_from_orders(client, "?month=2025-03")["count"]

    def test_all_values_mean_no_filter(self, client):
        """Test that 'all' behaves like an absent filter, as on other endpoints."""
        unfiltered = client.get("/api/reports/quarterly").json()
        with_all = client.get("/api/reports/quarterly?warehouse=all&category=all&status=all&month=all").json()
        assert unfiltered == with_all

    def test_filters_with_no_matches_return_empty_list(self, client):
        """Test that an unmatched filter gives an empty list, not an error."""
        response = client.get("/api/reports/quarterly?warehouse=Atlantis")
        assert response.status_code == 200
        assert response.json() == []


class TestMonthlyTrends:
    """Test suite for /api/reports/monthly-trends."""

    def test_monthly_structure(self, client):
        """Test the shape and types of monthly rows."""
        response = client.get("/api/reports/monthly-trends")
        assert response.status_code == 200

        data = response.json()
        assert len(data) > 0
        for row in data:
            for field in ("month", "order_count", "revenue", "delivered_count"):
                assert field in row
            assert len(row["month"]) == 7 and row["month"][4] == "-"
            assert isinstance(row["order_count"], int)
            assert round(row["revenue"], 2) == row["revenue"]

    def test_months_sorted(self, client):
        """Test that months come back in chronological order."""
        months = [row["month"] for row in client.get("/api/reports/monthly-trends").json()]
        assert months == sorted(months)

    def test_unfiltered_totals_match_orders(self, client):
        """Test that monthly totals add up to every order."""
        rows = client.get("/api/reports/monthly-trends").json()
        expected = totals_from_orders(client)

        assert sum(r["order_count"] for r in rows) == expected["count"]
        assert abs(sum(r["revenue"] for r in rows) - expected["revenue"]) < 0.05

    @pytest.mark.parametrize("query", [
        "warehouse=Tokyo",
        "category=Circuit Boards",
        "status=Backordered",
        "month=Q2-2025",
        "month=2025-05",
        "warehouse=London&status=Delivered&month=Q3-2025",
    ])
    def test_filters_match_orders_endpoint(self, client, query):
        """Test that report filters mean the same thing as the orders filters."""
        rows = client.get(f"/api/reports/monthly-trends?{query}").json()
        expected = totals_from_orders(client, f"?{query}")

        assert sum(r["order_count"] for r in rows) == expected["count"]
        assert abs(sum(r["revenue"] for r in rows) - expected["revenue"]) < 0.05

    def test_quarter_filter_limits_months(self, client):
        """Test that a quarter filter only returns that quarter's months."""
        months = [r["month"] for r in client.get("/api/reports/monthly-trends?month=Q2-2025").json()]
        assert months
        assert set(months) <= {"2025-04", "2025-05", "2025-06"}

    def test_filters_with_no_matches_return_empty_list(self, client):
        """Test that an unmatched filter gives an empty list, not an error."""
        response = client.get("/api/reports/monthly-trends?category=Nothing")
        assert response.status_code == 200
        assert response.json() == []


class TestReportConsistency:
    """The two report endpoints must describe the same orders."""

    @pytest.mark.parametrize("query", ["", "?warehouse=Tokyo", "?status=Delivered&month=Q4-2025"])
    def test_quarterly_and_monthly_totals_agree(self, client, query):
        """Test that both endpoints report identical order counts and revenue."""
        quarterly = client.get(f"/api/reports/quarterly{query}").json()
        monthly = client.get(f"/api/reports/monthly-trends{query}").json()

        assert sum(r["total_orders"] for r in quarterly) == sum(r["order_count"] for r in monthly)
        assert abs(sum(r["total_revenue"] for r in quarterly) - sum(r["revenue"] for r in monthly)) < 0.05


class TestReportEdgeCases:
    """Dates outside the usual data range or malformed."""

    @pytest.fixture
    def extra_orders(self):
        """Append unusual orders and remove them afterwards (the list is module-level state)."""
        base = dict(mock_data.orders[0])
        added = [
            {**base, "id": "edge-1", "order_date": "2026-02-10", "total_value": 100.0, "status": "Delivered"},
            {**base, "id": "edge-2", "order_date": "", "total_value": 999.0},
            {**base, "id": "edge-3", "order_date": "not-a-date", "total_value": 999.0},
            {**base, "id": "edge-4", "order_date": "2025-13-01", "total_value": 999.0},
        ]
        mock_data.orders.extend(added)
        yield added
        for order in added:
            mock_data.orders.remove(order)

    def test_orders_outside_2025_are_kept_and_sorted_last(self, client, extra_orders):
        """Test that a 2026 order is reported by both endpoints, after the 2025 quarters."""
        quarters = [r["quarter"] for r in client.get("/api/reports/quarterly").json()]
        months = [r["month"] for r in client.get("/api/reports/monthly-trends").json()]

        assert quarters[-1] == "Q1-2026"
        assert months[-1] == "2026-02"

    def test_malformed_dates_are_skipped(self, client, extra_orders):
        """Test that missing or invalid dates are ignored instead of corrupting totals."""
        monthly = client.get("/api/reports/monthly-trends").json()
        quarterly = client.get("/api/reports/quarterly").json()

        assert all(len(r["month"]) == 7 and r["month"][5:] <= "12" for r in monthly)
        # 250 original orders + the one valid 2026 order
        assert sum(r["order_count"] for r in monthly) == 251
        assert sum(r["total_orders"] for r in quarterly) == 251
