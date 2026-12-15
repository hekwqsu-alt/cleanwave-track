"""CleanWave Track - Streamlit app. Run with:  streamlit run app.py"""
from datetime import date, timedelta
import streamlit as st
import db

db.init_db()
st.set_page_config(page_title="CleanWave Track", layout="centered")
st.title("CleanWave Track")

tab_new, tab_orders, tab_pay, tab_report, tab_track = st.tabs(
    ["New Order", "Orders and Status", "Payments", "Daily Report", "Track My Order"])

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
        pickup = st.date_input("Collection date", value=date.today() + timedelta(days=2), min_value=date.today())
        submitted = st.form_submit_button("Save order")
    if submitted:
        try:
            code, total = db.create_order(conn, name, phone, list(weights.items()), pickup)
            st.success(f"Order saved. Order code: {code}. Total: Rp{total:,}")
        except ValueError as e:
            st.error(str(e))
    conn.close()

for tab, label in ((tab_orders, "Orders and Status"), (tab_pay, "Payments"),
                   (tab_report, "Daily Report"), (tab_track, "Track My Order")):
    with tab:
        st.info(f"{label}: coming next.")
