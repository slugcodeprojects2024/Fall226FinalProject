import streamlit as st

from common import show_outputs

show_outputs(
    "q2_cab_or_app",
    "Q2: When is a cab cheaper than the apps?",
    "Price gap between each app and a yellow cab, by pickup hour, on routes where both modes have at least 5 trips. "
    "Gaps are computed inside each route cell first, then averaged with trip weights and adjusted for trip distance. "
    "Cabs here are yellow cabs only; green taxis, which serve the outer boroughs, are not in the data. "
    "Prices leave out tips on both sides because cash tips in cabs are not recorded.",
    images=["q2_gap_p50.png", "q2_gap_p90.png", "q2_cab_share_by_zone.png"],
)
