🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Bitemporal warehouse · incremental by construction, proven with property-based tests, and leak-free point-in-time joins

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/almacen-bitemporal.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/almacen-bitemporal.yml)

Real data arrive late, out of order, duplicated and with corrections to things already published. This project keeps
**two times** for every fact (when it was true and when the warehouse learned it), proves that the incremental process gives
**exactly** the same history as a full rebuild, in any arrival order, and measures what a careless join costs a machine
learning model.

| | |
|---|---|
| **Engine** | DuckDB. An append-only event log; each batch recomputes only the `(customer, attribute)` keys it touched |
| **Proof** | 5 properties hold on **2,000 random histories** (Hypothesis) against a separate Python reference; **8 of 8** deliberate breakages of the engine are caught |
| **Simulated world** | 20,000 customers and 420,664 events: 12,252 duplicates, 807 retractions, corrections and retroactive writes; they arrive 1.0 days after their validity at the median and 29.4 at p95 |
| **Consistency** | 412 daily batches: **0 differences** from the full rebuild; 400 keys re-checked with the Python reference: 0 different |
| **Leakage** | The same churn model: naive join AUC **0.98 in testing and 0.50 in production**; valid time only, 0.92 → 0.58; bitemporal join, **0.65 → 0.65** |
| **Scale** | 200,000 customers and 4.2 million events: a daily batch takes **0.66 s** (p95 0.93 s) vs. **18.6 s** to rebuild everything, with the same result |
| **Scope** | Synthetic data built to contain these problems, and a single laptop. The size of the AUC drop depends on the simulation |

![AUC in testing and in production, and cost per daily update](reports/img/resultados.en.png)

The interactive dashboard is in `reports/tablero.html`: download it and open it in a browser (English and Spanish).

## The idea in one example

A monthly statement says 100. Weeks later, after the customer has left, collections corrects it to 160 for the same month.
Asked "how much did they owe on March 1?", a normal table answers 160. A bitemporal warehouse answers **160 according to what
we know today and 100 according to what was known on March 1**. A model trained with 160 learned from the future: in
production it will only ever see 100.

## Semantics

An event asserts (or retracts) the value of a customer attribute from a valid instant `vd` and reaches the warehouse at
`llegada` (arrival). What is known at system instant `s`:

1. the events with `llegada <= s`; a repeated id counts once, with its first arrival;
2. for each `(customer, attribute, vd)` the last one to arrive wins (tie: higher id);
3. if it is a retraction, nothing is asserted at `vd` and the previous value applies again;
4. each assertion holds from its `vd` until the `vd` of the next one.

The history stores each segment `(vd, vh, value)` with the system interval `[sd, sh)` during which it was known that way.
Asking "what was it at `t` according to what was known at `T`" is filtering `vd <= t < vh and sd <= T < sh`.

The semantics are written twice: in Python, so they read like the definition
([`referencia.py`](src/bitemporal/referencia.py)), and in SQL with window functions and gaps and islands, so they are fast
([`motor.py`](src/bitemporal/motor.py)). Decision: [ADR-0001](docs/adr/0001-recalcular-claves-afectadas.md) (Spanish).

## How it is proven

| Property (400 random histories each) | What it guarantees |
|---|---|
| Incremental, in any order and batch split, = Python reference | The SQL implementation meets the definition |
| Rebuilding from scratch = incremental | There is no hidden state that depends on order |
| Repeating a batch changes nothing | Retries and reprocessing are safe |
| What the warehouse says was known at `s` = looking only at what had arrived by `s` | System time does not lie |
| At every bitemporal instant there is exactly one value | Intervals do not overlap |

Hypothesis deliberately generates small histories (3 customers, 2 attributes, times from 0 to 8) to force ties, duplicates,
retractions and disorder; if one fails, it shows the minimal history that breaks it.

**What if the tests catch nothing because they are badly written?** [`mutaciones.py`](scripts/mutaciones.py) breaks the
engine in 8 ways: duplicates counted wrong, ties reversed, retractions ignored, segments joined wrong, seeing an event before it
arrives, and batches that do not delete or that recompute with partial information. All 8 make between 2 and 4 properties
fail; with no changes, none fails ([result](reports/mutaciones.json)).

On top of that, a test compares the features from the full warehouse "according to what was known at the cutoff" with those
from a warehouse that **only received what had arrived by the cutoff**: they must be identical.

## The leakage experiment

The simulated world hides a per-customer risk that decides whether they leave. The legitimate signals (complaints,
provisional debt) are weak. The illegitimate ones are the usual: debt corrections that arrive after the customer leaves and a
"delinquent" flag written with 20-day retroactive validity.

Examples (customer, cutoff date) every 14 days; label: churn within the next 30 days. Training on cutoffs from days 90 to 240
(169,592 examples), testing on days 272 to 328 (60,602; 4.5% churn). The model is the same (gradient boosting) and only the way
features are joined changes. "In production" means evaluating with the features as they were known at each cutoff.

| Join | AUC in testing | AUC in production | Precision of the riskiest 5%, testing → production |
|---|---|---|---|
| Naive: the most recent value | 0.976 | **0.500** | 50.4% → 5.0% |
| Valid time only: the value at the cutoff, as known today | 0.922 | 0.584 | 65.7% → 9.1% |
| **Bitemporal: what was known at the cutoff** | **0.652** | **0.652** | **13.7% → 13.7%** (3 times the base rate) |

The naive join looks like an excellent model and in production it is a coin flip. The second is the most treacherous: it uses
the correct date and still leaks the future through the corrections. Only the bitemporal join delivers in production what it
promised in testing.

## Scale

A one-off historical load followed by 30 daily batches in full activity (days 300 to 329), compared with rebuilding everything.

| Customers | Events | Daily batch p50 | p95 | Full rebuild | Differences |
|---|---|---|---|---|---|
| 10,000 | 208,440 | 0.16 s | 0.27 s | 1.28 s | 0 |
| 50,000 | 1,051,865 | 0.26 s | 0.56 s | 4.96 s | 0 |
| 200,000 | 4,201,495 | 0.66 s | 0.93 s | 18.55 s | 0 |

## Limits

- **Synthetic data.** The world is built to contain these problems; the exact AUC drop depends on it. The lesson (validate
  with what was known) does not.
- **Per-key cost is quadratic in its events.** With tens of events per key it does not matter; with thousands (a daily counter
  over years) the log would need compaction or windowed recomputation.
- **A single process and one laptop** (Ryzen 9 9955HX), with another heavy workload using the CPU part of the time: the timings
  serve to compare the two paths, not as capacity figures.
- The population at each cutoff (live customers) comes from the simulated truth, the same for all three joins.

## How to reproduce

```bash
pip install -r requirements-dev.txt
pytest                                   # ~6 min; HYPOTHESIS_PROFILE=ci for the short version
python scripts/experimentos.py           # ~5 min
python scripts/mutaciones.py             # ~10 min
python scripts/informe.py
```

Details and a usage example: [step-by-step guide](docs/GUIA_PASO_A_PASO.md) (Spanish). Evidence:
[leakage](reports/fuga.json) · [scale](reports/escala.json) · [breakages](reports/mutaciones.json) ·
[environment](reports/entorno.json).

## License

Code under the [MIT](LICENSE) license. The data are synthetic.
