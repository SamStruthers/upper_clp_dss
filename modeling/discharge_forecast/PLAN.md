# CLP canyon mouth 7-day discharge forecast — working plan

**Goal:** Every morning (issue day **D**), forecast mean daily discharge at the Cache la
Poudre canyon mouth, **CDSS `CLAFTCCO`**, for days **D+1 … D+7**. Forecasts run from
**March 1 through early July** and are tuned for snowmelt; the main metric covers target dates **March 16 – July 10**. The model is a NeuralHydrology (NH)
LSTM, pre-trained on many snowmelt-dominated basins and then fine-tuned on the Poudre.

**Guiding rule:** at issue time, the model may only see what a forecaster could have
seen that morning. When we are unsure whether something is available, we assume it
is *not* (or is late). Each guardrail is enforced in code and covered by tests, so we
don't rely on remembering it.

Status legend: ✅ confirmed, ⚠️ assumption to verify, ⛔ blocking

## 0. Decisions (2026‑12‑06)

| # | Decision |
|---|---|
| Issue time | **06:00 MT** on day D (12:00 UTC under MDT, 13:00 UTC under MST) |
| Season | Issue from Mar 1; main metric on target dates **Mar 16 – Jul 10**; Mar 1–15 reported separately |
| Output | **Probabilistic forecasts are a v1 requirement** (`cmal` head). Daily file for the dashboard, designed after evaluation |
| Forecast product | GEFSv12 **control member `c00`** only, for issue dates **Dec 25 – Jul 10** (season + 7-day gap fill) |
| Compute | Historical pulls and GEFS extraction run **locally on the Mac** once a faster connection is available |
| Basins | Pre-train on global snow-dominated basins; western-US-only is an experiment |
| Out of v1 | Regulation/transbasin-import inputs |
| Build order | **Training + validation pipeline first.** No live model deployment until evaluation is done. The only live piece before then is the as-issued **logger** (data capture only), running **Feb – Jul** on GitHub Actions from Feb 1, 2027 |
| Credentials | NASA Earthdata (IMERG) and Copernicus CDS (ERA5-Land): templates in `config/creds_templates/`, filled-in copies in git-ignored `creds/discharge_forecast/` |


---

## 1. What we confirmed in NH source (v1.13.0, master as of 2026‑11‑26)

| Behavior | Finding | Consequence |
|---|---|---|
| NaN targets in loss | ✅ Masked (`~torch.isnan(ground_truth['y'])` in `training/loss.py`) | A melt-season-only target (NaN outside Mar 16 – Jul 10) works for extra weighting |
| Targets during warmup | ✅ Set to NaN before each period's start (`basedataset.py`) | Val/test samples can't be trained on targets from the warmup window |
| Normalization | ✅ Scaler is computed only on the training dataset; fine-tuning reloads the **base run's** scaler (`finetune.py`) | Statistics never use val/test data, as long as the training periods are clean |
| **Forecast inputs** | ⛔ `x_d_forecast[k] = v[forecast_start_idx:end]`: forecast inputs come from the **same date-indexed column** at the *target* dates. NH has no issue-date × lead-time loader. | Putting observed/reanalysis weather in `forecast_inputs` = **perfect knowledge of future weather (cheating)**. We need a custom dataset class that reads forecasts by issue date and lead (§6.2). |
| NaN targets with `CMALLoss` | ✅ Loss is computed per target; a sample is dropped for that target if **any** step in its last `predict_last_n` steps is NaN (`.any(1).any(1)`) | `streamflow_melt` only learns from windows fully inside Mar 16 – Jul 10; `streamflow` loses windows with an ice-masked day. Fine for v1; check the share of dropped samples in the audit |
| Built-in multi-lead metrics | ✅ The tester keeps one prediction per date and warns that it ignores the others when `predict_last_n > 1` | We write our own lead-aware evaluation from `save_all_output` (§8) |
| `lagged_features` | ✅ Shifts a column by N steps (`_shiftN`) | Native way to impose **data latency** on hindcast inputs (§2) |
| Apple Silicon | ⚠️ `device: mps` is documented; no other notes | Benchmark `mps` against `cpu`; set `PYTORCH_ENABLE_MPS_FALLBACK=1` |

