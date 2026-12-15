"""CleanWave Track - Streamlit app. Run with the Run button on start.py (or: streamlit run app.py)"""
from datetime import timedelta
import streamlit as st
import db

db.init_db()
st.set_page_config(page_title="CleanWave Track", layout="centered")
st.title("CleanWave Track")
st.caption("Prototype. Use made-up customer names and phone numbers only.")


def rp(n):
    return f"Rp{int(n):,}"


def flash(key):
    """Show (once) a message saved before a screen refresh."""
    msg = st.session_state.pop(key, None)
    if msg:
        getattr(st, msg[0])(msg[1])


def set_flash(key, kind, text):
    st.session_state[key] = (kind, text)
    st.rerun()


tab_new, tab_orders, tab_pay, tab_report, tab_track = st.tabs(
    ["New Order", "Orders and Status", "Payments", "Daily Report", "Track My Order"])

# ------------------------------------------------------------------ New Order
with tab_new:
    st.subheader("New order")
    conn = db.connect()
    services = db.list_services(conn)
    with st.form("new_order", clear_on_submit=True):
        name = st.text_input("Customer name")
        phone = st.text_input("Phone number", placeholder="08123456789")
        st.caption("Enter the weight in kg for each service used. Leave 0 for services not used.")
        weights = {}
        for s in services:
            weights[s["service_id"]] = st.number_input(
                f'{s["name"]} (Rp{s["price_per_kg"]:,}/kg)', min_value=0.0, step=0.5, key=f'w{s["service_id"]}')
        today = db.today_local()
        pickup = st.date_input("Collection date", value=today + timedelta(days=2), min_value=today)
        submitted = st.form_submit_button("Save order")
    if submitted:
        try:
            code, total = db.create_order(conn, name, phone, list(weights.items()), pickup)
            st.success(f"Order saved. Order code: {code}. Total: {rp(total)}")
        except ValueError as e:
            st.error(str(e))
    conn.close()

# ------------------------------------------------------------------ Orders and Status
with tab_orders:
    st.subheader("Orders and status")
    flash("flash_orders")
    conn = db.connect()
    c1, c2 = st.columns([3, 2])
    text = c1.text_input("Search by order code, name or phone", key="o_search")
    status_filter = c2.selectbox("Status", ["All"] + db.STATUS_FLOW, key="o_status")
    rows = db.search_orders(conn, text, None if status_filter == "All" else status_filter)
    if not rows:
        st.info("No orders found.")
    else:
        st.dataframe(
            [{"Order code": r["order_code"], "Customer": r["customer"], "Phone": r["phone"], "Status": r["status"],
              "Collect on": r["pickup_date"], "Total": rp(r["total_price"]), "Unpaid": rp(r["balance"])} for r in rows],
            hide_index=True)
        chosen = st.selectbox("Select an order to update", [r["order_code"] for r in rows], key="o_pick")
        order = next(r for r in rows if r["order_code"] == chosen)
        cur = db.STATUS_FLOW.index(order["status"])
        st.write(f'**{order["order_code"]}** - {order["customer"]} - now: **{order["status"]}** - unpaid: {rp(order["balance"])}')
        if cur < len(db.STATUS_FLOW) - 1:
            nxt = db.STATUS_FLOW[cur + 1]
            if st.button(f"Move to {nxt}", key="o_move"):
                try:
                    db.set_status(conn, chosen, nxt)
                    set_flash("flash_orders", "success", f"{chosen} is now {nxt}.")
                except ValueError as e:
                    st.error(str(e))
        else:
            st.success("This order has been collected.")
    conn.close()

# ------------------------------------------------------------------ Payments
with tab_pay:
    st.subheader("Payments")
    flash("flash_pay")
    conn = db.connect()
    unpaid = db.unpaid_orders(conn)
    if not unpaid:
        st.info("No unpaid orders.")
    else:
        st.write(f"**{len(unpaid)} unpaid order(s)**, total unpaid {rp(sum(o['balance'] for o in unpaid))}")
        st.dataframe(
            [{"Order code": o["order_code"], "Customer": o["customer"], "Total": rp(o["total_price"]),
              "Paid": rp(o["paid"]), "Unpaid": rp(o["balance"])} for o in unpaid],
            hide_index=True)
        pick = st.selectbox("Order to pay", [o["order_code"] for o in unpaid], key="p_pick")
        order = next(o for o in unpaid if o["order_code"] == pick)
        amount = st.number_input("Amount received (Rp)", min_value=0, max_value=int(order["balance"]),
                                 value=int(order["balance"]), step=1000, key=f"p_amount_{pick}")
        if st.button("Record payment", key="p_save"):
            try:
                left = db.record_payment(conn, pick, amount)
                set_flash("flash_pay", "success", f"Payment saved for {pick}. Unpaid left: {rp(left)}")
            except ValueError as e:
                st.error(str(e))
    conn.close()

# ------------------------------------------------------------------ Daily Report
with tab_report:
    st.subheader("Daily report")
    conn = db.connect()
    day = st.date_input("Day", value=db.today_local(), key="r_day")
    rep = db.daily_report(conn, day)
    m1, m2, m3 = st.columns(3)
    m1.metric("Orders created", rep["orders"])
    m2.metric("Sales value", rp(rep["sales_value"]))
    m3.metric("Cash received", rp(rep["revenue_received"]))
    st.write("**Most requested services**")
    if rep["services"]:
        st.dataframe([{"Service": s["service"], "Times ordered": s["times_ordered"], "Total kg": s["total_kg"]}
                      for s in rep["services"]], hide_index=True)
    else:
        st.info("No orders on this day.")
    conn.close()

# ------------------------------------------------------------------ Track My Order
with tab_track:
    st.subheader("Track my order")
    st.caption("Enter the order code from your receipt, for example CW-20261216-001.")
    code_in = st.text_input("Order code", key="t_code")
    if st.button("Check status", key="t_btn"):
        conn = db.connect()
        info = db.track_order(conn, code_in)
        conn.close()
        if info is None:
            st.error("Order code not found. Please check the code on your receipt.")
        else:
            st.success(f"Order {info['order_code']}: **{info['status']}**")
            st.write(f"Collection date: {info['pickup_date']}")
            st.write(f"Payment: {info['payment']}")
            if info["updated_at"]:
                st.caption(f"Last update: {info['updated_at'].replace('T', ' ')[:16]} (WIB)")
