🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# 3-month forecast · unemployment and informality

> Phase 7 of the observatory. Code: [`pronostico.py`](../../src/observatorio/pronostico.py) ·
> run: [`pronosticar_indicadores.py`](../../scripts/pronosticar_indicadores.py) ·
> decisions: [ADR-0006](../../docs/adr/ADR-0006-pronostico-desempleo.md) (Spanish).

## How it was evaluated
A monthly series computed from the ENEMDU microdata with the official methodology (41 months, January 2023 to May 2026).
**Rolling-origin backtesting**: 12 times, the model sees only the earlier months and forecasts 1, 2 and 3 months ahead
(forecasts from April 2025 to May 2026). Mean absolute error (MAE) in **percentage points**.

## Results

| Model | Unemployment · MAE (pp) | Informality · MAE (pp) |
|---|---|---|
| **Mean of the last 3 months** | **0.242** | **1.392** |
| Last value (baseline) | 0.326 | 1.835 |
| Exponential smoothing | 0.336 | 1.488 |
| SARIMA(1,0,0)(1,0,0)₁₂ | 0.380 | 6.168 |
| Same month last year | 0.406 | 1.691 |

**The simplest model wins**: averaging 3 months cuts the error by **26%** against repeating the last value for unemployment,
and by 24% for informality. With 41 months and a series with a lot of sampling noise (from 2.69% to 3.82% between December
2024 and January 2025), smoothing out that noise is worth more than modeling seasonality. SARIMA, more complex, does worse and
is unstable on informality: that is why models are always compared against simple baselines.

## Forecast (June to August 2026)

| Month | Unemployment | 80% interval | Informality | 80% interval |
|---|---|---|---|---|
| Jun 2026 | 3.03% | 2.58 – 3.47 | 54.97% | 52.75 – 57.18 |
| Jul 2026 | 3.03% | 2.60 – 3.46 | 54.97% | 52.69 – 57.24 |
| Aug 2026 | 3.03% | 2.66 – 3.40 | 54.97% | 53.27 – 56.66 |

The intervals are **empirical**: the 80% quantile of the real backtest errors for each horizon. With 12 errors per horizon they
are indicative.

![Unemployment forecast](pronostico_tasa_desempleo.png)
![Informality forecast](pronostico_tasa_empleo_sector_informal.png)

## Future check
When INEC publishes June, July and August 2026, the weekly pipeline will download them and re-running the script will be enough:
today's forecast will be evaluated against what was observed.

## Reproduce
```powershell
pip install -r requirements-ml.txt
$env:PYTHONPATH = "src"; python scripts/pronosticar_indicadores.py   # requires the ingestion (Phase 2)
```