---

## 2. Issue-time convention (the "timeline")

All latency rules live in `config/latency.yml` and are applied by `src/clp_q/timeline.py`.

- **Issue time:** 06:00 Mountain Time on day D (12:00 UTC from the March DST change; 13:00 UTC in February).
- **Target days:** local days D+1 … D+7 (lead 1–7). The forecast window also includes
  day D ("today") so the forecast LSTM starts on the issue day, but day D is **not scored**.
- **Season** (by *target* date, fixed now, `latency.yml`): forecasts are issued from
  **March 1**. The main metric and the extra-weighted `streamflow_melt` target cover
  **March 16 – July 10**. Target dates Mar 1–15 (ice season: 18% of 2010–26 flows are
  ice-flagged, 93% input coverage vs 3% and 100% for Mar 16–31) are reported separately
  and never used for model selection. Training uses all issue dates so the model sees
  the full accumulation season.
- **Hindcast window:** ends at D−1 for every input. Inputs with longer latency are
  shifted further back with `lagged_features`.

Latency was measured on 2026‑12‑06 from the gate check (`data/discharge_forecast/gate_checks/latency.csv`) and from posting timestamps (CDSS `modified`, HTTP `Last-Modified`, GES DISC listings). At 06:00 MT:

| Input | Day basis | Measured: newest data available on D | Configured extra lag | Status |
|---|---|---|---|---|
| CLAFTCCO discharge (CDSS telemetry daily) | local | D−1 (posted 23:50 MT on D−1) | 0 | ✅ |
| SNOTEL SWE / precip / temp (AWDB) | local | D−1 | 0 | ✅ |
| ERA5-Land (ERA5T) | UTC | D−6 | **6** (measured 5 + 1-day buffer) | ✅ |
| IMERG v07 Early daily | UTC | D−1 (posted ≈04:30 UTC on D) | **1** (buffer) | ✅ |
| CPC global gauge RT | UTC | D−1 posts ≈17:30 UTC on D (after 06:00 MT), some days 2 days late → D−3 at worst | **3** — experiment only, not a base-model input | ✅ |
| GEFS 00Z control, lead 1 ("recent weather" hindcast input) | UTC | D−1 | 0 | ✅ |
| GEFS 00Z control issued on D (forecast branch) | UTC days D … D+7 = leads 1–8 | f240 posted ≈05:20 UTC (≈22:20 MT on D−1) | — | ✅ |

**UTC vs. local day:** met data stay on UTC days ([D 00Z, D+1 00Z)). Mountain-time days
run 07Z to 07Z, so UTC day D ends at 17:00 MT on D. We never re-aggregate met data to
local days with data that wouldn't exist yet.

**Revised vs. as-issued data:** historical flow and SNOTEL are *revised/approved*
values, but real-time inputs are *provisional*. **Start logging real-time inputs every
day now** (`scripts/01_data/09_archive_realtime_snapshot.py`). That builds a true
as-issued archive for the operational test (§3, period T2), ready before March 2027.

---

## 3. Splits (water years, Oct 1 – Sep 30, identical for every basin)

### Why we go back to 2001
The first draft trained Stage B on WY2017–2021 only, which was too little: five
melt seasons per basin, and only five Poudre melt seasons to fine-tune on. Those years
were the limit because the forecast archives in Caravan MultiMet start in 2016.
CLAFTCCO isn't in MultiMet anyway, so we compute forecasts for every basin ourselves.
That lets us use the **GEFSv12 reforecast, which covers 2000–2019 with the same model
as operational GEFS since 2020‑09‑23**. This roughly quadruples the training years.

Neither alternative is acceptable:
- Filling pre-2016 forecast inputs with ERA5-Land is perfect-future weather (L1).
- Mixing GEFSv11 into the record is a different model with different biases (L17).

GEFSv12 has no operational forecasts from 2020‑01‑01 to 2020‑09‑22, so most of WY2020
contributes no samples. It acts as a natural gap year.

