"""Single-user synthetic order sandbox. No payment network."""
from contextlib import closing
import sqlite3

# amount in paise, order state, elapsed days since delivery
ORDERS = {
    "ORD-1001": (150000, "delivered", 3),
    "ORD-1002": (79900, "delivered", 9),
    "ORD-1003": (29900, "cancelled", 0),
    "ORD-1004": (42900, "shipped", 0),
    "ORD-1005": (50000, "delivered", 7),
}
REASONS = ("damaged", "wrong_item", "changed_mind", "cancelled")


def lookup(order_id):
    row = ORDERS.get(order_id)
    if not row:
        return {"order_id": order_id, "state": "unknown"}
    amount, state, days = row
    return dict(order_id=order_id, amount_paise=amount, state=state,
                days_since_delivery=days if state == "delivered" else None)


def eligible(order_id, reason):
    data = lookup(order_id)
    if data["state"] == "cancelled":
        return reason == "cancelled"
    return (data["state"] == "delivered" and data["days_since_delivery"] <= 7
            and reason in ("damaged", "wrong_item"))


def resolve(path, order_id, reason):
    """Recheck the immutable fixture. One unique simulated refund per order."""
    if not eligible(order_id, reason):
        return {"status": "denied", "order_id": order_id}
    amount = lookup(order_id)["amount_paise"]
    with closing(sqlite3.connect(path, timeout=10)) as conn, conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS refunds (
            order_id TEXT PRIMARY KEY, amount_paise INTEGER NOT NULL,
            reason TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        result = conn.execute("""INSERT INTO refunds(order_id, amount_paise, reason)
            VALUES (?,?,?) ON CONFLICT(order_id) DO NOTHING""", (order_id, amount, reason))
        return dict(order_id=order_id, amount_paise=amount,
                    status="simulated_refund" if result.rowcount else "already_refunded")
