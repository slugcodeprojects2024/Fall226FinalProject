#!/usr/bin/env python
"""Builds data/ml/zone_features.parquet: where each taxi zone is.

    python ml/zone_features.py --data-dir data

Reads the TLC zone shapefile that ingestion/download.py puts in
data/raw/zones/taxi_zones/, and the zone groups from gold/nightlife_zones.
Distances come from zone centers in the shapefile's own projection (New York
State Plane, feet), converted to miles. That is rough (it ignores one-way streets
and bridges) but known at request time, which real trip miles are not.

Columns: zone_id, zone_name, x, y (miles), borough (code), group (code).
"""

import argparse
from pathlib import Path

import geopandas as gpd
import pandas as pd

BOROUGH_CODE = {"Manhattan": 0, "Brooklyn": 1, "Queens": 2, "Bronx": 3, "Staten Island": 4, "EWR": 5}
GROUP_CODE = {"quieter": 0, "neither": 1, "nightlife": 2}
FEET_PER_MILE = 5280.0


def build(shapefile: Path, nightlife_zones: Path | None) -> pd.DataFrame:
    gdf = gpd.read_file(shapefile)
    gdf = gdf.rename(columns={c: c.lower() for c in gdf.columns if c.lower() in ("locationid", "zone", "borough")})
    gdf = gdf.to_crs(2263)  # NY State Plane, feet
    gdf = gdf.dissolve(by="locationid", aggfunc={"zone": "first", "borough": "first"}).reset_index()
    centers = gdf.geometry.centroid
    zones = pd.DataFrame({
        "zone_id": gdf["locationid"].astype(int),
        "zone_name": gdf["zone"],
        "x": centers.x / FEET_PER_MILE,
        "y": centers.y / FEET_PER_MILE,
        "borough": gdf["borough"].map(BOROUGH_CODE).fillna(-1).astype(int),
    })
    zones["group"] = -1
    if nightlife_zones is not None and nightlife_zones.exists():
        groups = pd.read_parquet(nightlife_zones)[["zone_id", "zone_group"]]
        zones = zones.drop(columns="group").merge(groups, on="zone_id", how="left")
        zones["group"] = zones["zone_group"].map(GROUP_CODE).fillna(-1).astype(int)
        zones = zones.drop(columns="zone_group")
    return zones.sort_values("zone_id").reset_index(drop=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--shapefile", default=None, help="default: the .shp under data/raw/zones/taxi_zones/")
    args = ap.parse_args()
    data = Path(args.data_dir)
    shp = Path(args.shapefile) if args.shapefile else next((data / "raw/zones/taxi_zones").glob("*.shp"), None)
    if shp is None or not shp.exists():
        raise SystemExit("Zone shapefile not found. Run ingestion/download.py reference, or pass --shapefile.")
    table = build(shp, data / "gold/nightlife_zones")
    out = data / "ml"
    out.mkdir(parents=True, exist_ok=True)
    table.to_parquet(out / "zone_features.parquet", index=False)
    print(f"Wrote {out / 'zone_features.parquet'}: {len(table)} zones, "
          f"{int((table['group'] >= 0).sum())} with a zone group")
