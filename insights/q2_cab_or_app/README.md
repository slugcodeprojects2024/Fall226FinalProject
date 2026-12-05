# Q2: cab or app?

**Question.** When is a yellow cab cheaper than Uber or Lyft for a trip leaving a bar-heavy zone, hour by hour, 10 pm to 5 am?

The script compares rider cost without the tip on the same route, hour, night type and quarter (a "cell"), and counts a cell only if the cab and the app each have at least 5 trips in it. Uber and Lyft are compared with cabs separately. The headline gap is distance adjusted, so zone groups that ride different routes can be compared. It reads Part A's `gold/route_hour_prices`, `gold/pickup_hour_totals` and `gold/nightlife_zones`, and by default uses the last four quarters available. Yellow cabs only, because green taxis are not in the data. The full method is in the docstring of `q2_cab_vs_app.py`.

## How to run

From the repo root, with the gold tables in `data/` (see the main README's Quick start):

```
make insights
```

or this question alone:

```
python insights/q2_cab_or_app/q2_cab_vs_app.py --data-dir data
```

## What it writes to `out/`

| File | What |
|---|---|
| `q2_gap_by_hour.csv` | App cost minus cab cost (positive means the cab is cheaper) at the median and 90th percentile, raw and distance adjusted, with the share of cells where the cab is cheaper and coverage, by zone group, night type, hour and app |
| `q2_matched_fri_sat_vs_weeknight.csv` | The same gap on Friday and Saturday nights vs weeknights, using only cells present in both |
| `q2_cab_share_by_zone.csv` | Cab, Uber and Lyft trips and the cab share for each bar-heavy zone |
| `q2_gap_p50.png`, `q2_gap_p90.png` | The gap by hour, at the median and the 90th percentile |
| `q2_cab_share_by_zone.png` | Cab share of late-night trips in each bar-heavy zone |

## Key results

- In bar-heavy zones on Friday and Saturday nights the yellow cab is cheaper than both apps at the median in every night hour: by about $2 to $5 against Lyft and $3 to $7 against Uber (distance adjusted). The gap is largest at midnight ($5.41 against Lyft, $7.11 against Uber).
- In those hours, the cab is cheaper for about 74% to 88% of the trips in compared cells, depending on the hour and the app.
- Cabs are scarce outside Manhattan: 11 of the 22 bar-heavy zones (all in Brooklyn and Queens) have a cab share under 10% on Friday and Saturday nights, against 19% to 41% in the Manhattan zones.
