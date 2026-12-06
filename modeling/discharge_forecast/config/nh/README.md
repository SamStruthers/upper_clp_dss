NH config templates. `stageA_sim.yml` and `stageC_finetune_clp.yml` will follow the
Stage B template once gate checks fix the variable names. Dates and lags are not
hand-edited: `scripts/03_train/train.py` fills them from `config/splits.yml` and
`config/latency.yml` and refuses configs that touch the locked test years.
