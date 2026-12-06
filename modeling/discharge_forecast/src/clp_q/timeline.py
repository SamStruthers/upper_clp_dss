"""Issue-time availability rules (PLAN.md §2, leakage L1–L3).

Hindcast inputs are lagged to their real-time latency with NH `lagged_features`.
`latency.yml` is the single place these rules are defined.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .paths import CONFIG_DIR


def load_latency(path: Path = CONFIG_DIR / "latency.yml") -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def lagged_feature_name(var: str, lag: int) -> str:
    """Name NH gives a lagged copy of a feature."""
    return f"{var}_shift{lag}"


def build_lagged_features(var_to_source: dict[str, str], latency: dict | None = None) -> dict[str, int]:
    """Map each hindcast variable to its NH `lagged_features` shift.

    var_to_source: e.g. {"temperature_2m_mean": "era5land", "streamflow": "streamflow_obs"}
    Only variables with a positive extra lag are included; the model must then use the
    `_shiftN` column, never the unshifted one (checked by `hindcast_input_names`).
    """
    latency = latency or load_latency()
    table = latency["hindcast_inputs"]
    out = {}
    for var, source in var_to_source.items():
        if source not in table:
            raise KeyError(f"No latency rule for source '{source}' (variable {var})")
        lag = int(table[source]["extra_lag_days"])
        if lag > 0:
            out[var] = lag
    return out


def hindcast_input_names(var_to_source: dict[str, str], latency: dict | None = None) -> list[str]:
    """The names to place in NH `hindcast_inputs` (lagged names where a lag applies)."""
    lags = build_lagged_features(var_to_source, latency)
    return [lagged_feature_name(v, lags[v]) if v in lags else v for v in var_to_source]


def assert_hindcast_respects_latency(hindcast_inputs: list[str], var_to_source: dict[str, str],
                                     latency: dict | None = None) -> None:
    """Fail if a variable that needs a lag is used unshifted (or with too small a shift)."""
    lags = build_lagged_features(var_to_source, latency)
    for name in hindcast_inputs:
        base, _, shift = name.partition("_shift")
        required = lags.get(base, 0)
        used = int(shift) if shift else 0
        if used < required:
            raise ValueError(
                f"Hindcast input '{name}' uses lag {used} but '{var_to_source.get(base)}' "
                f"requires >= {required} (leakage L2)."
            )


def assert_no_obs_in_forecast(forecast_inputs: list[str], obs_vars: tuple[str, ...] = ("streamflow",)) -> None:
    """Observed discharge (or anything derived from it) must never be a forecast input (L3)."""
    bad = [f for f in forecast_inputs if any(f.startswith(o) for o in obs_vars)]
    if bad:
        raise ValueError(f"Observed-flow features in forecast_inputs: {bad} (leakage L3)")
