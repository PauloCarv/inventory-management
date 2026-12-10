import math
import re
import threading
from datetime import date, datetime, timedelta

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Optional
from pydantic import BaseModel, Field
from mock_data import inventory_items, orders, demand_forecasts, backlog_items, spending_summary, monthly_spending, category_spending, recent_transactions, purchase_orders, restocking_orders

app = FastAPI(title="Factory Inventory Management System")

restocking_lock = threading.Lock()

# Quarter mapping for date filtering
QUARTER_MAP = {
    'Q1-2025': ['2025-01', '2025-02', '2025-03'],
    'Q2-2025': ['2025-04', '2025-05', '2025-06'],
    'Q3-2025': ['2025-07', '2025-08', '2025-09'],
    'Q4-2025': ['2025-10', '2025-11', '2025-12']
}

def filter_by_month(items: list, month: Optional[str]) -> list:
    """Filter items by month/quarter based on order_date field"""
    if not month or month == 'all':
        return items

    if month.startswith('Q'):
        # Handle quarters
        if month in QUARTER_MAP:
            months = QUARTER_MAP[month]
            return [item for item in items if any(m in item.get('order_date', '') for m in months)]
    else:
        # Direct month match
        return [item for item in items if month in item.get('order_date', '')]

    return items

def apply_filters(items: list, warehouse: Optional[str] = None, category: Optional[str] = None,
                 status: Optional[str] = None) -> list:
    """Apply common filters to a list of items"""
    filtered = items

    if warehouse and warehouse != 'all':
        filtered = [item for item in filtered if item.get('warehouse') == warehouse]

    if category and category != 'all':
        filtered = [item for item in filtered if item.get('category', '').lower() == category.lower()]

    if status and status != 'all':
        filtered = [item for item in filtered if item.get('status', '').lower() == status.lower()]

    return filtered

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Data models
class InventoryItem(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    reorder_point: int
    unit_cost: float
    location: str
    last_updated: str

class LowStockAlert(InventoryItem):
    shortfall: int

class Order(BaseModel):
    id: str
    order_number: str
    customer: str
    items: List[dict]
    status: str
    order_date: str
    expected_delivery: str
    total_value: float
    actual_delivery: Optional[str] = None
    warehouse: Optional[str] = None
    category: Optional[str] = None

class DemandForecast(BaseModel):
    id: str
    item_sku: str
    item_name: str
    current_demand: int
    forecasted_demand: int
    trend: str
    period: str
    unit_cost: float
    lead_time_days: int

class BacklogItem(BaseModel):
    id: str
    order_id: str
    item_sku: str
    item_name: str
    quantity_needed: int
    quantity_available: int
    days_delayed: int
    priority: str
    has_purchase_order: Optional[bool] = False
    # The dashboard keys its Create PO / View PO button off this id
    purchase_order_id: Optional[str] = None

class PurchaseOrder(BaseModel):
    id: str
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    status: str
    created_date: str
    notes: Optional[str] = None

class CreatePurchaseOrderRequest(BaseModel):
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    notes: Optional[str] = None

# Guards the "one PO per backlog item" check and PO number generation: without it two
# concurrent requests could both pass the check or receive the same PO number.
purchase_order_lock = threading.Lock()

class RestockingLineItem(BaseModel):
    item_sku: str
    quantity: int

class CreateRestockingOrderRequest(BaseModel):
    # Not constrained here on purpose: a Pydantic error for Infinity/NaN echoes the bad input
    # back in the 422 body, which can't be JSON-serialised and turns into a 500.
    # The endpoint validates it instead.
    budget: float
    items: List[RestockingLineItem] = Field(min_length=1)

class RestockingOrderItem(BaseModel):
    item_sku: str
    item_name: str
    quantity: int
    unit_cost: float
    line_total: float
    lead_time_days: int

class RestockingOrder(BaseModel):
    id: str
    order_number: str
    items: List[RestockingOrderItem]
    total_cost: float
    budget: float
    lead_time_days: int
    submitted_at: str
    expected_delivery: str
    status: str

# API endpoints
@app.get("/")
def root():
    return {"message": "Factory Inventory Management System API", "version": "1.0.0"}

@app.get("/api/inventory", response_model=List[InventoryItem])
def get_inventory(
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Get all inventory items with optional filtering"""
    return apply_filters(inventory_items, warehouse, category)

@app.get("/api/alerts/low-stock", response_model=List[LowStockAlert])
def get_low_stock_alerts(
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Items at or below their reorder point, most depleted first"""
    # "<=" matches the dashboard's low_stock_items count and the Inventory page's Low Stock badge,
    # so the three never disagree about the same item.
    low = [item for item in apply_filters(inventory_items, warehouse, category)
           if item["quantity_on_hand"] <= item["reorder_point"]]
    # Rank by how much of the reorder point is left, not by absolute units: 28/30 is far less urgent
    # than 45/100 even though its raw shortfall is smaller.
    low.sort(key=lambda i: (i["quantity_on_hand"] / i["reorder_point"] if i["reorder_point"] else 0, i["sku"]))
    return [{**item, "shortfall": item["reorder_point"] - item["quantity_on_hand"]} for item in low]

@app.get("/api/inventory/{item_id}", response_model=InventoryItem)
def get_inventory_item(item_id: str):
    """Get a specific inventory item"""
    item = next((item for item in inventory_items if item["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item

@app.get("/api/orders", response_model=List[Order])
def get_orders(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get all orders with optional filtering"""
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)
    return filtered_orders

@app.get("/api/orders/{order_id}", response_model=Order)
def get_order(order_id: str):
    """Get a specific order"""
    order = next((order for order in orders if order["id"] == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

@app.get("/api/demand", response_model=List[DemandForecast])
def get_demand_forecasts():
    """Get demand forecasts"""
    return demand_forecasts

@app.get("/api/backlog", response_model=List[BacklogItem])
def get_backlog():
    """Get backlog items with purchase order status"""
    # Add has_purchase_order flag to each backlog item
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        # Check if this backlog item has a purchase order
        po = next((po for po in purchase_orders if po["backlog_item_id"] == item["id"]), None)
        item_dict["has_purchase_order"] = po is not None
        item_dict["purchase_order_id"] = po["id"] if po else None
        result.append(item_dict)
    return result

@app.post("/api/purchase-orders", response_model=PurchaseOrder, status_code=201)
def create_purchase_order(request: CreatePurchaseOrderRequest):
    """Create a purchase order for a backlog item (one per item)"""
    if not any(item["id"] == request.backlog_item_id for item in backlog_items):
        raise HTTPException(status_code=404, detail=f"Backlog item {request.backlog_item_id} not found")

    if not request.supplier_name.strip():
        raise HTTPException(status_code=400, detail="Supplier name is required")

    if request.quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be greater than zero")

    # Checked here rather than with Field(ge=0, allow_inf_nan=False): a Pydantic error for
    # Infinity/NaN echoes the input and FastAPI then fails to serialise the 422 body (500).
    if not math.isfinite(request.unit_cost) or request.unit_cost < 0:
        raise HTTPException(status_code=400, detail="Unit cost must be a non-negative finite number")

    try:
        date.fromisoformat(request.expected_delivery_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Expected delivery date must be in YYYY-MM-DD format")

    with purchase_order_lock:
        if any(po["backlog_item_id"] == request.backlog_item_id for po in purchase_orders):
            raise HTTPException(status_code=409, detail="A purchase order already exists for this backlog item")

        po = {
            "id": f"PO-{len(purchase_orders) + 1:04d}",
            "backlog_item_id": request.backlog_item_id,
            "supplier_name": request.supplier_name.strip(),
            "quantity": request.quantity,
            "unit_cost": request.unit_cost,
            "expected_delivery_date": request.expected_delivery_date,
            "status": "Pending",
            "created_date": date.today().isoformat(),
            "notes": request.notes,
        }
        purchase_orders.append(po)
    return po

@app.get("/api/purchase-orders/{backlog_item_id}", response_model=PurchaseOrder)
def get_purchase_order_by_backlog_item(backlog_item_id: str):
    """Get the purchase order raised for a backlog item"""
    for po in purchase_orders:
        if po["backlog_item_id"] == backlog_item_id:
            return po
    raise HTTPException(status_code=404, detail=f"No purchase order found for backlog item {backlog_item_id}")

@app.get("/api/restocking-orders", response_model=List[RestockingOrder])
def get_restocking_orders():
    """Get submitted restocking orders, newest first"""
    return list(reversed(restocking_orders))

@app.post("/api/restocking-orders", response_model=RestockingOrder, status_code=201)
def create_restocking_order(request: CreateRestockingOrderRequest):
    """Submit a restocking order for demand forecast items"""
    # Infinity would pass the over-budget comparison below and let any order through.
    if not math.isfinite(request.budget) or request.budget < 0:
        raise HTTPException(status_code=400, detail="Budget must be a non-negative finite number")

    forecasts_by_sku = {f["item_sku"]: f for f in demand_forecasts}
    seen_skus = set()
    line_items = []

    for line in request.items:
        forecast = forecasts_by_sku.get(line.item_sku)
        if forecast is None:
            raise HTTPException(status_code=400, detail=f"Unknown SKU: {line.item_sku}")
        if line.quantity <= 0:
            raise HTTPException(status_code=400, detail=f"Quantity must be positive for {line.item_sku}")
        if line.item_sku in seen_skus:
            raise HTTPException(status_code=400, detail=f"Duplicate SKU: {line.item_sku}")
        seen_skus.add(line.item_sku)

        # Price from server data, never from the client, so the budget check can't be bypassed.
        unit_cost = forecast["unit_cost"]
        line_items.append({
            "item_sku": line.item_sku,
            "item_name": forecast["item_name"],
            "quantity": line.quantity,
            "unit_cost": unit_cost,
            "line_total": round(unit_cost * line.quantity, 2),
            "lead_time_days": forecast["lead_time_days"],
        })

    total_cost = round(sum(item["line_total"] for item in line_items), 2)
    # Half-cent tolerance: the client rounds in JS, so an order costing exactly the
    # budget can differ by float noise and shouldn't be rejected for it.
    if total_cost - request.budget > 0.005:
        raise HTTPException(
            status_code=400,
            detail=f"Order total {total_cost:.2f} exceeds budget {request.budget:.2f}",
        )

    # The order ships as one delivery, so it arrives when its slowest item does.
    lead_time_days = max(item["lead_time_days"] for item in line_items)
    submitted_at = datetime.now().replace(microsecond=0)

    # Sync endpoints run in a threadpool; lock so concurrent POSTs can't share a sequence number.
    with restocking_lock:
        sequence = len(restocking_orders) + 1
        order = {
            "id": str(sequence),
            "order_number": f"RST-{sequence:04d}",
            "items": line_items,
            "total_cost": total_cost,
            "budget": request.budget,
            "lead_time_days": lead_time_days,
            "submitted_at": submitted_at.isoformat(),
            "expected_delivery": (submitted_at + timedelta(days=lead_time_days)).isoformat(),
            "status": "Submitted",
        }
        restocking_orders.append(order)
    return order

@app.get("/api/dashboard/summary")
def get_dashboard_summary(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get summary statistics for dashboard with optional filtering"""
    # Filter inventory
    filtered_inventory = apply_filters(inventory_items, warehouse, category)

    # Filter orders
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)

    total_inventory_value = sum(item["quantity_on_hand"] * item["unit_cost"] for item in filtered_inventory)
    low_stock_items = len([item for item in filtered_inventory if item["quantity_on_hand"] <= item["reorder_point"]])
    pending_orders = len([order for order in filtered_orders if order["status"] in ["Processing", "Backordered"]])
    total_backlog_items = len(backlog_items)

    return {
        "total_inventory_value": round(total_inventory_value, 2),
        "low_stock_items": low_stock_items,
        "pending_orders": pending_orders,
        "total_backlog_items": total_backlog_items,
        "total_orders_value": sum(order["total_value"] for order in filtered_orders)
    }

@app.get("/api/spending/summary")
def get_spending_summary():
    """Get spending summary statistics"""
    return spending_summary

@app.get("/api/spending/monthly")
def get_monthly_spending():
    """Get monthly spending breakdown"""
    return monthly_spending

@app.get("/api/spending/categories")
def get_category_spending():
    """Get spending by category"""
    return category_spending

@app.get("/api/spending/transactions")
def get_recent_transactions():
    """Get recent transactions"""
    return recent_transactions

def report_orders(warehouse: Optional[str], category: Optional[str], status: Optional[str],
                  month: Optional[str]) -> list:
    """Orders for the report endpoints, filtered exactly like the dashboard so every page
    agrees on what the global filter bar means"""
    filtered = apply_filters(orders, warehouse, category, status)
    return filter_by_month(filtered, month)

def order_month_key(order: dict) -> Optional[str]:
    """YYYY-MM of an order, or None when the date is missing or malformed"""
    key = (order.get('order_date') or '')[:7]
    if re.fullmatch(r'\d{4}-\d{2}', key) and 1 <= int(key[5:]) <= 12:
        return key
    return None

def quarter_of(month_key: str) -> str:
    # Derived rather than looked up in QUARTER_MAP so orders outside 2025 are not silently
    # dropped: the monthly endpoint keeps them, and both reports must describe the same orders
    return f"Q{(int(month_key[5:]) - 1) // 3 + 1}-{month_key[:4]}"

@app.get("/api/reports/quarterly")
def get_quarterly_reports(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get quarterly performance reports with optional filtering"""
    quarters = {}

    for order in report_orders(warehouse, category, status, month):
        month_key = order_month_key(order)
        if month_key is None:
            continue

        quarter = quarter_of(month_key)
        data = quarters.setdefault(quarter, {
            'quarter': quarter,
            'total_orders': 0,
            'total_revenue': 0,
            'delivered_orders': 0
        })
        data['total_orders'] += 1
        data['total_revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            data['delivered_orders'] += 1

    result = []
    for data in quarters.values():
        # Rounded once at the end: summing floats leaves noise like 5233075.9399999995
        data['avg_order_value'] = round(data['total_revenue'] / data['total_orders'], 2)
        data['fulfillment_rate'] = round((data['delivered_orders'] / data['total_orders']) * 100, 1)
        data['total_revenue'] = round(data['total_revenue'], 2)
        result.append(data)

    # Sort by (year, quarter): plain string order would put Q1-2026 before Q2-2025
    result.sort(key=lambda x: (x['quarter'][3:], x['quarter'][:2]))
    return result

@app.get("/api/reports/monthly-trends")
def get_monthly_trends(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get month-over-month trends with optional filtering"""
    months = {}

    for order in report_orders(warehouse, category, status, month):
        month_key = order_month_key(order)
        if month_key is None:
            continue

        data = months.setdefault(month_key, {
            'month': month_key,
            'order_count': 0,
            'revenue': 0,
            'delivered_count': 0
        })
        data['order_count'] += 1
        data['revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            data['delivered_count'] += 1

    result = list(months.values())
    for data in result:
        data['revenue'] = round(data['revenue'], 2)
    result.sort(key=lambda x: x['month'])
    return result

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
