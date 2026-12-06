"""Small CDSS REST client (Colorado DWR). Used by the history pull and the live snapshot logger."""
from __future__ import annotations

import time

import pandas as pd
import requests

BASE = "https://dwr.state.co.us/Rest/GET/api/v2"
PAGE_SIZE = 50000


def _get_all(endpoint: str, params: dict, tries: int = 4) -> list[dict]:
    """GET every page of a CDSS endpoint."""
    rows, page = [], 1
    while True:
        q = dict(format="json", pageSize=PAGE_SIZE, pageIndex=page, **params)
        for i in range(tries):
            r = requests.get(f"{BASE}/{endpoint}", params=q, timeout=300)
            if r.ok:
                break
            time.sleep(5 * (i + 1))
        r.raise_for_status()
        js = r.json()
        rows += js["ResultList"]
        if page >= js["PageCount"]:
            return rows
        page += 1


def surfacewater_daily(abbrev: str) -> pd.DataFrame:
    """Official daily record (approved + provisional), one row per date."""
    df = pd.DataFrame(_get_all("surfacewater/surfacewatertsday/", dict(abbrev=abbrev)))
    df["date"] = pd.to_datetime(df["measDate"].str[:10])
    return df.rename(columns={"value": "q_cfs", "flagA": "approval", "flagB": "qual",
                              "dataSource": "agency"})[["date", "q_cfs", "approval", "qual", "agency", "modified"]]


def telemetry_daily(abbrev: str, start: str = "01/01/1980", end: str | None = None,
                    parameter: str = "DISCHRG") -> pd.DataFrame:
    """Daily means from the real-time telemetry system (what an operator sees each morning)."""
    end = end or pd.Timestamp.today().strftime("%m/%d/%Y")
    df = pd.DataFrame(_get_all("telemetrystations/telemetrytimeseriesday/",
                               dict(abbrev=abbrev, parameter=parameter, startDate=start, endDate=end)))
    df["date"] = pd.to_datetime(df["measDate"].str[:10])
    return df.rename(columns={"measValue": "q_cfs", "flagA": "tele_flag_a", "flagB": "tele_flag_b",
                              "measCount": "n_obs"})[["date", "q_cfs", "tele_flag_a", "tele_flag_b", "n_obs", "modified"]]


def station(abbrev: str) -> dict:
    return _get_all("surfacewater/surfacewaterstations/", dict(abbrev=abbrev))[0]
