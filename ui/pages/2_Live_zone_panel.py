"""Live nightlife zone panel, fed by the Kafka and Spark Structured Streaming job."""

import streamlit as st

from common import api_get, load_zones, require_api

st.title("Live nightlife zone panel")
st.caption("The latest 15 minute window from the streaming job, which replays a Friday night in September 2026 "
           "as if it were happening now.")

require_api()
zones = load_zones()
night = zones[zones["zone_group"] == "nightlife"]
choice = st.selectbox("Nightlife zone", night["label"].tolist())
zone_id = int(night.loc[night["label"] == choice, "zone_id"].iloc[0])

st.button("Refresh")
r = api_get(f"/zones/{zone_id}/live")
if r.status_code == 404:
    st.info(r.json().get("detail", "No live data yet.") + " Start it with `make stream`.")
elif not r.ok:
    st.error(f"The API said {r.status_code}: {r.text}")
else:
    row = r.json()
    c1, c2, c3 = st.columns(3)
    c1.metric("Trips in the window", row.get("trips"))
    wait = row.get("wait_p50")
    c2.metric("Median wait", "n/a" if wait is None else f"{wait:.1f} min")
    cpm = row.get("cost_per_mile_p50")
    c3.metric("Median cost per mile", "n/a" if cpm is None else f"${cpm:.2f}")
    st.caption(f"Window starting {row.get('window_start')}")
