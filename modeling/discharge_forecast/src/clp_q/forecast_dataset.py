"""ForecastArchiveDataset: NH GenericDataset whose forecast branch reads archived forecasts.

Why: NH's BaseDataset fills `x_d_forecast` from the same date-indexed column at the
target dates, so reanalysis/observed weather there = perfect future knowledge (L1).

Plan (PLAN.md §5.2):
  * load forecasts/<basin>.nc with dims (issue_date, lead, variable)
  * in __getitem__, issue_date = date[forecast_start_idx]; replace each
    x_d_forecast[var] with forecasts[issue_date, leads] (leads from latency.yml)
  * drop samples whose issue_date has no archived forecast (no fallback)
  * normalize forecast variables with the training scaler of the matching hindcast variable
  * register with neuralhydrology.datasetzoo.register_dataset("clp_forecast", ...)

Status: stub.
"""
