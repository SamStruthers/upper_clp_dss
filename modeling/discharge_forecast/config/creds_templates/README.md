Credential templates (no secrets). Copy into the git-ignored `<repo>/creds/discharge_forecast/`
and fill in the placeholders:

```bash
cp modeling/discharge_forecast/config/creds_templates/{earthdata_netrc,cdsapirc} creds/discharge_forecast/
chmod 600 creds/discharge_forecast/*
```

`clp_q.creds.use_credentials()` points `NETRC` and `CDSAPI_RC` at those files, so nothing
goes in your home directory. For GitHub Actions, store the same contents as repository
secrets instead of files.