| Stage | Purpose | Train | Validate | Notes |
|---|---|---|---|---|
| **A** (optional) | Hindcast-only simulation LSTM, ERA5-Land; learns snow dynamics from a long record | WY1982–2012 | WY2013–2016 | Ends before any CV year. Used to initialize Stage B's hindcast LSTM. |
| **B** | Handoff forecast LSTM, multi-basin | WY2001–2016 (16 yr) | WY2017–2022 via CV | Reforecast years for training |
| **B-final** | Retrain with frozen hyperparameters | WY2001–2022 | — | Number of epochs fixed from the CV, no early stopping |
| **C** | Fine-tune on CLAFTCCO | same as B / B-final | same | Uses the base scaler |
| **T1** (locked) | Test with archive inputs | — | — | **WY2023–2024** |
| **T2** (locked) | Test with **as-issued live-pipeline** inputs | — | — | **WY2025 → present**. The real exam: includes post-Cameron Peak and the HEFS overlap. |

**Forward-chaining CV** (never train on years after the validation year):
≤WY2016 → 2017; ≤2017 → 2018; ≤2018 → 2019; ≤2019 → 2021 (first year of operational
GEFS); ≤2021 → 2022. Folds 4–5 test whether the reforecast-trained model transfers to
operational GEFS.

