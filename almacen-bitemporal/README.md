🇺🇸 **English (summary)** · 🇪🇸 [Español (full version)](README.es.md)

# Bitemporal warehouse · incremental by construction, proven with property-based tests, and leak-free point-in-time joins

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/almacen-bitemporal.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/almacen-bitemporal.yml)

Real data arrive late, out of order, duplicated and with corrections to things already published. This project keeps
**two times** for every fact (when it was true and when the warehouse learned it), proves that the incremental pipeline
gives **exactly** the same history as a full rebuild in any arrival order, and measures what a careless join costs a
machine-learning model.

| | |
|---|---|
| **Engine** | DuckDB. Append-only event log; each batch recomputes only the `(customer, attribute)` keys it touched |
| **Proof** | 5 properties hold on **2,000 random histories** (Hypothesis) against a separate Python reference; **8 of 8** deliberate breakages of the engine are caught |
| **Simulated world** | 20,000 customers, 420,664 events: 12,252 duplicates, 807 retractions, corrections and retroactive writes; arrival 1.0 days after validity at p50, 29.4 at p95 |
| **Consistency** | 412 daily batches: **0 differences** from a full rebuild; 400 keys re-checked with the Python reference: 0 different |
| **Leakage** | The same churn model: naive join AUC **0.98 offline, 0.50 in production**; valid-time-only join 0.92 → 0.58; bitemporal join **0.65 → 0.65** |
| **Scale** | 200,000 customers, 4.2 M events: a daily batch takes **0.66 s** (p95 0.93 s) versus **18.6 s** to rebuild, same result |
| **Scope** | Synthetic data built to contain these problems, one laptop. The size of the AUC gap depends on the simulation |

![AUC offline vs production, and cost per daily update](reports/img/resultados.en.png)

## The idea in one example

A monthly debt statement says 100. Weeks later, after the customer left, collections corrects it to 160 for the same
month. Asked "what was the debt on 1 March?", a normal table answers 160. A bitemporal warehouse answers **160 according
to what we know today, 100 according to what we knew on 1 March**. A model trained with 160 learned from the future; in
production it will only ever see 100.

## Run it

```bash
pip install -r requirements-dev.txt
pytest
python scripts/experimentos.py && python scripts/mutaciones.py && python scripts/informe.py
```

Evidence: [leakage](reports/fuga.json) · [scale](reports/escala.json) · [breakages](reports/mutaciones.json) ·
[environment](reports/entorno.json). Interactive dashboard: `reports/tablero.html` (download it and open it in a browser).
**Design, semantics and step-by-step guide:** [full README (Spanish)](README.es.md).
