🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Daily ingestion of public APIs with Apache Airflow · Ecuador weather + World Bank

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/airflow-apis-postgres.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/airflow-apis-postgres.yml)

Orchestration with **Apache Airflow 3.3** on Docker Compose: three DAGs that bring the daily weather of **13 cities in
Ecuador** (Open-Meteo) and **10 World Bank indicators** for Ecuador and 7 countries in the region, and load them into Postgres
in layers: **raw (JSON as is) → staging (typed) → marts (ready for Power BI)**. A real backfill of **384 days** (Oct 1, 2025 →
Oct 19, 2026) and **26 years** (2000–2025), with quality checks that stop the DAG when the data are wrong.

| | |
|---|---|
| **Orchestrator** | Airflow 3.3.2 (official image), LocalExecutor, memory limited per service (≈ 5.3 GB in total) |
| **DAGs** | `ingesta_clima_ecuador` (daily) · `ingesta_banco_mundial` (yearly) · `construir_marts` (asset-driven) |
| **Backfill** | `catchup=True`: 384 daily + 26 yearly runs, **all green** |
| **Loaded** | 4,992 weather rows · 2,234 World Bank values · 7 mart tables |
| **Quality** | 9 checks per day, 16 per year and 7 reconciliation checks before publishing: **6,405 logged evaluations** |
| **Resilience** | Retries at 2 levels, a pool + rate limiter for the API quota, idempotent re-runs |
| **Tests** | 55 tests (DAG integrity, pure logic, SQL against a real Postgres) + CI on GitHub Actions |
| **Cloud** | How to take it to MWAA / Cloud Composer, in the [guide](docs/GUIA_PASO_A_PASO.md#llevarlo-a-la-nube-sin-desplegarlo) (Spanish; not deployed) · [estimated cost](#estimated-cloud-cost-not-deployed): MWAA ≈ 405 USD/month vs. ≈ 15–50 USD/month with Lambda |

![Green DAGs](reports/capturas/01_dags.png)

## Architecture

```mermaid
flowchart LR
    subgraph APIs["Public APIs (no key)"]
        OM["Open-Meteo<br/>ERA5 archive · forecast"]
        WB["World Bank<br/>api.worldbank.org/v2"]
    end
    subgraph AF["Airflow 3.3 · LocalExecutor"]
        direction TB
        C1["ingesta_clima_ecuador<br/>@daily · catchup"]
        B1["ingesta_banco_mundial<br/>@yearly · catchup"]
        M1["construir_marts<br/>schedule = weather asset | WB asset"]
        C1 -- "asset datos.staging.clima_diario" --> M1
        B1 -- "asset datos.staging.indicadores_bm" --> M1
    end
    OM -->|"pool api_open_meteo (1) · 10 s between calls"| C1
    WB -->|"sensor + 10 mapped tasks · pool (3)"| B1
    subgraph PG["Postgres 16 · database datos"]
        R[("raw<br/>JSON + sha256")] --> S[("staging<br/>typed, natural PK")] --> MT[("marts<br/>7 tables")]
        AU[("auditoria<br/>loads · checks")]
    end
    C1 & B1 --> R
    C1 & B1 -. "critical checks: fail the DAG" .-> AU
    M1 --> MT
    MT --> BI["Power BI / DBeaver<br/>localhost:5433"]
```

**Per DAG**

| DAG | One run = | Tasks | What it shows |
|---|---|---|---|
| `ingesta_clima_ecuador` | one day (`data_interval_start`, Ecuador time) | `extraer_a_raw` → `cargar_staging` → `controles_calidad` | backfill by date, idempotency, pool and quota limiter, archive/forecast choice |
| `ingesta_banco_mundial` | one year (2000–2025) | `esperar_api` (*reschedule* sensor) → `extraer_indicador` ×10 (**dynamic task mapping**) → `cargar_staging` → `controles_calidad` | sensors, controlled parallelism, API pagination |
| `construir_marts` | every time an asset event arrives | `publicar_marts` (write-audit-publish in one transaction) | data-driven dependencies between DAGs, reconciliation before publishing |

## Results (real run)

### Backfill

![Weather DAG backfill](reports/figures/backfill_clima.png)

| DAG | Runs | Final state | Rows loaded |
|---|---:|---|---:|
| `ingesta_clima_ecuador` | 384 (Oct 1, 2025 → Oct 19, 2026) | 384/384 green | 384 JSON responses in raw (4.3 MB) · 4,992 rows in staging |
| `ingesta_banco_mundial` | 26 (2000 → 2025) | 26/26 green | 260 responses (2,340 records) · 2,234 non-null values |
| `construir_marts` | 343 (triggered by assets) | 343/343 green (14 re-run after fixing a bug, see below) | 7 tables · 5,729 rows |

- **Pace:** 5.2 days per minute at steady state; 78 minutes of actual work in total. The ceiling is set by Open-Meteo's free
  quota, not by Airflow (see *Decisions*).
- **The machine shut down twice during the backfill.** On restart, the runs that were halfway (4 each time) exceeded their
  `dagrun_timeout` and were marked failed; a *Clear* re-ran them and, since each day is idempotent, they ended up the same as
  the rest.
- **Provisional data:** the last 5 days (Oct 15–19) came from the forecast API; the non-critical check `dato_provisional`
  flagged them (5 warnings, 65 rows) and they are replaced with the ERA5 archive when re-run.
- **API calls:** 384 downloads (one per day, 4,992 quota calls) despite the re-runs: re-running a day that already has the
  final data does not call the API (`descargas` stays at 1).

### Task duration

![Task duration](reports/figures/duracion_tareas.png)

| DAG · task | Instances | Median | p95 | With retry |
|---|---:|---:|---:|---:|
| `construir_marts` · `publicar_marts` | 336 | 4.5 s | 13.4 s | 2 |
| `ingesta_banco_mundial` · `cargar_staging` | 26 | 12.1 s | 14.6 s | 1 |
| `ingesta_banco_mundial` · `controles_calidad` | 26 | 11.0 s | 13.5 s | 1 |
| `ingesta_banco_mundial` · `esperar_api` | 26 | 10.4 s | 31.5 s | 1 |
| `ingesta_banco_mundial` · `extraer_indicador` | 260 | 11.5 s | 43.6 s | 40 |
| `ingesta_clima_ecuador` · `cargar_staging` | 384 | 3.6 s | 11.2 s | 1 |
| `ingesta_clima_ecuador` · `controles_calidad` | 384 | 4.0 s | 12.0 s | 1 |
| `ingesta_clima_ecuador` · `extraer_a_raw` | 384 | 10.0 s | 19.8 s | 17 |

`extraer_a_raw` takes ~10 s **on purpose** (the quota limiter). The retries of `extraer_indicador` and `extraer_a_raw` come from
the psycopg 3 bug at the start and from the shutdown pauses; all recovered on their own.

### Quality checks

| Layer | Checks | Evaluations | Critical failures |
|---|---|---:|---:|
| `staging.clima_diario` (per day) | 13 rows and 13 cities, no nulls, `min ≤ mean ≤ max`, physical range of temperature, rain and humidity, Guayaquil > Quito + 3 °C (catches swapped cities), warning if the data are provisional | 3,474 | 1 (the demonstration below) |
| `staging.indicadores_bm` (per year) | rows > 0, Ecuador present, only the requested countries and indicators, no duplicates, **range per indicator** (10), coverage warning | 432 | 0 |
| `marts` (before `COMMIT`) | row and total-rainfall reconciliation mart ↔ staging, pivot cells = staging values, no duplicates or orphans | 2,499 | 16 (design bug, fixed: see below) |

**Demonstration of a failing check.** Loja's maximum on Jan 15, 2026 was changed by hand to 80 °C and only that day's checks
were re-run: `temperatura_en_rango_fisico` failed, the task turned red **with no retries** and the callback wrote the
`ALERTA` line to the log ([log](reports/logs/control_calidad_fallido_2026-01-15.log)). Re-running the whole day rebuilt
staging from raw (without calling the API again) and it went back to green.

![Failed quality check](reports/capturas/06_control_fallido.png)

### Three real problems that appeared when running it

1. **Mart reconciliation failed during the backfill** (a difference of −13 rows, one day of 13 cities; 16 failures in total).
   Building in one task and validating in another failed: between the two, other runs kept writing to staging. **Fix:**
   *write-audit-publish* in a single `REPEATABLE READ` transaction (`bd.construir_marts(conn, validar=...)`): build and
   validate see the same snapshot, and if a check fails there is a `ROLLBACK` and the dashboard keeps seeing the data already
   published. There is a test for it ([failure log](reports/logs/construir_marts_conciliacion_fallida.log)).
2. **Each task took ~11 s, and almost all of it was startup.** The log showed 9 s between *Filling up the DagBag* and *Worker
   startup parse complete*. With `python -X importtime` it turned out that creating `Asset("postgres://...")` makes Airflow
   initialize the URI normalizers of **every** provider, which imports the S3 and GCS hooks. **Fix:** assets by name
   (`Asset(name="datos.staging.clima_diario")`): tasks dropped to 3–4 s and the backfill went from 2.8 to 5.2 days per minute.
3. **`PostgresHook.get_conn()` returned psycopg 3** with Airflow's Postgres provider, and `execute_values` (psycopg2) failed.
   The first tasks recovered on their own with retries after the fix: the connection is built with psycopg2 from the Airflow
   connection (`airflow_comun.conexion`).

### What the data say (marts)

![Temperature by region](reports/figures/temperatura_region.png)
![Monthly rainfall by city](reports/figures/lluvia_mensual_ciudad.png)

| City | Region | Mean temp. | Daily range | Rainfall (annualized) | Rainy days | Days ≥ 30 °C | Maximum (date) | Rainiest day |
|---|---|---:|---:|---:|---:|---:|---|---|
| Guayaquil | Coast | 26.7 °C | 8.0 °C | 1,618 mm | 42% | 322 | 35.5 °C (2025-12-26) | 59.3 mm (2026-03-21) |
| Manta | Coast | 26.0 °C | 6.0 °C | 652 mm | 35% | 178 | 33.5 °C (2026-04-10) | 25.4 mm (2026-02-23) |
| Esmeraldas | Coast | 25.7 °C | 6.2 °C | 2,128 mm | 75% | 121 | 31.7 °C (2025-12-11) | 42.9 mm (2026-09-27) |
| Machala | Coast | 25.4 °C | 4.9 °C | 1,387 mm | 52% | 48 | 32.4 °C (2026-04-11) | 121.8 mm (2026-06-09) |
| Nueva Loja | Amazon | 24.7 °C | 7.3 °C | 4,634 mm | 88% | 141 | 33.7 °C (2026-03-22) | 134.9 mm (2025-10-24) |
| Puerto Ayora | Galápagos | 23.9 °C | 4.3 °C | 1,272 mm | 73% | 11 | 30.8 °C (2026-04-11) | 50.1 mm (2026-04-15) |
| Santo Domingo | Coast | 23.4 °C | 6.5 °C | 3,221 mm | 90% | 13 | 31.1 °C (2026-10-03) | 120.1 mm (2026-10-19) |
| Puyo | Amazon | 20.9 °C | 9.2 °C | 3,475 mm | 94% | 5 | 30.3 °C (2026-09-21) | 67.8 mm (2026-05-21) |
| Ibarra | Highlands | 17.7 °C | 10.4 °C | 1,227 mm | 53% | 0 | 29.7 °C (2026-10-04) | 35.7 mm (2025-10-10) |
| Loja | Highlands | 16.2 °C | 8.5 °C | 1,341 mm | 69% | 0 | 26.3 °C (2026-06-10) | 35.7 mm (2025-11-15) |
| Ambato | Highlands | 14.1 °C | 9.5 °C | 1,689 mm | 77% | 0 | 24.8 °C (2026-04-01) | 34.1 mm (2025-11-03) |
| Cuenca | Highlands | 14.0 °C | 11.1 °C | 1,856 mm | 80% | 0 | 23.7 °C (2026-04-02) | 36.0 mm (2026-05-06) |
| Quito | Highlands | 13.2 °C | 9.6 °C | 2,424 mm | 67% | 0 | 23.5 °C (2026-09-01) | 69.0 mm (2026-04-16) |

`marts.resumen_ciudad`, 384 days per city (Oct 1, 2025 → 2026-10-19). The daily temperature range in the Highlands (8.5–11 °C)
is larger than on the Coast (4.9–8 °C) and in Galápagos (4.3 °C); Nueva Loja and Puyo (Amazon) exceed 3,400 mm a year, and
Manta is the driest city. Guayaquil goes from almost 0 mm in December to 402 mm in February: the Coast's rainy season shows up
without any filtering.

![GDP per capita](reports/figures/pib_ecuador_vs_region.png)

| Indicator | Year | Ecuador | Average of 7 peers | Latin America | Ecuador's rank |
|---|---:|---:|---:|---:|---:|
| Access to electricity | 2024 | 98.5% | 98.4% | 98.0% | 5 of 8 |
| CO2 (t per capita) | 2024 | 2.64 | 2.86 | 2.68 | 4 of 8 |
| Inflation | 2025 | 0.7% | 6.5% | 2.1% | 7 of 7 |
| Agriculture / GDP | 2025 | 9.7% | 5.8% | 6.8% | 2 of 6 |
| GDP growth | 2025 | 3.7% | 2.0% | 2.3% | 2 of 8 |
| GDP per capita (USD) | 2025 | 7,125 | 11,556 | 11,095 | 7 of 8 |
| Unemployment | 2025 | 3.3% | 5.9% | 5.5% | 6 of 8 |
| Population | 2025 | 18,289,896 | 73,007,821 | 666,592,570 | 7 of 8 |
| Urban population | 2025 | 63.4% | 83.7% | 81.5% | 8 of 8 |

Latest year with data per indicator (`marts.ecuador_vs_region`; rank 1 = highest value). Gini is left out: in the latest year
only Ecuador published it, and the mart shows exactly that instead of inventing an average.

**Mart tables** (`localhost:5433`, database `datos`):

| Table | Rows | Grain / use |
|---|---:|---|
| `marts.fct_clima_diario` | 4,992 | facts: date × city, with flags (rainy, heavy rain, hot) and water balance |
| `marts.dim_ciudad` | 13 | province, region, coordinates and altitude zone |
| `marts.clima_mensual_ciudad` | 169 | month × city: temperature, extremes, rainfall, rainy days, provisional days |
| `marts.clima_mensual_region` | 52 | month × region (each city weighs the same) |
| `marts.resumen_ciudad` | 13 | profile of each city with its extremes and dates |
| `marts.indicadores_pais_anual` | 234 | country × year in wide format (10 indicator columns) |
| `marts.ecuador_vs_region` | 256 | indicator × year: Ecuador, peer average, Latin America, rank, annual change |

## Technical decisions

| Decision | Why |
|---|---|
| **One day per run** with `CronDataIntervalTimetable("0 6 * * *", America/Guayaquil)` | In Airflow 3 the default schedule has no interval; made explicit, "one run = one day" is clear and every task uses `data_interval_start`, never "today" |
| raw stores the **full JSON** (+ URL, parameters, SHA-256, number of downloads) | Staging is rebuilt without calling the API again; an audit of what arrived and when |
| Staging = `DELETE` + `INSERT` of the partition in one transaction | Idempotent: re-running a date leaves exactly the same result (tested) |
| ERA5 archive for days older than 5 days, forecast API for recent ones | The archive is published with a delay; recent data are flagged `pronostico` and replaced on re-run |
| **Pool of 1 slot + 10 s between calls** (measured against the last download in raw) | Open-Meteo's free quota is 5,000 calls/hour and **each city counts as one**: 13 × 6/min × 60 = 4,680/h. 9 variables and not 10 for the same reason |
| Do not re-request days that have final data | A mass *Clear* consumes no quota (the `forzar_descarga` parameter forces it) |
| Retries at 2 levels | HTTP client: 429 (honors `Retry-After`), 5xx and timeouts with exponential backoff; a 400 fails immediately. Airflow: 3 exponential retries (30 s → 10 min). Quality checks: **0 retries** |
| `esperar_api` sensor in *reschedule* mode | It does not hold a slot while waiting (no *triggerer*, which is not needed here) |
| **Dynamic task mapping** per indicator | If one indicator fails, only that one is retried; each has its own log |
| **Assets** instead of `ExternalTaskSensor` | No coupled schedules or slots sitting idle; consecutive events are batched (≈ 343 rebuilds for 410 ingestion runs) |
| Checks in **plain SQL** (not Great Expectations or Soda) | ~30 rules on small tables in the same database. GX adds hundreds of MB that clash with Airflow's constraints; Soda needs separate configuration. Each rule is one line of SQL with a range, tested with pytest and logged in `auditoria.controles_calidad` for a quality dashboard; it translates 1:1 to Soda if the team grows |
| Logic in `include/ingesta` **without importing Airflow** | It can be tested in any Python; the DAGs only orchestrate and do no network calls or queries at parse time |
| LocalExecutor, no Celery/Redis/triggerer | One machine: less memory (≈ 5.3 GB cap) and fewer moving parts |
| `SimpleAuthManager` with no login | **Local only.** In the cloud, IAM replaces it |

## Structure

```
dags/                      3 DAGs (orchestration only)
include/ingesta/           package with no Airflow imports (except airflow_comun.py)
  config.py                  cities, variables, indicators and ranges
  apis.py                    HTTP clients with retries, archive/forecast choice, pagination
  transformar.py             JSON -> rows (checks city, day and variable order)
  calidad.py                 Control(name, sql, min, max, critical) + logging + enforcement
  bd.py                      idempotent raw/staging, write-audit-publish for marts, audit
  airflow_comun.py           assets, default arguments, alert callback, connection
sql/00_esquemas.sql        raw · staging · marts · auditoria
sql/marts/                 7 tables (dim_ciudad, fct_clima_diario, clima_mensual_ciudad/region, resumen_ciudad,
                           indicadores_pais_anual, ecuador_vs_region)
tests/                     55 tests + fixtures with real responses from both APIs
scripts/                   descargar_datos.py · exportar_resultados.py · capturas_ui.ps1
docker-compose.yml         postgres · airflow-init · apiserver · scheduler · dag-processor · pruebas
reports/                   resultados.json · figures/ · capturas/ · logs/ (readable samples)
docs/GUIA_PASO_A_PASO.md   how to run it, failure demonstration, cloud and interview questions
```

## How to reproduce

Step by step in [docs/GUIA_PASO_A_PASO.md](docs/GUIA_PASO_A_PASO.md) (Spanish).

```powershell
Copy-Item .env.example .env
docker compose up -d --build                     # http://localhost:8080
docker compose run --rm pruebas                  # 55 tests
docker compose exec airflow-scheduler airflow dags unpause construir_marts
docker compose exec airflow-scheduler airflow dags unpause ingesta_banco_mundial
docker compose exec airflow-scheduler airflow dags unpause ingesta_clima_ecuador     # backfill ≈ 1.3 h
python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python scripts\exportar_resultados.py
docker compose down
```

## Estimated cloud cost (not deployed)

An order-of-magnitude estimate for taking this project to the cloud; the detailed mapping is in the
[guide](docs/GUIA_PASO_A_PASO.md#llevarlo-a-la-nube-sin-desplegarlo) (Spanish). **Nothing was deployed**: these are
calculations with `us-east-1` list prices (no free tier) that should be confirmed in the
[AWS calculator](https://calculator.aws/) before deciding.

**Assumptions:** steady state of one weather run per day, one World Bank run per year and ~1 mart rebuild per day (≈ 5 MB of
data per year, a Postgres database under 1 GB); an MWAA `mw1.small` environment (up to 50 DAGs), running 24/7 (730 h/month);
RDS `db.t4g.micro` with 20 GB; one NAT Gateway, because the public APIs are on the Internet.

**Prices used (approx.):** MWAA `mw1.small` 0.49 USD/hour · RDS `db.t4g.micro` ≈ 0.016 USD/hour + 20 GB at 0.115 USD/GB-month ·
NAT Gateway 0.045 USD/hour + 0.045 USD/GB · S3, CloudWatch Logs and Secrets Manager: a few USD.

| Option | Orchestration | Database | Network and other | Approx. total |
|---|---:|---:|---:|---:|
| **A. MWAA `mw1.small` 24/7** (what replaces the `docker compose`) | ≈ 358 USD/month (730 h × 0.49) | ≈ 14 USD/month (RDS + disk) | ≈ 33 USD of NAT + ≈ 2 USD of S3, logs and secrets | **≈ 405 USD/month** |
| **B. EventBridge Scheduler + Lambda** (one function per DAG, same `include/ingesta` logic) | < 1 USD/month (≈ 35 invocations a month of < 1 min) | ≈ 14 USD/month (RDS) | 0–33 USD of NAT (only if the function sits inside the database's VPC) + ≈ 1 USD | **≈ 15–50 USD/month** |
| **C. GCP: Cloud Scheduler + Cloud Run jobs + Cloud SQL `db-f1-micro`** | ≈ 0 USD (free tier) | ≈ 10–15 USD/month | ≈ 1 USD | **≈ 10–15 USD/month** |

Notes for deciding:

- **The volume does not justify managed Airflow:** MWAA charges for keeping the environment running (≈ 358 USD/month), not for
  the 5 MB a year it processes; Cloud Composer 3 *small* lands in a similar range. With this load, 90% of option A's cost is the
  environment.
- **What B and C give up:** the backfill UI, per-task retries, *assets* and run history. If the team needs those, A is
  justified; if only three tasks a day need to run, it is not.
- **The initial backfill** (384 days of weather + 26 years of World Bank data, ≈ 1.3 h) costs the same as any other stretch of
  the chosen option: in A it is ≈ 0.6 USD of MWAA for that hour and a half.
- **Not included:** additional MWAA workers (≈ 0.055 USD/hour each if the environment scales), RDS Multi-AZ, egress to the
  Internet or Power BI.

## Data sources and license

| Source | What is used | License |
|---|---|---|
| [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api) (Copernicus/ECMWF ERA5 reanalysis) and [Forecast API](https://open-meteo.com/en/docs) | 9 daily variables, 13 cities | [CC BY 4.0](https://open-meteo.com/en/license), free non-commercial use (≤ 10,000 calls/day) |
| [World Bank Indicators API v2](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392) | 10 WDI indicators, 9 countries/aggregates, 2000–2025 | [CC BY 4.0](https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets) |

`scripts/descargar_datos.py` downloads the same data to `data/raw/` without Airflow (one month per request to save quota).

**License.** The **code** in this repository is MIT ([LICENSE](LICENSE)). The **data** are not: they keep the license of their
source, cited in the table above (CC BY 4.0 in both cases).
