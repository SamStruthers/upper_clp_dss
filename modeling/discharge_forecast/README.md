# CLP canyon mouth 7-day discharge forecast

A NeuralHydrology model that forecasts daily discharge at CLAFTCCO / USGS 06752000 for
D+1 … D+7, tuned for snowmelt. It is pre-trained on snowmelt-dominated basins
(Caravan + MultiMet forecasts), then fine-tuned on the Poudre.

**Start with [PLAN.md](PLAN.md)**: timeline, splits, leakage register, data pulls, training and evaluation.

```
config/            splits.yml (water-year splits + locked test), latency.yml (data availability at issue time), nh/ templates
src/clp_q/         splits + test lock, timeline/latency guards, ForecastArchiveDataset (stub)
scripts/01_data/   pulls (00_gate_checks first), daily as-issued snapshot logger
scripts/02_build/  NH dataset build, leakage audit (must pass before training)
scripts/03_train/  training wrapper (checks splits + audit, runs seeds)
scripts/04_evaluate/ lead-aware metrics, benchmarks (persistence, climatology, HEFS), locked final test
tests/             guardrail tests
```

Data are written to `<repo>/data/discharge_forecast/` (git-ignored).

Environment (Python 3.12; NeuralHydrology needs >= 3.10):

```bash
cd modeling/discharge_forecast && uv sync && uv run pytest
```

Credentials: see `config/creds_templates/README.md` (Earthdata + CDS; filled-in copies live in the git-ignored `<repo>/creds/discharge_forecast/`).
