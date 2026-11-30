🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Model card · Probability of labor informality

> Phase 6 of the observatory. Code: [`modelo_informalidad.py`](../../src/observatorio/modelo_informalidad.py) ·
> training: [`entrenar_informalidad.py`](../../scripts/entrenar_informalidad.py) ·
> decisions: [ADR-0005](../../docs/adr/ADR-0005-modelo-informalidad.md) (Spanish).

## What it does
It estimates the probability that an **employed person** in Ecuador works in the **informal sector**, from their age, sex,
marital status, education level, area, province, industry and occupation. It uses the same definition as INEC's official rate
(`secemp = 2` over employed people aged 15 or older).

## Data
Monthly microdata from the **ENEMDU** survey (INEC), January 2023 to May 2026: **559,089 employed people** over 41 months.
**Temporal** validation, without mixing months:

| Set | Months | Rows | Use |
|---|---|---|---|
| Training | Jan 2023 → May 2025 (29) | 398,378 | fit the model |
| Validation | Jun 2025 → Nov 2025 (6) | 80,872 | early stopping (602 trees) |
| **Test** | **Dec 2025 → May 2026 (6)** | **79,839** | **final evaluation, only once** |

## Results (test months, weighted by the expansion factor)

| Model | ROC AUC | PR AUC | Brier | Log loss |
|---|---|---|---|---|
| No model (average rate) | 0.500 | 0.542 | 0.248 | 0.690 |
| Logistic regression | 0.881 | 0.889 | 0.139 | 0.429 |
| **LightGBM** | **0.910** | **0.918** | **0.120** | **0.375** |

**Well calibrated**: the informality the model estimates for each test month tracks the observed rate (53.8% vs. 54.2% over
the set; May 2026: 52.95% estimated, 52.84% observed in the microdata).

![Observed and estimated monthly informality](tasa_mensual_prueba.png)
![Calibration](calibracion.png)

## What the model learned (SHAP)
![Feature importance](shap_importancia.png)

- **Industry and occupation weigh more than everything else.** Agriculture, construction, transport and "other services"
  push toward informality; public administration and finance, toward formality.
- **Education protects**: with no schooling, the probability clearly rises; with higher education, it falls.
- **Age is U-shaped**: people under 20 and over 55 are more informal than those between 25 and 45, all else equal.
- **Rural areas add** to informality even after accounting for industry and occupation.

![Effect by education level and occupation](shap_categorias.png)
![Effect of age](shap_edad.png)

## Fairness (test months)

| Group | AUC | Observed informality | Estimated |
|---|---|---|---|
| Men | 0.897 | 54.9% | 54.2% |
| Women | 0.927 | 53.2% | 53.3% |
| Urban | 0.888 | 42.7% | 42.3% |
| Rural | 0.910 | 75.9% | 75.4% |

The model discriminates well and is calibrated in every group (differences under 1 point between observed and estimated). It
does not perform worse for women or for rural areas.

## Limits
- **It is not causal**: SHAP shows which variables the model uses, not what *causes* informality.
- Paid **domestic work** has its own category in the ENEMDU (`secemp = 3`) and by definition is not the "informal sector";
  that is why "Households as employers" shows a very negative effect.
- Provinces with few respondents per month rely on 41 months of data; even so, their effects are less precise than those of
  the large provinces.
- It must be retrained when the structure of the labor market changes; Phase 10 watches for drift.

## Reproduce
```powershell
pip install -r requirements-ml.txt
$env:PYTHONPATH = "src"; python scripts/entrenar_informalidad.py   # ~10 s; requires the ingestion (Phase 2)
```
