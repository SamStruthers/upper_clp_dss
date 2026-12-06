"""Leakage L1: forecast-branch inputs must come from forecasts issued on the sample's issue date.

Placeholder until ForecastArchiveDataset exists (PLAN.md §5.2). Planned checks, on a
synthetic basin whose archived forecast value encodes its issue date and lead:
  * every x_d_forecast value decodes to issue_date == date[forecast_start_idx]
  * every hindcast value has valid date <= issue_date - 1 - extra_lag
  * samples whose issue date has no archived forecast are dropped, not filled
"""
import pytest

pytest.skip("ForecastArchiveDataset not implemented yet", allow_module_level=True)