**Pre-registered selection metric** (fixed now so we can't pick the metric after seeing results):
- Architecture and hyperparameters: median across all basins of **Mar 16 – Jul 10** KGE, averaged over leads 1–7.
- CLP fine-tuning choices: CLAFTCCO Mar 16 – Jul 10 KGE averaged over leads 1–7, taking the mean across the CV folds.
- Probabilistic check (v1 requirement): CRPS skill vs training-years climatology > 0 at every lead, and 80% interval coverage (PICP) between 70% and 90% on the CV years. A model that fails this isn't eligible, however good its KGE.
- KGE is computed on the predictive median.
- Tie-breaker: lead-7 peak-magnitude error.

**Check year types:** make sure train, val and test each contain both a big and a small
snowpack year at CLP (`notebooks/split_year_types` will tabulate March 1 and April 1 SWE by split).

---

## 4. Leakage register (where a model could cheat, and the guardrail for each)

| # | Ways the model could cheat | Guardrail | Enforced by |
|---|---|---|---|
| L1 | Observed/reanalysis weather used as the "forecast" | Forecast branch reads **only** issue-date-indexed archived forecasts | `ForecastArchiveDataset` + `tests/test_no_future_inputs.py` |
| L2 | Hindcast inputs newer than their real latency (e.g. ERA5-Land for D−1) | `lagged_features` shifts from `latency.yml` | `timeline.py`, audit script |
| L3 | Observed flow (or any input built from it) leaking into the forecast branch | Discharge is a hindcast-only input, last value at D−1; checked against the config | `02_build/02_leakage_audit.py` |
| L4 | Val/test years shaping normalization | Scaler from training only; fine-tuning reuses the base scaler | NH (verified) + audit |
| L5 | Basin selection or static attributes computed over the full record (including test years) | Recompute `frac_snow` and other climate attributes from **WY1982–2016 only**; topographic attributes are OK | `05_select_basins.py` |
| L6 | Climatology benchmark or season definition using test years | Day-of-year climatology from WY1982–2016; season fixed at Mar 16 – Jul 10 (target date) in advance | `benchmarks.py` |
| L7 | Neighbor basins in the same held-out year | Identical calendar splits for every basin | `splits.py` validator |
| L8 | Repeatedly peeking at the test set | Test periods locked; `99_final_test.py` needs `--final` and logs each access to `test_access_log.csv`; training configs that touch T1/T2 dates are rejected | `splits.py`, final-test script |
| L9 | Revised data in evaluation (approved flow, QC'd SNOTEL, final ERA5-Land vs ERA5T) | T2 scored with as-issued snapshots; T1 results flagged "revised inputs" | snapshot logger |
| L10 | Reforecasts "issued" earlier than they really could have been | Use only the 00Z run at the nominal issue date, available by ≈05:30 UTC per the measured operational timing | `latency.yml` |
| L11 | Gap-filling or interpolation that uses future values | Forward-fill only (or leave NaN + `nan_handling_method`); never interpolate across the issue time | `01_build_nh_dataset.py` |
| L12 | Upstream regulation data (imports, releases) used as forecast inputs | Only as hindcast inputs, never in the forecast window | audit |
| L13 | Using a cheating run as evidence | An **oracle run** (observed future weather) is allowed *only* as an upper-bound diagnostic, written under `runs/oracle_*` and labelled in every plot | eval script |
| L14 | Hyperparameter search large enough to overfit the validation years | Fixed search budget logged in `runs/search_log.csv`; seed ensembles; report the spread | train script |
| **L15** | **Other Poudre gauges**: nested basins in training (duplicated Poudre signal), or upstream gauge flows as inputs | Drop the 6 Caravan basins nested in the CLAFTCCO basin and the 13 within 10 km, incl. the Michigan River and Colorado headwaters that feed the transbasin imports (`config/excluded_basins.yml`). No other gauge (USGS or CDSS) is ever an input. Also enables an honest spatial-holdout test later. | `05_select_basins.py`, audit |
| **L16** | Reforecast vs operational ensemble mismatch (5-member reforecast vs 31-member operational mean) | Use the **control member `c00`** in both. An ensemble experiment uses `c00`+`p01–p04` in both. | `06_pull_gefs.py` |
| **L17** | Forecast model changes across the record (GEFSv11 before 2020‑09‑23; future upgrades) | GEFSv12 only; log GEFS version per issue date; re-check bias on any NOAA upgrade | `06_pull_gefs.py` |
| **L18** | Ice-affected or estimated winter flows shaping the March forecasts | Keep CDSS flags; Ice/Eqp **targets** → NaN; discharge **inputs** come only from telemetry edited ≤2 days after the date, otherwise NaN (never filled from the approved record) | `02_pull_flow_cdss.py` |

Under identical calendar splits, a nested basin's flow from a training year doesn't
reveal a test year. So L15 is mostly about not double-counting the Poudre and keeping
a clean spatial holdout possible. It costs only 19 of hundreds of candidate basins.

---

## 5. Gate check results (2026‑12‑06) ✅

Script: `scripts/01_data/00_gate_checks.py`. Outputs: `data/discharge_forecast/gate_checks/`.

1. **CLAFTCCO** is the DWR-operated site linked to USGS `06752000`, at the same location
   (≈20 m apart, NHDPlus COMID 2900705). The CDSS daily record runs from 1881‑07‑01 and
   telemetry from 1985‑04‑15. The NLDI basin is 2,734 km² (1,055.7 mi²), matching the
   USGS drainage area of 1,054 mi².
2. **CLAFTCCO is not in Caravan or MultiMet.** Six Caravan basins sit inside its basin and
   13 more share its divide or lie within 10 km → excluded (L15). No downstream Caravan
   basin contains it.
3. **MultiMet (`gs://caravan-multimet/v1.1/{PRODUCT}/timeseries.zarr`)**:

   | Product | Dates |
   |---|---|
   | ERA5-Land | 1950 → 2024‑10‑31 |
   | IMERG Early | 2000‑06 → 2024‑10 |
   | CPC | 1979 → 2024‑07 |
   | HRES | **2016‑01‑01 → 2024‑09‑30**, leads 1–10 (the paper's Table 1 is wrong) |
   | GraphCast | 2016‑01‑02 → 2023‑12‑21 |
   | CHIRPS-GEFS | 2000 → 2024‑01, leads 1–16 |

   Variables use product prefixes, e.g. `era5land_temperature_2m`, `hres_total_precipitation`.
4. **Forecast archives we can build for CLP ourselves:**
   - **GEFSv12 reforecast** 2000‑01‑01 → 2019‑12‑31 plus **operational GEFSv12** 2020‑09‑23 → present (AWS) ← **primary**
   - HRES: WeatherBench2 0.25° 2016‑01‑01 → 2023‑01‑10, then ECMWF open data 2023‑01‑18 → present (1-week gap; the open-data resolution changed during the record ⚠️) ← secondary experiment
5. **Latency:** see §2.

**Decision: Path B.** We compute all forecast inputs (GEFSv12 `c00`) for every basin
ourselves with one basin-averaging module, used by both the training build and the live
pipeline. MultiMet is used for ERA5-Land/IMERG/CPC on Caravan basins through 2024‑10
and as a cross-check of our averaging (§6.1).

---

## 6. Data acquisition and build

### 6.1 Extracting inputs for CLAFTCCO (not the USGS gauge)
- **Flow, pulled ✅ (`raw/flow/claftcco_daily.parquet`, QA in `claftcco_qa.json`):**
  - **Target** `q_target_mm` = official CDSS `surfacewatertsday`.
    - 1881 → present; continuous since WY1911 (2 missing days).
    - It already contains the USGS 06752000 record: USGS-sourced to 1990‑09‑30, DWR from 1986‑10‑01. Values are identical to USGS on all 44k overlapping days, so there is no separate USGS pull.
    - **Approved through WY2023; WY2024 onward is provisional** (`P`/`O`), so test periods T1 and T2 are scored against provisional flow.
    - 342 Ice/Eqp days → NaN target. Ice is only flagged from 2010 on; earlier winter ice days can't be identified.
  - **Input** `q_input_mm` = CDSS **telemetry** daily mean, kept only when it was last edited ≤2 days after the date. That's our proxy for what an operator saw that morning (L9).
    - 96.6% of telemetry days qualify. In Mar–Jul, telemetry differs from approved by a median of 1.3% (p90 7.5%).
    - Winter is the problem: ice (`Ice`) and seasonal shutdown (`Ssn`, e.g. Nov 2024–Feb 2025) values are rewritten weeks later. So as-issued coverage is only ~60–80% per water year, and **early-March inputs can be missing**.
    - The model must handle missing discharge inputs (NH `nan_handling_method` or a missing-data flag), never fill them from the approved record.
  - The USGS 06752000 series is never a training basin or an input.
- **Units:** cfs → mm/day with the NLDI area 2,734.3 km², to match Caravan
  (`mm/d = cfs × 0.0283168 × 86400 / 2,734.3e6 × 1000`). Transbasin imports make the
  runoff ratio look high; that's expected.
- **Polygon:** NLDI basin for COMID 2900705 (`gate_checks/clp_basin_nldi.geojson`). The
  split-catchment endpoint failed (HTTP 502) but the area already matches the USGS area
  to 0.2%. Retry it once in `01_basin_boundary.py` and keep whichever is closer.
- **Transbasin import source areas** (Grand River Ditch → Never Summer; Michigan Ditch →
  Michigan River headwaters; Laramie-Poudre Tunnel and Skyline Ditch → Laramie headwaters)
  are outside this polygon. Their weather drives part of CLAFTCCO's flow. Fine-tuning
  requires the same inputs as pre-training, so an "import area" forcing set is a
  later experiment, not part of the base model.
- **Forcings:** every series is a UTC-day, area-weighted basin average computed by one
  shared module (`src/clp_q/basin_average.py`) used for training *and* live operations:
  - ERA5-Land (CDS, ERA5T in real time)
  - GEFS `c00`: 3-hourly → UTC-day mean T2m, sum of precipitation and radiation
  - IMERG Early and CPC
  - Validated by recomputing 3–5 Caravan basins and comparing against MultiMet.
- **SNOTEL** (in-basin stations from the HUC8 screening): only for the CLP-only experiment.
  Other basins have no matching stations, so SNOTEL can't be a base-model input.

### 6.2 Pulls (`scripts/01_data/`)
| Script | Source | Output (`data/discharge_forecast/raw/…`) |
|---|---|---|
| `00_gate_checks.py` ✅ | see §5 | `../gate_checks/` |
| `01_basin_boundary.py` ✅ | NLDI basin (split-catchment tried first; currently HTTP 502, so whole outlet catchment, 0.16% off USGS area) | `clp_basin.gpkg`, `clp_basin.json` |
| `02_pull_flow_cdss.py` ✅ | CDSS `surfacewatertsday` (target) + `telemetrytimeseriesday` (as-issued input) for CLAFTCCO | `flow/claftcco_daily.parquet`, `flow/claftcco_qa.json` |
| `03_pull_snotel.py` | NRCS AWDB REST, in-basin stations | `snotel/*.parquet` (experiment only) |
| `04_pull_caravan.py` | Caravan v1.6 (Zenodo, ~25 GB netCDF tarball; keep attributes, streamflow, shapefiles for selected basins) | `caravan/` |
| `05_select_basins.py` | Derived; applies `excluded_basins.yml` + snow fraction from WY1982–2016 | `basin_lists/*.txt`, `selection_report.csv` |
| `06_pull_gefs.py` | GEFSv12 reforecast (`s3://noaa-gefs-retrospective`) + operational (`s3://noaa-gefs-pds`) `c00`, days 1–10, tmp_2m/apcp/dswrf. Stream → basin averages → delete grib. ≈0.6–0.7 TB streamed for 2000–2019 if every issue date is kept; about half if only issue dates Dec 25 – Jul 10 are pulled (season + 7-day gap fill). Run on a good connection or in AWS us-east-1. | `gefs/<basin>.nc` (issue_date × lead × var) |
| `07_build_clp_forcings.py` | ERA5-Land, IMERG, CPC for CLP (+ the MultiMet cross-check) | `clp_forcings/` |
| `08_pull_regulation.py` | CDSS telemetry for transbasin imports and reservoir releases (later phase) | `regulation/` |
| `09_archive_realtime_snapshot.py` | **Daily** cron: write exactly what live APIs return at issue time | `asissued/YYYY-MM-DD/` |

### 6.3 Build NH dataset (`scripts/02_build/`)
- `01_build_nh_dataset.py`: write GenericDataset layout to `data/discharge_forecast/nh/`
  - `time_series/<basin>.nc`: date-indexed hindcast inputs + targets (`streamflow`, `streamflow_melt` = NaN outside Mar 16 – Jul 10)
  - `forecasts/<basin>.nc`: dims `(issue_date, lead, variable)`, never re-indexed to valid date
  - `attributes/*.csv`: static attributes, climate attributes from WY1982–2016
- `src/clp_q/forecast_dataset.py`: `ForecastArchiveDataset(GenericDataset)`, registered as `clp_forecast`. It overrides `__getitem__` so `x_d_forecast` is filled from `forecasts[issue_date, leads]`, where `issue_date = date[forecast_start_idx]`. Issue dates with no archived forecast (e.g. most of WY2020) are dropped as samples, with no fallback to observations.
- `02_leakage_audit.py`: for random train/val samples, checks that:
  - every hindcast value's valid date ≤ issue date − 1 − lag
  - every forecast value's issue date == the sample's issue date
  - no excluded basin is in any basin list
  - discharge isn't a forecast input
  - the scaler period ⊂ training

  **Must pass before any training run.**

---

## 7. Model and training structure (`config/nh/`, `scripts/03_train/`)

- `stageA_sim.yml`: `cudalstm`, ERA5-Land hindcast inputs (lagged), `NSE` loss, seq 365.
- `stageB_forecast.yml`: `handoff_forecast_lstm`, `seq_length: 373`, `forecast_seq_length: 8`, `predict_last_n: 8`, `timestep_counter: true`.
  - Hindcast (365-day look-back, **every day of the year**, so the model sees the whole
    accumulation season): ERA5-Land precip, T2m, radiation, **snow water equivalent and
    soil moisture** (`_shift6`), IMERG Early (`_shift1`), discharge, day-of-year sin/cos.
  - Recent-weather gap fill: GEFS lead-1 T2m/precip for only the **last 7 hindcast steps**
    (the days ERA5-Land hasn't published yet), filled by `ForecastArchiveDataset` and NaN
    elsewhere. So each issue date needs GEFS runs from the 7 days before it.
  - Forecast: GEFS `c00` T2m, precipitation, shortwave radiation (leads 1–8).
  - Targets: `streamflow` + `streamflow_melt` (Mar 16 – Jul 10) with `target_loss_weights` (start 0.5/0.5).
  - Head: **`cmal` (required for v1)**, `CMALLoss`; a `regression` run is kept only as a debugging baseline.
- `stageC_finetune_clp.yml`: `mode: finetune`, `base_run_dir`, `finetune_modules` (head + handoff first, then everything).
- `train.py`: refuses to run if the audit hasn't passed for this dataset hash or if any config date touches T1/T2. Runs N seeds and logs to `runs/search_log.csv`.

Experiments (each compared on the forward-chaining CV):
1. Basin set: all / global snow-dominated (`frac_snow` ≥ 0.3) / western-US snow-dominated.
2. Stage A initialization vs. none.
3. CLP-only model with SNOTEL vs. pre-trained.
4. HRES (2016+) vs GEFS forecast inputs, on the overlapping years.
5. Regulation inputs (hindcast only); import-area forcings (after v1).
6. GEFS 5-member mean vs `c00`.
7. CPC precipitation as an extra hindcast input (`_shift3`).

---

## 8. Evaluation (`scripts/04_evaluate/`)

- `evaluate.py`: lead-aware metrics from `save_all_output` (we don't use NH's built-in multi-step metrics). For each lead 1–7, on target dates **Mar 16 – Jul 10** (plus a separate Mar 1–15 ice-season report):
  - KGE, NSE, log-NSE
  - peak-magnitude and peak-timing error
  - melt-season volume error
  - CRPS/PICP for `cmal`
- `benchmarks.py`: persistence (Q at D−1), WY1982–2016 day-of-year climatology, **HEFS FTDC2 as issued** (reuse `src/hefs/`), and the oracle upper bound (L13).
- `99_final_test.py`: the locked T1/T2 evaluation (L8).
- Report event classes separately: snowmelt, rain-on-snow, monsoon convective, post-fire.

---

## 9. Compute (M4)

Single-basin runs take minutes. Stage B with ~150–300 basins × 16 years × seq 373 is
≈3× the earlier estimate: expect roughly an hour or more per seed. Five CV folds × 3
seeds is an overnight-to-weekend job per configuration. Benchmark `cpu` vs. `mps` first.
The GEFS extraction (≈0.6–0.7 TB streamed) is the largest I/O job. Mamba/xLSTM are out
(CUDA-only dependencies).

## 10. Milestones (build order)

1. ✅ Gate checks → Path B (GEFSv12). ✅ CLAFTCCO flow + polygon.
2. Accounts + credentials (Earthdata, CDS).
3. **Training/validation pipeline** (needs the faster connection for the bulk pulls):
   - Caravan subset and basin selection with exclusions
   - `basin_average.py` + MultiMet cross-check
   - GEFS extraction (`c00`, Dec 25 – Jul 10 issue dates)
   - NH dataset build + `ForecastArchiveDataset` + leakage audit passing
   - Benchmarks (persistence, climatology, HEFS) on the CV years
   - Stage B CV → B-final → Stage C fine-tune; experiments
4. **In parallel, by Feb 1, 2027: as-issued logger on GitHub Actions** (data capture only, Feb – Jul). Even if the model isn't ready by March, the logs let us replay the 2027 season with exactly the inputs available each morning.
5. One locked T1/T2 evaluation and write-up.
6. Only then: live daily forecast run + dashboard file.

### Logger on GitHub Actions
- Fits easily: ~160 MB download and a few minutes per run. A standard runner has ~14 GB disk and a 6 h job limit. ~10 min/day stays within the free private-repo minutes (2,000/month).
- Schedule `cron: "0 12 * * *"` (UTC): 06:00 MT under daylight time, 05:00 MT in February.
- Store outputs outside the code repo history: a separate data repo or branch, or upload to SharePoint/cloud storage. Workflow artifacts expire after ≤90 days, so they aren't an archive.
- Earthdata/CDS credentials go in GitHub Secrets.
- GitHub can start scheduled runs late (sometimes tens of minutes) or skip them under load, and disables schedules after 60 days without repo activity. So the logger:
  - records its actual run time
  - **keeps only data whose posting time is ≤ 06:00 MT** where the source reports one (L9)
  - has a manual re-run trigger
