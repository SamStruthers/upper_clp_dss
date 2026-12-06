"""GEFSv12 control-member (c00) forecasts -> basin averages (PLAN.md §6.2, leakage L16/L17).

Reforecast 2000-01-01..2019-12-31 (s3://noaa-gefs-retrospective/GEFSv12/reforecast/YYYY/YYYYMMDD00/c00/Days:1-10/)
and operational 2020-09-23..present (s3://noaa-gefs-pds/gefs.YYYYMMDD/00/atmos/pgrb2sp25/gec00.*).
Variables: tmp_2m, apcp_sfc, dswrf_sfc. Stream each file, compute UTC-day basin averages for
every selected basin with clp_q.basin_average, delete the grib. Output gefs/<basin>.nc with
dims (issue_date, lead, variable) and a gefs_version attribute per issue date. GEFSv11
(before 2020-09-23) is never used.

Status: stub (not implemented). See PLAN.md.
"""


def main():
    raise NotImplementedError


if __name__ == "__main__":
    main()
