"""Basin exclusions (PLAN.md §4, leakage L15)."""
from __future__ import annotations

from pathlib import Path

import yaml

from .paths import CONFIG_DIR

TARGET_BASIN = "claftcco"


def load_excluded(path: Path = CONFIG_DIR / "excluded_basins.yml") -> set[str]:
    with open(path) as f:
        cfg = yaml.safe_load(f)
    return set(cfg.get("nested_in_clp", [])) | set(cfg.get("within_buffer", []))


def assert_no_excluded(basins: list[str], excluded: set[str] | None = None) -> None:
    """Fail if a basin list contains an excluded Poudre/neighbor basin."""
    bad = sorted(set(basins) & (excluded or load_excluded()))
    if bad:
        raise ValueError(f"Excluded basins in basin list: {bad} (leakage L15)")
