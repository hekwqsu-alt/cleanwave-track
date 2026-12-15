"""CleanWave Track - database layer (SQLite, standard library only)."""
import sqlite3
from datetime import date, datetime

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
    today = today or date.today()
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
                     (order_id, "Waiting", datetime.now().isoformat(timespec="seconds")))
    return code, total


def get_order(conn, code):
    return conn.execute(
        "SELECT o.*, c.name AS customer_name, c.phone FROM orders o "
        "JOIN customers c USING (customer_id) WHERE o.order_code = ?", (code,)).fetchone()
