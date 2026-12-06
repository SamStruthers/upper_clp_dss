"""Write the NH GenericDataset layout to data/discharge_forecast/nh/: time_series/<basin>.nc (hindcast inputs + streamflow + streamflow_melt), forecasts/<basin>.nc with dims (issue_date, lead, variable), and attributes/*.csv (climate attributes from climatology_years only). Gaps: forward-fill or NaN only, never interpolate (leakage L11).

Status: stub (not implemented). See PLAN.md.
"""


def main():
    raise NotImplementedError


if __name__ == "__main__":
    main()
