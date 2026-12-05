# Q1: waiting at closing time

**Question.** Is waiting for an Uber or Lyft worse around closing time in bar-heavy zones, and is the wheelchair (WAV) gap wider then?

The script compares three groups hour by hour, by the hour of the request, 10 pm to 5 am: bar-heavy zones on Friday and Saturday nights, bar-heavy zones on weeknights (Sunday to Thursday) and quieter zones on Friday and Saturday nights. It reads Part A's `gold/group_hour_waits` only, and by default uses the last four quarters available. The split into the car arriving and the rider boarding, and the wheelchair gap, use Uber only, because Lyft's on-scene and wheelchair times are unreliable in some months. The method is in the docstring of `q1_closing_time_waits.py`.

## How to run

From the repo root, with the gold tables in `data/` (see the main README's Quick start):

```
make insights
```

or this question alone:

```
python insights/q1_closing_time_waits/q1_closing_time_waits.py --data-dir data
```

## What it writes to `out/`

| File | What |
|---|---|
| `q1_wait_by_hour.csv` | Median and 90th percentile total wait, median arrival and boarding time, and trips, by zone group, night type, request hour, app and wheelchair request; the last four quarters combined |
| `q1_wait_by_hour_quarter.csv` | The same, one row per quarter |
| `q1_total_wait_p50.png` | Median total wait by request hour, Uber and Lyft |
| `q1_total_wait_p90.png` | 90th percentile total wait by request hour |
| `q1_uber_arrival_boarding.png` | Uber wait split into the car arriving and the rider boarding |
| `q1_uber_wheelchair_wait.png` | Uber wait for wheelchair requests vs other requests |

## Key results

- In bar-heavy zones, Uber's median wait on Friday and Saturday nights is 4.8 minutes for a 1 am request, against 3.6 minutes on weeknights. Almost all of the difference is the car arriving (3.8 vs 2.6 minutes); boarding stays at about 0.7 minutes.
- Uber wheelchair requests in bar-heavy zones on Friday and Saturday nights wait about 7.4 to 8.5 minutes at the median, 2.1 to 3.5 minutes longer than other requests at every hour from 10 pm to 3 am, and the gap does not widen at closing time.
- We do not report how often wheelchair requests get an accessible car: the TLC files only hold completed trips, so that rate is 100% by construction.
