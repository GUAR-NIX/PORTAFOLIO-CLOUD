🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Public app · Ecuador Labor Observatory

**👉 [observatorio-laboral-ec.streamlit.app](https://observatorio-laboral-ec.streamlit.app/?lang=en)** (Streamlit
Community Cloud, redeploys itself on every push to `main`).

A Streamlit app with three tabs:

1. **Informality simulator**: describe an employed person (age, sex, marital status, education, area, province, industry
   and occupation) and see the probability that they work in the informal sector, compared with the national average, and
   which variables push it up or down (SHAP values from the [Phase 6](../reports/modelo_informalidad/README.md) model).
2. **Forecast**: unemployment and informality 3 months ahead with their interval and the backtesting error table
   ([Phase 7](../reports/pronostico/README.md)).
3. **About the model**: metrics, fairness, version and privacy.

The prediction logic is the same one the API uses ([`prediccion.py`](../src/observatorio/prediccion.py)). The app is
bilingual: pick the language in the app or with the `?lang=es` / `?lang=en` link.

## Run locally
```powershell
pip install -r app/requirements.txt
streamlit run app/app.py        # from observatorio-laboral-ec/ → http://localhost:8501
```

## Publish on Streamlit Community Cloud (free)
1. Sign in at <https://share.streamlit.io> with the GitHub account.
2. **Create app** → repository `GUAR-NIX/PORTAFOLIO-CLOUD`, branch `main`, file `observatorio-laboral-ec/app/app.py`.
3. Streamlit installs `app/requirements.txt`; on startup, the app downloads the published copy of the model.

The published copy of the model (`informalidad_lgbm.joblib`, 4 MB) is not stored in Git: it is an asset of the
[`artifacts-v1` release](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/releases/tag/artifacts-v1). The first time it is
needed, `prediccion.py` downloads it to `app/modelo/` and checks its SHA-256, so the app works in the cloud without the
microdata. To update it: retrain with `scripts/entrenar_informalidad.py`, upload the new file to the release and update the
SHA-256 in `prediccion.py` and in `artifacts.json`.

## Design
A color-blind-safe palette: blue for observed values and the factors that lower the probability, orange for the forecast, red
for the factors that raise it; every chart carries text and a legend, never color alone.
