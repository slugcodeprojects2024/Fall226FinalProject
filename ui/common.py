"""Shared bits for the Streamlit pages: the API client, the zone picker and the output viewer."""

from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import requests
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
INSIGHTS_DIR = Path(os.environ.get("INSIGHTS_DIR", "insights"))

# One color per entity on every page: slots 1 to 3 of the validated categorical palette.
COLORS = {"Yellow cab": "#257de0", "Uber": "#f47230", "Lyft": "#00b894"}
ENTITIES = list(COLORS)
SCALE = alt.Scale(domain=ENTITIES, range=[COLORS[e] for e in ENTITIES])


def api_get(path: str, **params):
    return requests.get(f"{API_URL}{path}", params=params, timeout=30)


def api_post(path: str, payload: dict):
    return requests.post(f"{API_URL}{path}", json=payload, timeout=60)


@st.cache_data(ttl=600, show_spinner=False)
def load_zones() -> pd.DataFrame:
    r = api_get("/zones")
    r.raise_for_status()
    zones = pd.DataFrame(r.json())
    zones["label"] = zones["zone_name"].fillna("Zone") + " (" + zones["borough"].fillna("?") + ", " + zones["zone_id"].astype(str) + ")"
    return zones


def api_ready() -> bool:
    try:
        return api_get("/health").ok
    except requests.RequestException:
        return False


def require_api():
    if not api_ready():
        st.error(f"The API at {API_URL} is not answering. Start it with `make up` and reload this page.")
        st.stop()


def zone_picker(label: str, zones: pd.DataFrame, default_name: str, key: str) -> int:
    labels = zones["label"].tolist()
    match = [i for i, n in enumerate(zones["zone_name"].tolist()) if n == default_name]
    index = match[0] if match else 0
    choice = st.selectbox(label, labels, index=index, key=key)
    return int(zones.loc[zones["label"] == choice, "zone_id"].iloc[0])


def next_saturday() -> date:
    today = date.today()
    return today + timedelta(days=(5 - today.weekday()) % 7 or 7)


def when_picker(prefix: str) -> datetime:
    col1, col2 = st.columns(2)
    d = col1.date_input("Date you ride (New York time)", value=next_saturday(), key=f"{prefix}_date")
    t = col2.time_input("Time you request the ride", value=time(1, 30), step=900, key=f"{prefix}_time")
    return datetime.combine(d, t)


def money(x: float) -> str:
    return f"${x:,.2f}"


def show_outputs(folder: str, title: str, method: str, images: list[str] | None = None):
    """Show the charts and tables a script in insights/<folder>/ wrote to its out/ folder."""
    st.title(title)
    st.markdown(method)
    out = INSIGHTS_DIR / folder
    pngs = sorted(out.rglob("*.png")) if out.exists() else []
    if images:
        pngs = sorted(pngs, key=lambda p: images.index(p.name) if p.name in images else len(images))
    csvs = sorted(out.rglob("*.csv")) if out.exists() else []
    if not pngs and not csvs:
        st.info(f"No results yet in `insights/{folder}/`. Run the script for this question, then reload.")
        return
    for png in pngs:
        st.image(str(png), width="stretch")
    for csv in csvs:
        with st.expander(f"Table view: {csv.name}"):
            st.dataframe(pd.read_csv(csv), width="stretch", hide_index=True)
