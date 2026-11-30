"""Pick the bar-heavy ("nightlife") and quieter zones and write gold/nightlife_zones.

Inputs:
- data/raw/licenses/sla_active_licenses.csv: NY State liquor licenses with map points
- data/raw/zones/: the taxi zone shapefile and lookup
- data/gold/pickup_hour_totals: trips per zone by night type and hour (from etl/batch_job.py)

Rule (thresholds are arguments and are written to contracts/zone_groups.md):
- nightlife: on-premises licenses in the top --top-share of zones, AND a share of
  trips from 12 am to 4 am on Saturday and Sunday above the citywide share
- quieter: on-premises licenses at or below the --quiet-quantile of zones
- neither: everything else
Airports (zones 1, 132, 138) and the unknown zones (264, 265) are never in either group.

The 12-4 am Saturday/Sunday trips are exactly night_type "fri_sat" at hours 0-3,
so the share comes straight from gold/pickup_hour_totals.

Run locally from the repo root:
    .venv/bin/python etl/nightlife_zones.py
"""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

import geopandas as gpd
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
NYC_COUNTIES = {"New York", "Kings", "Queens", "Bronx", "Richmond"}
# License descriptions that are places to drink on the premises. Left out: shops,
# wholesale, hotels, ballparks, theaters, boats and catering halls.
ON_PREMISES = {"Restaurant", "Food & Beverage Business", "Additional Bar", "Club", "Cabaret"}
EXCLUDED = {1: "Newark Airport", 132: "JFK Airport", 138: "LaGuardia Airport", 264: "unknown", 265: "outside NYC"}
POINT = re.compile(r"POINT \((-?[\d.]+) (-?[\d.]+)\)")


def load_licenses() -> tuple[pd.DataFrame, dict]:
    path = DATA / "raw" / "licenses" / "sla_active_licenses.csv"
    lic = pd.read_csv(path, dtype=str, keep_default_na=False)
    nyc = lic[lic["Premises County"].isin(NYC_COUNTIES)]
    onp = nyc[nyc["Description"].isin(ON_PREMISES)].copy()
    coords = onp["Georeference"].str.extract(POINT)
    onp["lon"], onp["lat"] = pd.to_numeric(coords[0]), pd.to_numeric(coords[1])
    stats = {"nyc_licenses": len(nyc), "on_premises": len(onp),
             "no_point": int(onp["lon"].isna().sum())}
    return onp.dropna(subset=["lon", "lat"]), stats


def load_zones() -> gpd.GeoDataFrame:
    shp = gpd.read_file(DATA / "raw" / "zones" / "taxi_zones" / "taxi_zones.shp")
    shp = shp.to_crs(4326).dissolve(by="LocationID", as_index=False)[["LocationID", "geometry"]]
    lookup = pd.read_csv(DATA / "raw" / "zones" / "taxi_zone_lookup.csv")
    return shp.merge(lookup[["LocationID", "Borough", "Zone"]], on="LocationID", how="right")


