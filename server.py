"""
Computer Use Gym — Web Server
Serves the admin panel HTML and provides REST API for order management.
Agent interacts ONLY through the browser UI (screenshots + clicks).
"""
import argparse
import json
import uuid
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
from enum import Enum
import uvicorn

app = FastAPI(title="Order Admin Panel — Computer Use Gym")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ===== State Machine =====
class OrderStatus(str, Enum):
    CREATED = "created"
    PAID = "paid"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"

VALID_TRANSITIONS = {
    OrderStatus.CREATED: [OrderStatus.PAID, OrderStatus.CANCELLED],
    OrderStatus.PAID: [OrderStatus.SHIPPED, OrderStatus.REFUNDED, OrderStatus.CANCELLED],
    OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
    OrderStatus.DELIVERED: [OrderStatus.REFUNDED],
    OrderStatus.CANCELLED: [],
    OrderStatus.REFUNDED: [],
}

# ===== Models =====
class Order(BaseModel):
    id: str
    customer_name: str
    product: str
    quantity: int
    price: float
    total: float
    status: OrderStatus
    payment_method: Optional[str] = None
    carrier: Optional[str] = None
    shipping_address: Optional[str] = None
    refund_reason: Optional[str] = None

# ===== In-memory store =====
orders: dict[str, Order] = {}

# ===== HTML serving =====
@app.get("/", response_class=HTMLResponse)
def serve_admin_panel():
    import os
    html_path = os.path.join(os.path.dirname(__file__), "admin_panel.html")
    with open(html_path) as f:
        return f.read()

# ===== API Endpoints =====
@app.get("/api/orders")
def list_orders():
    return list(orders.values())

@app.get("/api/orders/{order_id}")
def get_order(order_id: str):
    if order_id not in orders:
        raise HTTPException(404, f"Order {order_id} not found")
    return orders[order_id]

@app.post("/api/orders")
def create_order(req: dict):
    order_id = "ORD-" + str(uuid.uuid4())[:6].upper()
    qty = int(req.get("quantity", 1))
    price = float(req.get("price", 0))
    order = Order(
        id=order_id,
        customer_name=req.get("customer_name", ""),
        product=req.get("product", ""),
        quantity=qty,
        price=price,
        total=round(qty * price, 2),
        status=OrderStatus.CREATED,
    )
    orders[order_id] = order
    return order

@app.post("/api/orders/{order_id}/pay")
def pay_order(order_id: str, req: dict):
    if order_id not in orders:
        raise HTTPException(404, f"Order {order_id} not found")
    order = orders[order_id]
    if order.status != OrderStatus.CREATED:
        raise HTTPException(400, f"Cannot pay: status is '{order.status}', must be 'created'")
    method = req.get("payment_method", "card")
    if method not in ("card", "bank_transfer", "paypal"):
        raise HTTPException(400, f"Invalid payment method: {method}")
    order.status = OrderStatus.PAID
    order.payment_method = method
    orders[order_id] = order
    return order

@app.post("/api/orders/{order_id}/ship")
def ship_order(order_id: str, req: dict):
    if order_id not in orders:
        raise HTTPException(404, f"Order {order_id} not found")
    order = orders[order_id]
    if order.status != OrderStatus.PAID:
        raise HTTPException(400, f"Cannot ship: status is '{order.status}', must be 'paid'")
    carrier = req.get("carrier", "standard")
    if carrier not in ("standard", "fedex", "ups", "dhl"):
        raise HTTPException(400, f"Invalid carrier: {carrier}")
    order.status = OrderStatus.SHIPPED
    order.carrier = carrier
    order.shipping_address = req.get("address", "Default Address")
    orders[order_id] = order
    return order

@app.post("/api/orders/{order_id}/deliver")
def deliver_order(order_id: str):
    if order_id not in orders:
        raise HTTPException(404, f"Order {order_id} not found")
    order = orders[order_id]
    if order.status != OrderStatus.SHIPPED:
        raise HTTPException(400, f"Cannot deliver: status is '{order.status}', must be 'shipped'")
    order.status = OrderStatus.DELIVERED
    orders[order_id] = order
    return order

@app.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: str):
    if order_id not in orders:
        raise HTTPException(404, f"Order {order_id} not found")
    order = orders[order_id]
    if order.status not in (OrderStatus.CREATED, OrderStatus.PAID):
        raise HTTPException(400, f"Cannot cancel: status is '{order.status}'")
    order.status = OrderStatus.CANCELLED
    orders[order_id] = order
    return order

@app.post("/api/orders/{order_id}/refund")
def refund_order(order_id: str, req: dict):
    if order_id not in orders:
        raise HTTPException(404, f"Order {order_id} not found")
    order = orders[order_id]
    if order.status not in (OrderStatus.PAID, OrderStatus.DELIVERED):
        raise HTTPException(400, f"Cannot refund: status is '{order.status}'")
    order.status = OrderStatus.REFUNDED
    order.refund_reason = req.get("reason", "No reason provided")
    orders[order_id] = order
    return order

# ===== Environment Control =====
@app.get("/api/state")
def get_state():
    """Full state dump for verifier."""
    return {
        "orders": {oid: o.model_dump() for oid, o in orders.items()},
        "order_count": len(orders),
    }

@app.post("/api/reset")
def reset():
    """Clear all orders for new episode."""
    orders.clear()
    return {"status": "reset", "order_count": 0}

@app.post("/api/setup")
def setup(req: dict):
    """Set up initial orders for a task. Accepts list of order dicts."""
    orders.clear()
    for o in req.get("orders", []):
        order_id = o.get("id", "ORD-" + str(uuid.uuid4())[:6].upper())
        order = Order(
            id=order_id,
            customer_name=o.get("customer_name", ""),
            product=o.get("product", ""),
            quantity=int(o.get("quantity", 1)),
            price=float(o.get("price", 0)),
            total=float(o.get("total", 0)),
            status=OrderStatus(o.get("status", "created")),
            payment_method=o.get("payment_method"),
            carrier=o.get("carrier"),
            shipping_address=o.get("shipping_address"),
            refund_reason=o.get("refund_reason"),
        )
        orders[order_id] = order
    return {"status": "setup", "order_count": len(orders)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", type=str, default="0.0.0.0")
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)
