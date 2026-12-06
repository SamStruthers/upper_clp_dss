"""CLAFTCCO daily discharge from CDSS (PLAN.md §6.1, leakage L9/L18).

Two series, joined by date:
  * official  (surfacewater/surfacewatertsday): the DWR record back to 1881. It already
    contains the USGS 06752000 record (identical values; checked 2026-12-06), so no
    separate USGS pull is needed. Flags: approval A/P/O, qual 'Ice'/'Eqp'.
  * telemetry (telemetrystations/telemetrytimeseriesday, DISCHRG): daily means from the
    real-time system, 1985-10 onward. ~96% of rows were last modified within 2 days
    of the date, so they are a close proxy for what an operator saw that morning.

Derived columns:
  q_target_mm  model TARGET. Official value, NaN where flagged Ice/Eqp (L18).
  q_input_mm   model INPUT for CLAFTCCO (hindcast only, L3). Telemetry value if it was last
               modified <= ASISSUED_MAX_EDIT_DAYS after the date (as-issued proxy, L9);
               otherwise NaN. Never back-filled from the approved record.
Units: cfs -> mm/day over the basin area from raw/clp_basin.json.

Outputs: raw/flow/claftcco_daily.parquet, raw/flow/claftcco_qa.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from clp_q import cdss  # noqa: E402
from clp_q.paths import RAW_DIR  # noqa: E402

ABBREV = "CLAFTCCO"
ASISSUED_MAX_EDIT_DAYS = 2
MASK_TARGET_QUAL = {"Ice", "Eqp"}
CFS_TO_M3S = 0.028316846592


def cfs_to_mm_per_day(q_cfs: pd.Series, area_km2: float) -> pd.Series:
    return q_cfs * CFS_TO_M3S * 86400 / (area_km2 * 1e6) * 1000


def main():
    basin = json.loads((RAW_DIR / "clp_basin.json").read_text())
    area = basin["area_km2"]

    off = cdss.surfacewater_daily(ABBREV)
    tel = cdss.telemetry_daily(ABBREV)
    for name, df in [("official", off), ("telemetry", tel)]:
        if df["date"].duplicated().any():
            raise ValueError(f"duplicate dates in {name} record")

    tel["edit_lag_days"] = (pd.to_datetime(tel["modified"].str[:10]) - tel["date"]).dt.days
    tel = tel.rename(columns={"q_cfs": "q_tele_cfs", "modified": "tele_modified"})
    off = off.rename(columns={"modified": "official_modified"})

    full = pd.date_range(min(off["date"].min(), tel["date"].min()), max(off["date"].max(), tel["date"].max()), freq="D")
    df = (pd.DataFrame({"date": full}).merge(off, on="date", how="left").merge(tel, on="date", how="left"))

    bad_target = df["qual"].isin(MASK_TARGET_QUAL) | (df["q_cfs"] < 0)
    df["q_target_mm"] = cfs_to_mm_per_day(df["q_cfs"].where(~bad_target), area)
    asissued = (df["edit_lag_days"] <= ASISSUED_MAX_EDIT_DAYS) & (df["q_tele_cfs"] >= 0)
    df["q_input_mm"] = cfs_to_mm_per_day(df["q_tele_cfs"].where(asissued), area)

    out = RAW_DIR / "flow"
    out.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out / "claftcco_daily.parquet", index=False)

    wy = df["date"].dt.year + (df["date"].dt.month >= 10)
    mj = df["date"].dt.month.between(3, 7)
    both = df[asissued & df["q_cfs"].notna() & (df["approval"] == "A")]
    rel = (both["q_tele_cfs"] - both["q_cfs"]).abs() / both["q_cfs"].clip(lower=1)
    qa = dict(
        area_km2=area,
        official=dict(start=str(off["date"].min().date()), end=str(off["date"].max().date()), n=int(len(off)),
                      approval=off["approval"].value_counts().to_dict(), qual=off["qual"].value_counts().to_dict(),
                      agency_ranges={a: [str(g["date"].min().date()), str(g["date"].max().date())] for a, g in off.groupby("agency")},
                      first_provisional=str(off.loc[off["approval"] != "A", "date"].min().date()),
                      missing_days_since_WY1911=int(df.loc[df["date"] >= "1910-10-01", "q_cfs"].isna().sum())),
        telemetry=dict(start=str(tel["date"].min().date()), end=str(tel["date"].max().date()), n=int(len(tel)),
                       share_edited_within_2d=round(float((tel["edit_lag_days"] <= ASISSUED_MAX_EDIT_DAYS).mean()), 3)),
        targets_masked_ice_eqp=int(bad_target.sum()),
        input_coverage_by_wy={int(k): round(float(v), 3) for k, v in df.loc[wy >= 1986].groupby(wy)["q_input_mm"].apply(lambda s: s.notna().mean()).items()},
        telemetry_vs_approved_rel_diff=dict(
            mar_jul_median=round(float(rel[mj].median()), 4), mar_jul_p90=round(float(rel[mj].quantile(.9)), 4),
            other_median=round(float(rel[~mj].median()), 4), other_p90=round(float(rel[~mj].quantile(.9)), 4)),
    )
    (out / "claftcco_qa.json").write_text(json.dumps(qa, indent=2))
    print(json.dumps({k: v for k, v in qa.items() if k != "input_coverage_by_wy"}, indent=2))
    cov = pd.Series(qa["input_coverage_by_wy"])
    print("WYs with <90% as-issued input coverage:", cov[cov < 0.9].round(2).to_dict())


if __name__ == "__main__":
    main()
