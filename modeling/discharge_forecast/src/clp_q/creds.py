"""Point Earthdata (netrc) and CDS (cdsapirc) clients at the git-ignored creds files."""
from __future__ import annotations

import os
from pathlib import Path

from .paths import REPO_DIR

CREDS_DIR = REPO_DIR / "creds" / "discharge_forecast"
FILES = {"NETRC": CREDS_DIR / "earthdata_netrc", "CDSAPI_RC": CREDS_DIR / "cdsapirc"}


def use_credentials() -> None:
    """Set NETRC / CDSAPI_RC unless already set (e.g. by GitHub Actions secrets)."""
    for var, path in FILES.items():
        if var in os.environ:
            continue
        if not path.exists():
            raise FileNotFoundError(f"{path} missing; see config/creds_templates/README.md")
        if "YOUR_" in path.read_text():
            raise ValueError(f"{path} still has placeholder values; fill it in first")
        os.environ[var] = str(path)
