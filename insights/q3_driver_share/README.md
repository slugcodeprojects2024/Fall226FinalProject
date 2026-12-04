# Q3: how much of an above-normal fare reaches the driver?

**Question.** When an Uber or Lyft base fare is above normal at night, how much of the extra reaches the driver?

The normal fare is the route's median base fare at the same hour, on the same kind of night, in the same quarter (`fare_p50` in Part A's `gold/route_hour_prices`). The premium is the base fare minus the normal fare. Pass-through is the dollars of driver pay per extra dollar of premium, from a regression of driver pay on the premium, trip miles, trip minutes, the route's normal fare and a quarter effect, run separately for each platform, group and pickup hour. Groups are bar-heavy zones on Friday and Saturday nights and on weeknights (`silver/night_trips`) and quieter zones on Friday and Saturday nights (`silver/trips_sample`). Shared rides are excluded, and any platform, group and hour with fewer than 1,000 trips is hidden. The data does not flag surge pricing, so we say "above-normal fare", not "surge", and the result is an association, not a cause. The full method is in the docstring of `q3_driver_share.py`.

## How to run

From the repo root, with the silver and gold tables in `data/` (see the main README's Quick start):

```
make insights
```

or this question alone:

```
python insights/q3_driver_share/q3_driver_share.py --data-dir data
```

## What it writes to `out/`

| File | What |
|---|---|
| `q3_pass_through.csv` | Pass-through with its standard error and 95% interval, the per-mile and per-minute coefficients, drivers' average share of the base fare, the mean premium and trip counts, by platform, group and hour |
| `q3_pass_through.png` | Pass-through by hour for each platform and group |
| `q3_driver_share.png` | Drivers' average share of the base fare by hour, for each platform and group |

## Key results

- In bar-heavy zones on Friday and Saturday nights, about 32 to 35 cents of each premium dollar reaches the Uber driver, and about 21 to 27 cents reaches the Lyft driver.
- That is far less than drivers' average share of the base fare, which is about 71% to 77% for both apps in the same hours.
- Pass-through is lower in quieter zones on Friday and Saturday nights: about 18 to 31 cents for Uber and 11 to 23 cents for Lyft.