def late_weekend_share(quarters: list[str] | None) -> tuple[pd.DataFrame, float, list[str]]:
    totals = pd.read_parquet(DATA / "gold" / "pickup_hour_totals")
    totals["year_quarter"] = totals["year_quarter"].astype(str)
    used = sorted(totals["year_quarter"].unique()) if not quarters else quarters
    totals = totals[totals["year_quarter"].isin(used)]
    late_mask = (totals["night_type"] == "fri_sat") & totals["hour"].between(0, 3)
    per_zone = totals.groupby("pu_zone")["trips"].sum().to_frame("trips")
    per_zone["late_trips"] = totals[late_mask].groupby("pu_zone")["trips"].sum()
    per_zone = per_zone.fillna({"late_trips": 0})
    per_zone["late_weekend_share"] = per_zone["late_trips"] / per_zone["trips"]
    citywide = per_zone["late_trips"].sum() / per_zone["trips"].sum()
    return per_zone.reset_index().rename(columns={"pu_zone": "zone_id"}), citywide, used


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--top-share", type=float, default=0.15, help="nightlife: top share of zones by licenses")
    parser.add_argument("--quiet-quantile", type=float, default=0.5, help="quieter: licenses at or below this quantile")
    parser.add_argument("--quarters", nargs="*", help="quarters of trips to use, e.g. 2024-Q2 (default: all available)")
    args = parser.parse_args()

    licenses, lic_stats = load_licenses()
    zones = load_zones()
    points = gpd.GeoDataFrame(licenses, geometry=gpd.points_from_xy(licenses["lon"], licenses["lat"]), crs=4326)
    matched = gpd.sjoin(points, zones[zones.geometry.notna()][["LocationID", "geometry"]], predicate="within", how="left")
    lic_stats["outside_zones"] = int(matched["LocationID"].isna().sum())
    lic_stats["matched"] = int(matched["LocationID"].notna().sum())
    counts = matched.dropna(subset=["LocationID"]).groupby("LocationID").size()

    share, citywide, used = late_weekend_share(args.quarters)
    table = (
        zones[["LocationID", "Zone", "Borough"]]
        .rename(columns={"LocationID": "zone_id", "Zone": "zone_name", "Borough": "borough"})
        .merge(share[["zone_id", "trips", "late_weekend_share"]], on="zone_id", how="left")
    )
    table["on_premises_licenses"] = table["zone_id"].map(counts).fillna(0).astype(int)
    table["late_weekend_share"] = table["late_weekend_share"].fillna(0.0)
    table["trips"] = table["trips"].fillna(0).astype(int)

    eligible = ~table["zone_id"].isin(EXCLUDED)
    nightlife_min = table.loc[eligible, "on_premises_licenses"].quantile(1 - args.top_share)
    quiet_max = table.loc[eligible, "on_premises_licenses"].quantile(args.quiet_quantile)
    is_nightlife = eligible & (table["on_premises_licenses"] >= nightlife_min) & (table["late_weekend_share"] > citywide)
    is_quiet = eligible & (table["on_premises_licenses"] <= quiet_max)
    table["zone_group"] = "neither"
    table.loc[is_quiet, "zone_group"] = "quieter"
    table.loc[is_nightlife, "zone_group"] = "nightlife"

    out = DATA / "gold" / "nightlife_zones"
    out.mkdir(parents=True, exist_ok=True)
    columns = ["zone_id", "zone_name", "borough", "on_premises_licenses", "late_weekend_share", "zone_group"]
    table[columns].to_parquet(out / "zones.parquet", index=False)

    snapshot = next((r["downloaded_at"][:10] for r in csv.DictReader((DATA / "raw" / "manifest.csv").open())
                     if r["file"] == "licenses/sla_active_licenses.csv"), "unknown")
    write_markdown(table, lic_stats, citywide, used, nightlife_min, quiet_max, args, snapshot)

    print(f"Licenses: {lic_stats}")
    print(f"Trips from quarters {used}; citywide late-weekend share {citywide:.2%}")
    print(f"Thresholds: nightlife >= {nightlife_min:.0f} licenses and share > {citywide:.2%}; quieter <= {quiet_max:.0f} licenses")
    print(table["zone_group"].value_counts().to_string())
    night = table[table["zone_group"] == "nightlife"].sort_values("on_premises_licenses", ascending=False)
    print("\nNightlife zones:")
    for r in night.itertuples():
        print(f"  {r.zone_id:3}  {r.zone_name:40} {r.borough:10} {r.on_premises_licenses:4} licenses  {r.late_weekend_share:6.2%}")
    print(f"\nWrote {out / 'zones.parquet'} and contracts/zone_groups.md")


def write_markdown(table, lic_stats, citywide, used, nightlife_min, quiet_max, args, snapshot) -> None:
    night = table[table["zone_group"] == "nightlife"].sort_values("on_premises_licenses", ascending=False)
    quiet = table[table["zone_group"] == "quieter"]
    lines = [
        "# Zone groups",
        "",
        "Written by `etl/nightlife_zones.py`. The batch job reads the same groups from `data/gold/nightlife_zones`.",
        "",
        "## Rule and thresholds",
        "",
        f"- **Nightlife (bar-heavy):** at least {nightlife_min:.0f} on-premises liquor licenses (the top {args.top_share:.0%} of zones), "
        f"and a share of trips from 12 am to 4 am on Saturday and Sunday above the citywide {citywide:.2%}.",
        f"- **Quieter:** at most {quiet_max:.0f} on-premises licenses (the bottom {args.quiet_quantile:.0%} of zones).",
        "- **Neither:** everything in between.",
        "- Airports (zones 1, 132, 138) and the unknown zones (264, 265) are in neither group.",
        "",
        "## Inputs",
        "",
        f"- **Trip shares** come from quarters {', '.join(used)}, all modes.",
        f"- **Licenses** are the NY State Liquor Authority active-license list, downloaded {snapshot}. "
        "It's a current snapshot, so bars that have closed since are missing.",
        f"- **License counts:** {lic_stats['nyc_licenses']:,} NYC licenses, of which {lic_stats['on_premises']:,} are "
        f"on-premises ({', '.join(sorted(ON_PREMISES))}).",
        f"- **Map matching:** {lic_stats['matched']:,} were placed in a taxi zone, {lic_stats['no_point']:,} had no map point, "
        f"and {lic_stats['outside_zones']:,} fell outside every zone.",
        "",
        "## Counts",
        "",
        "| Group | Zones |",
        "|---|---|",
        *[f"| {g} | {n} |" for g, n in table["zone_group"].value_counts().items()],
        "",
        f"## Nightlife zones ({len(night)})",
        "",
        "| Zone ID | Zone | Borough | On-premises licenses | Trips 12-4 am Sat/Sun |",
        "|---|---|---|---|---|",
        *[f"| {r.zone_id} | {r.zone_name} | {r.borough} | {r.on_premises_licenses} | {r.late_weekend_share:.2%} |" for r in night.itertuples()],
        "",
        f"## Quieter zones ({len(quiet)})",
        "",
        "| Borough | Zones |",
        "|---|---|",
        *[f"| {b} | {len(g)}: " + ", ".join(f"{name} ({zid})" for name, zid in sorted(zip(g["zone_name"], g["zone_id"]))) + " |"
          for b, g in quiet.groupby("borough")],
        "",
    ]
    (REPO / "contracts" / "zone_groups.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
