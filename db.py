"""CleanWave Track - database layer (SQLite, standard library only)."""
import sqlite3
from datetime import date, datetime, timedelta, timezone

JAKARTA = timezone(timedelta(hours=7))  # Indonesia (WIB) has no daylight saving
STATUS_FLOW = ["Waiting", "Processing", "Ready", "Collected"]


def now_local():
    return datetime.now(JAKARTA)


def today_local():
    return now_local().date()

DB_PATH = "cleanwave.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    phone       TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS services (
    service_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL UNIQUE,
    price_per_kg INTEGER NOT NULL CHECK (price_per_kg > 0)
);
CREATE TABLE IF NOT EXISTS orders (
    order_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    order_code   TEXT NOT NULL UNIQUE,
    customer_id  INTEGER NOT NULL REFERENCES customers(customer_id),
    order_date   TEXT NOT NULL,
    pickup_date  TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'Waiting'
                 CHECK (status IN ('Waiting','Processing','Ready','Collected')),
    total_price  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS order_items (
    item_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id   INTEGER NOT NULL REFERENCES orders(order_id),
    service_id INTEGER NOT NULL REFERENCES services(service_id),
    weight_kg  REAL NOT NULL CHECK (weight_kg > 0),
    subtotal   INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id   INTEGER NOT NULL REFERENCES orders(order_id),
    amount     INTEGER NOT NULL CHECK (amount > 0),
    paid_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS status_log (
    log_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id   INTEGER NOT NULL REFERENCES orders(order_id),
    status     TEXT NOT NULL,
    changed_at TEXT NOT NULL
);
"""

# Regular price comes from the interview (Appendix A, Q2: about Rp8,000 per kg).
# The other prices are ASSUMPTIONS for the prototype. Replace them with the shop's real prices.
DEFAULT_SERVICES = [
    ("Regular wash", 8000),
    ("Express wash (24 hours)", 12000),
    ("Drying", 4000),
    ("Ironing", 5000),
]


def connect(path=None):
    conn = sqlite3.connect(path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path=None):
    conn = connect(path)
    conn.executescript(SCHEMA)
    if conn.execute("SELECT COUNT(*) FROM services").fetchone()[0] == 0:
        conn.executemany("INSERT INTO services (name, price_per_kg) VALUES (?, ?)", DEFAULT_SERVICES)
    conn.commit()
    conn.close()


def list_services(conn):
    return conn.execute("SELECT * FROM services ORDER BY service_id").fetchall()


def _next_order_code(conn, today):
    prefix = "CW-" + today.strftime("%Y%m%d") + "-"
    n = conn.execute("SELECT COUNT(*) FROM orders WHERE order_code LIKE ?", (prefix + "%",)).fetchone()[0]
    return f"{prefix}{n + 1:03d}"


def create_order(conn, name, phone, items, pickup_date, today=None):
    """items = [(service_id, weight_kg), ...]. Returns (order_code, total_price).
    Raises ValueError on invalid input, so the screen can show a clear message."""
    name, phone = (name or "").strip(), (phone or "").strip()
    today = today or today_local()
    if not name:
        raise ValueError("Customer name is required.")
    if not phone.replace("+", "").replace(" ", "").replace("-", "").isdigit():
        raise ValueError("Phone number must contain digits only.")
    items = [(sid, float(w)) for sid, w in items if w and float(w) > 0]
    if not items:
        raise ValueError("Add at least one service with a weight above 0 kg.")
    if pickup_date < today:
        raise ValueError("Collection date cannot be in the past.")

    with conn:  # one transaction: all rows are saved, or none
        row = conn.execute("SELECT customer_id FROM customers WHERE phone = ?", (phone,)).fetchone()
        if row:
            customer_id = row["customer_id"]
            conn.execute("UPDATE customers SET name = ? WHERE customer_id = ?", (name, customer_id))
        else:
            customer_id = conn.execute("INSERT INTO customers (name, phone) VALUES (?, ?)", (name, phone)).lastrowid
        code = _next_order_code(conn, today)
        order_id = conn.execute(
            "INSERT INTO orders (order_code, customer_id, order_date, pickup_date) VALUES (?,?,?,?)",
            (code, customer_id, today.isoformat(), pickup_date.isoformat())).lastrowid
        total = 0
        for service_id, weight in items:
            price = conn.execute("SELECT price_per_kg FROM services WHERE service_id = ?", (service_id,)).fetchone()
            if price is None:
                raise ValueError("Unknown service.")
            subtotal = round(price["price_per_kg"] * weight)
            total += subtotal
            conn.execute("INSERT INTO order_items (order_id, service_id, weight_kg, subtotal) VALUES (?,?,?,?)",
                         (order_id, service_id, weight, subtotal))
        conn.execute("UPDATE orders SET total_price = ? WHERE order_id = ?", (total, order_id))
        conn.execute("INSERT INTO status_log (order_id, status, changed_at) VALUES (?,?,?)",
                     (order_id, "Waiting", now_local().isoformat(timespec="seconds")))
    return code, total


def get_order(conn, code):
    return conn.execute(
        "SELECT o.*, c.name AS customer_name, c.phone FROM orders o "
        "JOIN customers c USING (customer_id) WHERE o.order_code = ?", (code,)).fetchone()


# ---------------------------------------------------------------- payments and status

def _paid_total(conn, order_id):
    return conn.execute("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE order_id = ?", (order_id,)).fetchone()[0]


def _need_order(conn, code):
    order = get_order(conn, (code or "").strip().upper())
    if order is None:
        raise ValueError("Order code not found.")
    return order


def search_orders(conn, text="", status=None):
    """Find orders by order code, customer name or phone number (part of the text is enough)."""
    like = f"%{(text or '').strip()}%"
    rows = conn.execute(
        "SELECT o.order_code, c.name AS customer, c.phone, o.status, o.pickup_date, o.total_price, "
        "COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.order_id = o.order_id), 0) AS paid "
        "FROM orders o JOIN customers c USING (customer_id) "
        "WHERE (o.order_code LIKE ? OR c.name LIKE ? OR c.phone LIKE ?) AND (? IS NULL OR o.status = ?) "
        "ORDER BY o.order_id DESC", (like, like, like, status, status)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["balance"] = d["total_price"] - d["paid"]
        out.append(d)
    return out


def unpaid_orders(conn):
    return [o for o in search_orders(conn) if o["balance"] > 0]


def record_payment(conn, code, amount, paid_at=None):
    """Record a payment against an order. Returns the balance left. Rejects overpayment."""
    order = _need_order(conn, code)
    amount = int(amount or 0)
    if amount <= 0:
        raise ValueError("Payment amount must be above 0.")
    balance = order["total_price"] - _paid_total(conn, order["order_id"])
    if balance <= 0:
        raise ValueError("This order is already fully paid.")
    if amount > balance:
        raise ValueError(f"Payment of Rp{amount:,} is more than the remaining balance of Rp{balance:,}.")
    with conn:
        conn.execute("INSERT INTO payments (order_id, amount, paid_at) VALUES (?,?,?)",
                     (order["order_id"], amount, paid_at or now_local().isoformat(timespec="seconds")))
    return balance - amount


def set_status(conn, code, new_status):
    """Move an order one step forward. An order cannot be Collected until it is fully paid."""
    order = _need_order(conn, code)
    if new_status not in STATUS_FLOW:
        raise ValueError("Unknown status.")
    cur = STATUS_FLOW.index(order["status"])
    if STATUS_FLOW.index(new_status) != cur + 1:
        raise ValueError(f"An order can only move forward one step at a time (now: {order['status']}).")
    balance = order["total_price"] - _paid_total(conn, order["order_id"])
    if new_status == "Collected" and balance > 0:
        raise ValueError(f"Cannot mark as Collected: Rp{balance:,} is still unpaid.")
    with conn:
        conn.execute("UPDATE orders SET status = ? WHERE order_id = ?", (new_status, order["order_id"]))
        conn.execute("INSERT INTO status_log (order_id, status, changed_at) VALUES (?,?,?)",
                     (order["order_id"], new_status, now_local().isoformat(timespec="seconds")))


# ---------------------------------------------------------------- report and customer tracking

def daily_report(conn, day):
    """Numbers for one day: orders created, sales value, cash received, and the most requested services."""
    d = day.isoformat()
    orders, sales = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(total_price), 0) FROM orders WHERE order_date = ?", (d,)).fetchone()
    revenue = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE substr(paid_at, 1, 10) = ?", (d,)).fetchone()[0]
    services = [dict(r) for r in conn.execute(
        "SELECT s.name AS service, COUNT(*) AS times_ordered, ROUND(SUM(i.weight_kg), 1) AS total_kg "
        "FROM order_items i JOIN orders o USING (order_id) JOIN services s USING (service_id) "
        "WHERE o.order_date = ? GROUP BY s.service_id ORDER BY times_ordered DESC, total_kg DESC", (d,)).fetchall()]
    return {"orders": orders, "sales_value": sales, "revenue_received": revenue, "services": services}


def track_order(conn, code):
    """What a customer may see: status, collection date and payment state. No name or phone number."""
    order = get_order(conn, (code or "").strip().upper())
    if order is None:
        return None
    paid = _paid_total(conn, order["order_id"])
    state = "Paid" if paid >= order["total_price"] else ("Partly paid" if paid > 0 else "Unpaid")
    last = conn.execute("SELECT changed_at FROM status_log WHERE order_id = ? ORDER BY log_id DESC LIMIT 1",
                        (order["order_id"],)).fetchone()
    return {"order_code": order["order_code"], "status": order["status"], "pickup_date": order["pickup_date"],
            "payment": state, "updated_at": last["changed_at"] if last else None}
