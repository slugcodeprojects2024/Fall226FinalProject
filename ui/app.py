"""Last call: what does it cost to get home from a night out? Streamlit front end.

    streamlit run ui/app.py
"""

import altair as alt
import pandas as pd
import streamlit as st

from common import COLORS, ENTITIES, SCALE, api_post, load_zones, money, require_api, when_picker, zone_picker

st.set_page_config(page_title="Last call: cab or app?", page_icon=None, layout="wide")
st.title("Cab or app?")
st.caption("Price range, travel time and app wait for a ride home from a night out. "
           "These are typical values from past trips, not a live quote.")

require_api()
zones = load_zones()

left, right = st.columns(2)
with left:
    pu = zone_picker("Pickup zone", zones, "West Village", "pu")
with right:
    do = zone_picker("Drop-off zone", zones, "Park Slope", "do")
when = when_picker("predict")

if st.button("Compare", type="primary"):
    r = api_post("/predict", {"pu_zone": pu, "do_zone": do, "pickup_ts": when.isoformat()})
    if not r.ok:
        st.error(f"The API said {r.status_code}: {r.text}")
        st.stop()
    res = r.json()
    rows = [("Yellow cab", res["cab"]), ("Uber", res["uber"]), ("Lyft", res["lyft"])]
    app_best = res["app_platform"].capitalize()

    cab, app = res["cab"], res["app"]
    gap = app["p50"] - cab["p50"]
    overlap = max(cab["p10"], app["p10"]) < min(cab["p90"], app["p90"])
    if res["cheaper"] == "cab":
        verdict = f"The cab is typically {money(abs(gap))} cheaper than {app_best}."
    else:
        verdict = f"{app_best} is typically {money(abs(gap))} cheaper than the cab."
    if overlap and abs(gap) < 0.25 * max(cab["p90"] - cab["p10"], 1):
        verdict += " The ranges overlap a lot, so it is close to a toss-up."
    st.subheader(verdict)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Cab, typical price", money(cab["p50"]))
    m2.metric(f"{app_best}, typical price", money(app["p50"]))
    m3.metric("Travel time", f"{res['duration_min']:.0f} min")
    m4.metric(f"Wait for {app_best}", f"{res['app_wait_min']:.0f} min")

    data = pd.DataFrame([{"option": name, "p10": v["p10"], "p50": v["p50"], "p90": v["p90"]} for name, v in rows])
    base = alt.Chart(data).encode(y=alt.Y("option:N", sort=ENTITIES, title=None, axis=alt.Axis(labelFontSize=13)))
    bar = base.mark_bar(height=10, cornerRadius=4, opacity=0.55).encode(
        x=alt.X("p10:Q", title="Price in dollars, without tip", scale=alt.Scale(zero=False)), x2="p90:Q",
        color=alt.Color("option:N", scale=SCALE, legend=None),
        tooltip=["option", alt.Tooltip("p10:Q", format=".2f"), alt.Tooltip("p50:Q", format=".2f"), alt.Tooltip("p90:Q", format=".2f")])
    tick = base.mark_tick(thickness=3, size=22, color="#191919").encode(x="p50:Q")
    st.altair_chart((bar + tick).properties(height=170), width="stretch")
    st.caption("The bar runs from the 10th to the 90th percentile: about 4 in 5 comparable rides cost "
               "within it. The black tick is the median. Prices leave out tips.")

    with st.expander("Table view"):
        table = pd.DataFrame([{"option": name, "p10": v["p10"], "p50": v["p50"], "p90": v["p90"],
                               "wait p50 (min)": v.get("wait_p50_min"), "wait p90 (min)": v.get("wait_p90_min")}
                              for name, v in rows])
        st.dataframe(table, hide_index=True, width="stretch")
        st.caption(f"Model versions: {res['model_versions']}")
else:
    st.info("Pick two zones and a time, then press Compare.")
