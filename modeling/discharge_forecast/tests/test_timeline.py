import pytest

from clp_q.timeline import (assert_hindcast_respects_latency, assert_no_obs_in_forecast,
                            build_lagged_features, hindcast_input_names)

VARS = {"temperature_2m_mean": "era5land", "precipitation_imerg": "imerg_early",
        "streamflow": "streamflow_obs"}


def test_era5_is_lagged_and_obs_not():
    lags = build_lagged_features(VARS)
    assert lags["temperature_2m_mean"] >= 5
    assert "streamflow" not in lags


def test_unlagged_era5_is_rejected():
    with pytest.raises(ValueError, match="L2"):
        assert_hindcast_respects_latency(["temperature_2m_mean"], VARS)


def test_generated_names_pass():
    assert_hindcast_respects_latency(hindcast_input_names(VARS), VARS)


def test_streamflow_in_forecast_rejected():
    with pytest.raises(ValueError, match="L3"):
        assert_no_obs_in_forecast(["temperature_2m", "streamflow_shift1"])


def test_preregistered_season_is_unchanged():
    """Pre-registered metric window (decided 2026-12-06). Changing it after CV starts is leakage L6."""
    from clp_q.timeline import load_latency
    s = load_latency()["season"]
    assert (s["metric_start"], s["metric_end"], s["issue_start"]) == ("03-16", "07-10", "03-01")
