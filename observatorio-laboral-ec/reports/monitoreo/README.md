🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Drift monitor for the informality model

> Phase 10. Code: [`monitoreo.py`](../../src/observatorio/monitoreo.py) ·
> run: [`monitorear_deriva.py`](../../scripts/monitorear_deriva.py) ·
> decisions: [ADR-0008](../../docs/adr/ADR-0008-monitoreo-deriva.md) (Spanish).

Every Monday, after loading the new months, the pipeline compares each month with the training period and publishes the result
in the GitHub Actions run summary.

| What is measured | How | Alert |
|---|---|---|
| **Data drift** | PSI of each variable (age by deciles) with proportions weighted by the expansion factor | 0.1–0.2 watch · > 0.2 drift |
| **Discrimination** | Weighted AUC for the month | < 0.88 → retrain |
| **Calibration** | 3-month moving average of (estimated − observed informality) | ≥ 1.5 points → retrain |

![Drift and performance month by month](deriva_mensual.png)

## Current status (model `lgbm-202605`)
- **No drift** in the 12 months after training: maximum PSI between 0.04 and 0.10.
- The variable that moves most is always the **province**: the monthly sample is not representative by province, so its
  composition swings from one month to the next without the population changing. April 2026 reached 0.101 ("watch") and went
  back to 0.069 in May.
- **AUC between 0.90 and 0.92** outside training, above the 0.88 minimum.
- **Calibration**: April 2026 deviated 1.9 points in a single month (55.8% observed vs. 53.8% estimated), but March and May
  match; the 3-month average stays below the threshold. That is why the rule uses the moving average: one noisy month should
  not trigger a retrain.

Per-month detail in [`deriva_mensual.csv`](deriva_mensual.csv) and summary in [`resumen.json`](resumen.json).
