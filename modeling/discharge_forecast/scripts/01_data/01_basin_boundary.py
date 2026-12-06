"""CLAFTCCO basin polygon (PLAN.md §6.1).

CLAFTCCO (CDSS) and USGS 06752000 are the same site (~20 m apart, NHDPlus COMID 2900705).
Tries the NLDI split-catchment basin for the linked USGS site, and the plain NLDI basin
(whole outlet catchment), and keeps whichever area is closer to the USGS published
drainage area (must be within 2%). Writes raw/clp_basin.gpkg and raw/clp_basin.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import geopandas as gpd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from clp_q import cdss  # noqa: E402
from clp_q.paths import RAW_DIR  # noqa: E402

NLDI = "https://api.water.usgs.gov/nldi/linked-data"
ABBREV = "CLAFTCCO"
EQUAL_AREA = 5070
MI2_PER_KM2 = 1 / 2.58999


def try_basin(url, params=None):
    try:
        r = requests.get(url, params=params, timeout=300)
        if r.ok and '"features"' in r.text:
            return gpd.read_file(r.text)
        print(f"  {url}: HTTP {r.status_code}")
    except requests.RequestException as e:
        print(f"  {url}: {type(e).__name__}")
    return None


def main():
    st = cdss.station(ABBREV)
    usgs_id, lat, lon = st["usgsSiteId"], st["latitude"], st["longitude"]
    usgs_area_mi2 = requests.get(
        f"https://api.waterdata.usgs.gov/ogcapi/v0/collections/monitoring-locations/items/USGS-{usgs_id}",
        params=dict(f="json"), timeout=120).json()["properties"]["drainage_area"]

    candidates = {
        "nldi_split_catchment": try_basin(f"{NLDI}/nwissite/USGS-{usgs_id}/basin",
                                          dict(splitCatchment="true", simplified="false")),
        "nldi_usgs_site": try_basin(f"{NLDI}/nwissite/USGS-{usgs_id}/basin"),
    }
    results = {}
    for name, g in candidates.items():
        if g is None:
            continue
        area = g.to_crs(EQUAL_AREA).area.sum() / 1e6
        results[name] = (g, area, abs(area * MI2_PER_KM2 - usgs_area_mi2) / usgs_area_mi2)
        print(f"{name}: {area:.1f} km2 = {area * MI2_PER_KM2:.1f} mi2 (USGS {usgs_area_mi2} mi2)")
    if not results:
        raise RuntimeError("No basin polygon could be retrieved from NLDI")
    name, (g, area, err) = min(results.items(), key=lambda kv: kv[1][2])
    if err > 0.02:
        raise RuntimeError(f"Basin area off by {err:.1%} from USGS drainage area; check the outlet")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    g = g[["geometry"]].assign(basin_id=ABBREV.lower(), method=name)
    g.to_file(RAW_DIR / "clp_basin.gpkg", driver="GPKG")
    meta = dict(basin_id=ABBREV.lower(), cdss_abbrev=ABBREV, usgs_id=usgs_id, cdss_lat=lat, cdss_lon=lon,
                method=name, area_km2=round(area, 2), area_mi2=round(area * MI2_PER_KM2, 2),
                usgs_drainage_area_mi2=usgs_area_mi2, area_rel_diff=round(err, 4))
    (RAW_DIR / "clp_basin.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
