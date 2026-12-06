"""Gate checks (PLAN.md §5.0). Re-runnable; writes to data/discharge_forecast/gate_checks/.

1. CLAFTCCO metadata (CDSS) and its USGS link; NLDI basin polygon and area.
2. Every USGS site upstream of the canyon mouth (Poudre gauges to exclude).
3. Caravan basins overlapping / near the CLP basin -> exclusion candidates.
4. Caravan MultiMet layout: products, basins, date ranges, lead times, variables.
5. Forecast archives available for CLP (WeatherBench2 HRES, ECMWF open data, GEFSv12).
6. Real-time latency of each live input at the time the script runs.

Run (no project env needed):
  uv run --no-project --python 3.12 --with xarray --with zarr --with gcsfs --with s3fs \
      --with geopandas --with requests python scripts/01_data/00_gate_checks.py
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from clp_q.paths import DATA_DIR  # noqa: E402

OUT = DATA_DIR / "gate_checks"
CDSS = "https://dwr.state.co.us/Rest/GET/api/v2"
NLDI = "https://api.water.usgs.gov/nldi/linked-data"
MULTIMET = "gs://caravan-multimet/v1.1/{}/timeseries.zarr/"
MM_PRODUCTS = ["CPC", "IMERG", "CHIRPS", "ERA5_LAND", "CHIRPS_GEFS", "HRES", "GRAPHCAST"]
ABBREV = "CLAFTCCO"
BUFFER_KM = 10
EQUAL_AREA = 5070


def get(url, params=None, tries=3, **kw):
    for i in range(tries):
        r = requests.get(url, params=params, timeout=180, **kw)
        if r.ok:
            return r
        time.sleep(2 * (i + 1))
    r.raise_for_status()


def clp_station() -> dict:
    tele = get(f"{CDSS}/telemetrystations/telemetrystation/", dict(format="json", abbrev=ABBREV)).json()["ResultList"][0]
    sw = get(f"{CDSS}/surfacewater/surfacewaterstations/", dict(format="json", abbrev=ABBREV)).json()["ResultList"][0]
    return dict(abbrev=ABBREV, usgs_id=sw["usgsSiteId"], name=sw["stationName"], lat=sw["latitude"], lon=sw["longitude"],
                record_start=sw["startDate"][:10], record_end=sw["endDate"][:10],
                telemetry_por_start=tele["stationPorStart"][:10], status=tele["stationStatus"], wdid=tele["wdid"])


def clp_basin(usgs_id: str) -> tuple[gpd.GeoDataFrame, dict]:
    site = get(f"{NLDI}/nwissite/USGS-{usgs_id}").json()["features"][0]
    basin = gpd.read_file(get(f"{NLDI}/nwissite/USGS-{usgs_id}/basin").text)
    area = basin.to_crs(EQUAL_AREA).area.sum() / 1e6
    ogc = get(f"https://api.waterdata.usgs.gov/ogcapi/v0/collections/monitoring-locations/items/USGS-{usgs_id}",
              dict(f="json")).json()["properties"]
    return basin, dict(comid=site["properties"]["comid"], nldi_area_km2=round(area, 1),
                       usgs_drainage_area_mi2=ogc.get("drainage_area"), nldi_area_mi2=round(area / 2.58999, 1))


def upstream_usgs_sites(comid: int) -> pd.DataFrame:
    feats = get(f"{NLDI}/comid/{comid}/navigation/UT/nwissite", dict(distance=9999)).json()["features"]
    return pd.DataFrame([dict(site=f["properties"]["identifier"], name=f["properties"]["name"]) for f in feats])


def open_mm(product):
    import xarray as xr
    return xr.open_zarr(MULTIMET.format(product), chunks=None, storage_options=dict(token="anon"))


def multimet_summary() -> pd.DataFrame:
    rows = []
    for p in MM_PRODUCTS:
        d = open_mm(p)
        lead = d.lead_time.values.astype("timedelta64[D]").astype(int) if "lead_time" in d.dims else None
        rows.append(dict(product=p, n_basins=d.sizes["basin"], start=str(d.date.values[0])[:10], end=str(d.date.values[-1])[:10],
                         leads=f"{lead.min()}-{lead.max()} d" if lead is not None else "", variables=" ".join(d.data_vars)))
    return pd.DataFrame(rows)


def caravan_near(basin: gpd.GeoDataFrame, usgs_id: str) -> pd.DataFrame:
    ids = open_mm("ERA5_LAND").basin.values.astype(str)
    us = {re.sub(r"^(camels|hysets)_", "", b): b for b in ids if re.match(r"^(camels|hysets)_\d{8}$", b)}
    minx, miny, maxx, maxy = basin.total_bounds
    pad = 0.6
    feats = get("https://api.waterdata.usgs.gov/ogcapi/v0/collections/monitoring-locations/items",
                dict(f="json", bbox=f"{minx-pad},{miny-pad},{maxx+pad},{maxy+pad}", limit=10000, site_type_code="ST")).json()["features"]
    cand = sorted({f["id"].replace("USGS-", "") for f in feats} & set(us))
    clp = basin.to_crs(EQUAL_AREA).geometry.union_all()
    rows = [dict(site=usgs_id, caravan_id="(target)", in_caravan=usgs_id in us)]
    for s in cand:
        try:
            g = gpd.read_file(get(f"{NLDI}/nwissite/USGS-{s}/basin").text).to_crs(EQUAL_AREA).geometry.union_all()
        except Exception as e:  # noqa: BLE001
            rows.append(dict(site=s, caravan_id=us[s], error=type(e).__name__))
            continue
        rows.append(dict(site=s, caravan_id=us[s], area_km2=round(g.area / 1e6, 1),
                         overlap_km2=round(g.intersection(clp).area / 1e6, 1), dist_km=round(g.distance(clp) / 1e3, 1)))
    df = pd.DataFrame(rows)
    df["exclude"] = (df.get("overlap_km2", 0).fillna(0) > 0.5).map({True: "nested_in_clp", False: ""})
    near = (df.get("dist_km").fillna(1e9) <= BUFFER_KM) & (df["exclude"] == "")
    df.loc[near, "exclude"] = "within_buffer"
    return df.sort_values(["exclude", "dist_km"], ascending=[False, True])


def forecast_archives() -> pd.DataFrame:
    import s3fs
    import xarray as xr
    rows = []
    wb2 = xr.open_zarr("gs://weatherbench2/datasets/hres/2016-2022-0012-1440x721.zarr", chunks=None, storage_options=dict(token="anon"))
    rows.append(dict(source="WeatherBench2 HRES 0.25deg (gs://weatherbench2)", start=str(wb2.time.values[0])[:10],
                     end=str(wb2.time.values[-1])[:10], note="00/12Z, 0-240 h every 6 h; 2m_temperature, total_precipitation"))
    s3 = s3fs.S3FileSystem(anon=True)
    ec = sorted(p.split("/")[-1] for p in s3.ls("ecmwf-forecasts") if re.search(r"/\d{8}$", p))
    rows.append(dict(source="ECMWF open data (s3://ecmwf-forecasts)", start=ec[0], end=ec[-1], note="resolution changed during record (verify)"))
    rf = sorted(p.split("/")[-1] for p in s3.ls("noaa-gefs-retrospective/GEFSv12/reforecast") if re.search(r"/\d{4}$", p))
    def inits(year):
        return sorted(p.split("/")[-1] for p in s3.ls(f"noaa-gefs-retrospective/GEFSv12/reforecast/{year}")
                      if re.search(r"/\d{10}$", p))
    first, last = inits(rf[0])[0], inits("2019")[-1]
    rows.append(dict(source="GEFSv12 reforecast (s3://noaa-gefs-retrospective)", start=first[:8], end=last[:8],
                     note="00Z daily, 5 members (c00,p01-p04), days 1-10 0.25deg; ~100 MB/member/day for tmp_2m+apcp+dswrf"))
    ops = sorted(p.split(".")[-1] for p in s3.ls("noaa-gefs-pds") if "gefs." in p)
    v12 = next(d for d in ops if d >= "20200901" and s3.exists(f"noaa-gefs-pds/gefs.{d}/00/atmos"))
    rows.append(dict(source="GEFS operational (s3://noaa-gefs-pds)", start=ops[0], end=ops[-1], note=f"v12 'atmos' layout from {v12}; earlier = GEFSv11"))
    return pd.DataFrame(rows)


def latencies() -> pd.DataFrame:
    import s3fs
    now = dt.datetime.now(dt.timezone.utc)
    today = now.date()
    d0 = (today - dt.timedelta(days=15)).isoformat()
    rows = []

    def add(name, fn):
        try:
            last = fn()
            lag = (today - last).days if isinstance(last, dt.date) else None
            rows.append(dict(source=name, last_available=str(last), lag_days_vs_today=lag))
        except Exception as e:  # noqa: BLE001
            rows.append(dict(source=name, last_available=f"ERR {type(e).__name__}: {str(e)[:100]}"))

    add("CDSS telemetry day CLAFTCCO", lambda: dt.date.fromisoformat(get(
        f"{CDSS}/telemetrystations/telemetrytimeseriesday/",
        dict(format="json", abbrev=ABBREV, parameter="DISCHRG", startDate=d0)).json()["ResultList"][-1]["measDate"][:10]))
    add("SNOTEL Joe Wright WTEQ", lambda: dt.date.fromisoformat(get(
        "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/data",
        dict(stationTriplets="551:CO:SNTL", elements="WTEQ", duration="DAILY", beginDate=d0, endDate=today.isoformat())
    ).json()[0]["data"][0]["values"][-1]["date"]))

    def era5l():
        r = get("https://archive-api.open-meteo.com/v1/archive", dict(latitude=40.6, longitude=-105.6, start_date=d0,
                end_date=today.isoformat(), daily="temperature_2m_mean", models="era5_land", timezone="GMT")).json()["daily"]
        return dt.date.fromisoformat(max(t for t, v in zip(r["time"], r["temperature_2m_mean"]) if v is not None))
    add("ERA5-Land (ERA5T via Open-Meteo)", era5l)

    def cpc():
        t = get(f"https://ftp.cpc.ncep.noaa.gov/precip/CPC_UNI_PRCP/GAUGE_GLB/RT/{today.year}/").text
        return dt.datetime.strptime(sorted(re.findall(r"lnx\.(\d{8})\.RT", t))[-1], "%Y%m%d").date()
    add("CPC global gauge RT", cpc)

    def imerg():
        # GES DISC moved to data.gesdisc.earthdata.nasa.gov (gpm1 host refused connections 2026-12-06);
        # listings there need an Earthdata login (NETRC set by clp_q.creds).
        import netrc
        import os

        from clp_q.creds import use_credentials
        use_credentials()
        user, _, pw = netrc.netrc(os.environ["NETRC"]).authenticators("urs.earthdata.nasa.gov")
        s = requests.Session()
        s.auth = (user, pw)
        # Directory listings return a security-banner page, so probe the expected daily file
        # for each recent day (first 8 bytes only) and return the newest that exists.
        for back in range(1, 8):
            day = today - dt.timedelta(days=back)
            url = (f"https://data.gesdisc.earthdata.nasa.gov/data/GPM_L3/GPM_3IMERGDE.07/{day:%Y/%m}/"
                   f"3B-DAY-E.MS.MRG.3IMERG.{day:%Y%m%d}-S000000-E235959.V07C.nc4")
            r = s.get(url, headers={"Range": "bytes=0-7"}, timeout=180)
            if r.ok and r.content[:4] == b"\x89HDF":
                return day
        raise RuntimeError("no IMERG Early daily file found in the last 7 days")
    add("IMERG Early daily", imerg)

    def gefs():
        s3 = s3fs.S3FileSystem(anon=True)
        f = s3.info(f"noaa-gefs-pds/gefs.{today:%Y%m%d}/00/atmos/pgrb2sp25/gec00.t00z.pgrb2s.0p25.f240")
        return f"00Z f240 posted {str(f['LastModified'])[:16]} UTC"
    add("GEFS 00Z control", gefs)

    def ecmwf():
        t = get(f"https://data.ecmwf.int/forecasts/{today:%Y%m%d}/00z/ifs/0p25/oper/").text
        steps = [int(s) for s in re.findall(r"-(\d+)h-oper-fc\.grib2", t)]
        return f"00Z oper present, max step {max(steps)} h" if steps else "00Z oper not yet posted"
    add("ECMWF IFS open data", ecmwf)
    df = pd.DataFrame(rows)
    df.insert(0, "checked_utc", now.isoformat(timespec="minutes"))
    return df


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    st = clp_station()
    basin, binfo = clp_basin(st["usgs_id"])
    basin.to_file(OUT / "clp_basin_nldi.geojson", driver="GeoJSON")
    (OUT / "clp_station.json").write_text(json.dumps({**st, **binfo}, indent=2))
    upstream_usgs_sites(binfo["comid"]).to_csv(OUT / "usgs_sites_upstream_of_claftcco.csv", index=False)
    mm = multimet_summary(); mm.to_csv(OUT / "multimet_products.csv", index=False)
    near = caravan_near(basin, st["usgs_id"]); near.to_csv(OUT / "caravan_basins_near_clp.csv", index=False)
    arch = forecast_archives(); arch.to_csv(OUT / "forecast_archives.csv", index=False)
    lat = latencies(); lat.to_csv(OUT / "latency.csv", index=False)
    print(json.dumps({**st, **binfo}, indent=2))
    for name, df in [("MultiMet", mm), ("Excluded Caravan basins", near[near["exclude"] != ""]), ("Archives", arch), ("Latency", lat)]:
        print(f"\n== {name}\n{df.to_string(index=False)}")


if __name__ == "__main__":
    main()
