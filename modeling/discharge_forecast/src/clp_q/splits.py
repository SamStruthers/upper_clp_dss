"""Water-year splits and the test-set lock (PLAN.md §3, leakage L7/L8).

Every NH config that trains or validates must pass `assert_config_avoids_test`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from .paths import CONFIG_DIR


@dataclass(frozen=True)
class Period:
    start: date
    end: date

    def overlaps(self, other: "Period") -> bool:
        return self.start <= other.end and other.start <= self.end


def wy_period(first_wy: int, last_wy: int | None) -> Period:
    """Water years first_wy..last_wy inclusive (Oct 1 of first_wy-1 to Sep 30 of last_wy)."""
    end = date(last_wy, 9, 30) if last_wy is not None else date.max
    return Period(date(first_wy - 1, 10, 1), end)


def load_splits(path: Path = CONFIG_DIR / "splits.yml") -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def locked_test_periods(splits: dict | None = None) -> dict[str, Period]:
    splits = splits or load_splits()
    return {name: wy_period(*bounds) for name, bounds in splits["locked_test"].items()}


def _parse_nh_date(value) -> date:
    """NH config dates are DD/MM/YYYY strings (or already parsed dates)."""
    if isinstance(value, date):
        return value
    day, month, year = (int(x) for x in str(value).split("/"))
    return date(year, month, day)


def _as_list(value):
    return value if isinstance(value, list) else [value]


def assert_config_avoids_test(nh_cfg: dict, splits: dict | None = None) -> None:
    """Raise if any train/validation period in an NH config touches a locked test period."""
    locked = locked_test_periods(splits)
    for period in ("train", "validation"):
        starts = _as_list(nh_cfg.get(f"{period}_start_date", []))
        ends = _as_list(nh_cfg.get(f"{period}_end_date", []))
        if len(starts) != len(ends):
            raise ValueError(f"{period}: start/end date lists differ in length")
        for s, e in zip(starts, ends):
            p = Period(_parse_nh_date(s), _parse_nh_date(e))
            for name, test in locked.items():
                if p.overlaps(test):
                    raise ValueError(
                        f"{period} period {p.start}..{p.end} overlaps locked test {name} "
                        f"({test.start}..{test.end}). Refusing (leakage L8)."
                    )
        if nh_cfg.get(f"per_basin_{period}_periods_file"):
            raise NotImplementedError(
                "Per-basin period files are not checked yet; use global dates (leakage L7)."
            )


def validate_splits(splits: dict | None = None) -> None:
    """Internal consistency: no train/val overlap within a stage, nothing touches the test periods."""
    splits = splits or load_splits()
    locked = locked_test_periods(splits)
    for stage in ("stage_a", "stage_b", "stage_b_final"):
        cfg = splits[stage]
        periods = {k: wy_period(*cfg[k]) for k in ("train", "validation") if k in cfg}
        if "validation" in periods and periods["train"].overlaps(periods["validation"]):
            raise ValueError(f"{stage}: train and validation overlap")
        for k, p in periods.items():
            for name, test in locked.items():
                if p.overlaps(test):
                    raise ValueError(f"{stage}.{k} overlaps locked test {name}")
    for fold in splits["stage_b"]["cv_folds"]:
        if fold["val_wy"] <= fold["train_end"]:
            raise ValueError(f"CV fold must validate after its training years: {fold}")
    # Climatology (basin selection, DOY benchmark) may not see Stage B validation/CV years.
    clim = wy_period(*splits["climatology_years"])
    first_cv_val = min(f["val_wy"] for f in splits["stage_b"]["cv_folds"])
    if clim.overlaps(wy_period(first_cv_val, None)):
        raise ValueError("climatology_years overlap Stage B validation/CV years (leakage L5/L6)")
    for test in locked.values():
        if clim.overlaps(test):
            raise ValueError("climatology_years overlap a locked test period")
