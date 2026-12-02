import streamlit as st

from common import show_outputs

show_outputs(
    "q1_closing_time_waits",
    "Q1: Is waiting at closing time worse?",
    "How long riders wait for an Uber or Lyft, by hour from 10 pm to 5 am, on Friday and Saturday nights in bar-heavy "
    "zones compared with weeknights and quieter zones. Wait is split into the car arriving and the rider boarding. "
    "Groups are computed from all trips, never from combined zone medians. Wheelchair figures use Uber only, "
    "because Lyft's wheelchair request times are unreliable.",
)
