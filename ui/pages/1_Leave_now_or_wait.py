"""Leave now or wait? The same trip priced at hourly start times."""

import altair as alt
import pandas as pd
import streamlit as st

from common import ENTITIES, SCALE, api_post, load_zones, money, require_api, when_picker, zone_picker

st.title("Leave now or wait?")
st.caption("Typical price and app wait for the same trip if you start now or a few hours later. "
           "Typical values from past trips, not live prices.")

require_api()
zones = load_zones()
left, right = st.columns(2)
with left:
    pu = zone_picker("Pickup zone", zones, "West Village", "t_pu")
with right:
    do = zone_picker("Drop-off zone", zones, "Park Slope", "t_do")
start = when_picker("timeline")
hours = st.slider("How many hourly starts", 2, 8, 4)

if st.button("Show the next hours", type="primary"):
    r = api_post("/timeline", {"pu_zone": pu, "do_zone": do, "pickup_ts": start.isoformat(), "hours": hours})
    if not r.ok:
        st.error(f"The API said {r.status_code}: {r.text}")
        st.stop()
    rows = []
    for item in r.json()["timeline"]:
        t = pd.to_datetime(item["pickup_ts"])
        for name, key in (("Yellow cab", "cab"), ("Uber", "uber"), ("Lyft", "lyft")):
            rows.append({"start": t, "option": name, "price": item[key]["p50"],
                         "wait": None if key == "cab" else item[key]["wait_p50_min"],
                         "wait90": None if key == "cab" else item[key]["wait_p90_min"]})
    df = pd.DataFrame(rows)

    first = df[df["start"] == df["start"].min()].set_index("option")
    app = df[df["option"] != "Yellow cab"]
    best = app.loc[app["price"].idxmin()]
    now_price = first.loc[best["option"], "price"]
    quick = app.loc[app["wait"].idxmin()]
    msg = (f"Cheapest app start: {best['option']} at {best['start']:%-I:%M %p}, typically {money(best['price'])}"
           + (f", {money(now_price - best['price'])} less than starting at {df['start'].min():%-I:%M %p}."
              if best["start"] != df["start"].min() and now_price > best["price"] else "."))
    st.subheader(msg)
    st.write(f"Shortest app wait: {quick['option']} at {quick['start']:%-I:%M %p}, about {quick['wait']:.0f} min.")

    price_chart = alt.Chart(df).mark_line(point=alt.OverlayMarkDef(size=70, filled=True), strokeWidth=2).encode(
        x=alt.X("start:T", title="Start time", axis=alt.Axis(format="%-I:%M %p")),
        y=alt.Y("price:Q", title="Typical price, dollars", scale=alt.Scale(zero=False)),
        color=alt.Color("option:N", scale=SCALE, sort=ENTITIES, legend=alt.Legend(title=None, orient="bottom")),
        tooltip=["option", alt.Tooltip("start:T", format="%-I:%M %p"), alt.Tooltip("price:Q", format=".2f")],
    ).properties(title="Price by start time", height=260)
    wait_df = df[df["option"] != "Yellow cab"]
    wait_chart = alt.Chart(wait_df).mark_line(point=alt.OverlayMarkDef(size=70, filled=True), strokeWidth=2).encode(
        x=alt.X("start:T", title="Time you request the ride", axis=alt.Axis(format="%-I:%M %p")),
        y=alt.Y("wait:Q", title="Typical wait, minutes", scale=alt.Scale(zero=True)),
        color=alt.Color("option:N", scale=SCALE, sort=ENTITIES, legend=alt.Legend(title=None, orient="bottom")),
        tooltip=["option", alt.Tooltip("start:T", format="%-I:%M %p"), alt.Tooltip("wait:Q", format=".1f"),
                 alt.Tooltip("wait90:Q", title="wait p90", format=".1f")],
    ).properties(title="App wait by request time", height=220)
    c1, c2 = st.columns(2)
    c1.altair_chart(price_chart, width="stretch")
    c2.altair_chart(wait_chart, width="stretch")
    st.caption("Cabs have no wait estimate because the data only records when a cab trip started, not when it was hailed.")
    with st.expander("Table view"):
        st.dataframe(df.rename(columns={"wait": "wait p50 (min)", "wait90": "wait p90 (min)"}), hide_index=True,
                     width="stretch")
else:
    st.info("Pick a trip and press the button.")
