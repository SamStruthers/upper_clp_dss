"""Project paths. Data live under <repo>/data/discharge_forecast (git-ignored)."""
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = PROJECT_DIR.parents[1]
CONFIG_DIR = PROJECT_DIR / "config"
DATA_DIR = REPO_DIR / "data" / "discharge_forecast"
RAW_DIR = DATA_DIR / "raw"
NH_DATA_DIR = DATA_DIR / "nh"
RUNS_DIR = DATA_DIR / "runs"
ASISSUED_DIR = DATA_DIR / "asissued"
TEST_ACCESS_LOG = DATA_DIR / "test_access_log.csv"
