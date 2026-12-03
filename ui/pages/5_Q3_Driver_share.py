import streamlit as st

from common import show_outputs

show_outputs(
    "q3_driver_share",
    "Q3: When the fare rises, how much reaches the driver?",
    "For each Uber or Lyft trip, the fare premium is its base fare minus the route's normal base fare at the same hour, on "
    "the same kind of night, in the same quarter. Pass-through is how many extra dollars of driver pay come with each extra "
    "dollar of premium, holding trip miles and minutes fixed. We say above-normal fare, not surge, because the data does "
    "not flag surge pricing.",
)
