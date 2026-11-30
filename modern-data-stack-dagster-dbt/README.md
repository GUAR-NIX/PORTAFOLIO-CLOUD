🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# 🌦️ Local modern data stack: Dagster + dbt + DuckDB + MinIO on NOAA GHCN-Daily

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/modern-data-stack-dagster-dbt.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/modern-data-stack-dagster-dbt.yml)
![Dagster](https://img.shields.io/badge/Dagster-1.13.24-4F43DD)
![dbt](https://img.shields.io/badge/dbt--core-1.11.13-FF694B)
![DuckDB](https://img.shields.io/badge/DuckDB-1.5.6-FFF000)
![MinIO](https://img.shields.io/badge/MinIO-local%20S3-C72E49)
![Terraform](https://img.shields.io/badge/Terraform-GCP%20(no%20apply)-7B42BC)
![Tests](https://img.shields.io/badge/pytest-16%20passing-brightgreen)
![dbt tests](https://img.shields.io/badge/dbt%20tests-37%20pass%20%C2%B7%202%20warn-brightgreen)

An **asset-oriented** pipeline that ingests **177.5 million daily observations** from ~45,000 weather stations worldwide (NOAA
GHCN-Daily, years **2022–2026**, 6.4 GB of CSV), stores them in an S3-style lake (MinIO, Parquet) and transforms them with
**dbt** in a **DuckDB** warehouse to publish monthly climate indicators per station and per country, anomalies against a
normal and extremes, with **45 quality checks** and end-to-end lineage. It includes reference Terraform for GCP (`fmt` and
`validate` only).

**Business problem.** A weather service needs a maintainable pipeline that, every day, brings in new data from thousands of
stations, discards the values that fail NOAA's checks and publishes reliable per-country indicators: with tests that stop
publication if something is wrong, lineage to know where every number comes from, and the ability to reprocess any year
without touching the others.

| | |
|---|---|
| **Orchestration** | Dagster 1.13 (webserver + daemon) on Docker Compose · 4 Python assets + 10 dbt models as assets (dagster-dbt) |
| **Real backfill** | 5 yearly partitions (2022–2026), **5/5 green**, 6.1 min of runs in total (74 s per year on average) |
| **Storage** | CSV 6,388 MB → `.csv.gz` 813 MB → **Parquet 171 MB** in MinIO (37× smaller than the CSV) |
| **Transformation** | dbt build: **10 models + 37 tests green and 2 warnings** in 150 s over 94 M rows |
| **Quality** | 5 blocking asset checks per year + 39 dbt tests + 1 business check + source *freshness* |
| **Tests** | 16 pytest (resumable download, conversion, checks, Dagster with no network) + dbt build on a sample in CI |
| **Cloud** | `terraform/gcp`: GCS + BigQuery + Cloud Run job + Cloud Scheduler · `fmt` and `validate` OK, never `apply` |
| **Memory** | ≤ 7.5 GB in total (MinIO 1 GB, webserver 1.5 GB, daemon 5 GB); measured daemon peak: 3.5 GB |

![Green asset lineage](reports/capturas/01_linaje_activos.png)

## Architecture

```mermaid
flowchart LR
    subgraph NOAA["AWS Open Data (anonymous HTTPS)"]
        Y["csv.gz/by_year/YYYY.csv.gz<br/>~170 MB per year"]
        M["ghcnd-stations.txt<br/>ghcnd-countries.txt"]
    end
    subgraph DG["Dagster 1.13 · QueuedRunCoordinator (1 run at a time)"]
        direction TB
        A1["ghcn/ghcn_csv_anual<br/>partition = year · resumable download"]
        A2["ghcn/ghcn_crudo_parquet<br/>DuckDB: CSV → zstd Parquet<br/>5 blocking asset checks"]
        A3["ghcn/ghcn_estaciones · ghcn/ghcn_paises<br/>fixed width → Parquet"]
        D["modelos_dbt (dagster-dbt)<br/>10 assets + 39 checks (dbt tests)"]
        A1 --> A2 --> D
        A3 --> D
    end
    Y --> A1
    M --> A3
    subgraph S3["MinIO (local S3)"]
        P[("s3://ghcn/crudo/<br/>ghcn_diario/anio=YYYY/*.parquet<br/>metadatos/*.parquet")]
    end
    A2 & A3 --> P
    subgraph DW["DuckDB · clima.duckdb"]
        ST["staging (views)<br/>types and units"] --> IN["intermediate<br/>pivot + QFLAG · monthly · normal"] --> MA["marts<br/>station · country · extremes"]
    end
    P -->|"read_parquet + httpfs"| ST
    D --> DW
    MA --> R["scripts/analizar.py<br/>figures and queries"]
```

**Lineage in dbt docs** (`dbt docs generate`):

![Lineage in dbt docs](reports/capturas/08_dbt_docs_linaje.png)

## Results (real run, Oct 25, 2026)

### Backfill per year (Dagster partition)

| Year | Raw rows | Stations | CSV (MB) | .csv.gz (MB) | Parquet (MB) | Download (s) | CSV → Parquet + checks (s) | Full run (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | 38,181,174 | 43,836 | 1,372.3 | 175.6 | 37.0 | 23.8 | 30.9 | 76.3 |
| 2023 | 38,293,556 | 44,415 | 1,376.3 | 176.0 | 36.7 | 23.3 | 44.6 | 88.6 |
| 2024 | 38,470,116 | 44,882 | 1,383.4 | 176.5 | 37.0 | 14.2 | 31.9 | 67.0 |
| 2025 | 36,371,852 | 44,531 | 1,310.9 | 166.0 | 34.8 | 28.0 | 37.8 | 79.4 |
| 2026 (to Oct 22) | 26,178,186 | 39,717 | 944.9 | 118.5 | 25.1 | 18.3 | 20.8 | 57.3 |
| **Total** | **177,494,884** | | **6,387.8** | **812.6** | **170.6** | | | **368.6** |

![Time per year](reports/figures/06_tiempo_por_anio.png) ![Raw vs. Parquet](reports/figures/05_crudo_vs_parquet.png)

- **Parquet sorted by element and station** takes 4.8× less space than the original `.csv.gz` and 37× less than the CSV:
  consecutive values from the same station are similar and zstd compresses them very well.
- **Same query, same engine** (mean TMAX per month of 2025 in DuckDB): **12.54 s** on the `.csv.gz` vs. **0.14 s** on the
  Parquet in MinIO, because only 4 columns and the TMAX row groups are read.
- The "full run" includes the Dagster process startup and measuring the uncompressed size (~5 s). The per-step times for 2025
  are those of its re-materialization after the failure demonstration (below).
- The current year (2026) goes up to **Oct 22, 2026**: dbt's *freshness* accepts it (95 h old; it warns at 5 days and fails at
  15).

### Rows per layer

| Layer | Object | Rows |
|---|---|---:|
| Raw (MinIO) | `ghcn/ghcn_crudo_parquet` (every element) | 177,494,884 |
| Staging | `stg_ghcn__observaciones` (TMAX, TMIN, PRCP in °C and mm) | 94,363,937 |
| Intermediate | `int_observaciones_diarias` (station-day pivot, without QFLAG values) | 57,941,103 |
| Intermediate | `int_clima_mensual_estacion` · `int_normal_mensual_estacion` | 2,239,194 · 136,689 |
| Intermediate | `int_estaciones` (catalog + country) | 133,039 |
| Marts | `mart_clima_mensual_estacion` | 2,239,194 |
| Marts | `mart_clima_mensual_pais` | 9,713 |
| Marts | `mart_extremos_pais_anual` | 889 |

The quality filter discarded **109,833 values** with a QFLAG (they failed one of NOAA's checks). The DuckDB warehouse takes
2,013 MB (in a Docker volume, not in Git).

### Quality: what is tested and what happened

| Where | Checks | Result |
|---|---|---|
| `ghcn_crudo_parquet` asset checks (per year, **blocking**) | ≥ 1 M rows · dates within the year · no nulls in keys · TMAX/TMIN/PRCP present · valid TMAX/TMIN between −90 and 60 °C | 25/25 in the backfill; 1 induced failure (below) |
| dbt tests (39) | `not_null`, `unique`, `accepted_values` (elements, QFLAG, months), `relationships`, physical range (custom), composite key (custom), TMAX ≥ TMIN (`warn`), country mart ↔ station reconciliation | **37 pass · 2 warn · 0 error** |
| Business check in Dagster | `mart_pais_plausible`: ≥ 100 countries and no country-month anomaly > 15 °C | pass |
| `dbt source freshness` | latest data ≤ 5 days (warn) / 15 days (error) | pass (95 h) |

**The 2 warnings are a real finding.** In the first run, the `relationships` test between observations and catalog **failed
with 648 rows**: two US stations (`USW00000462`, `USW00054760`) report since Oct 12, 2025, but NOAA has not yet added them to
`ghcnd-stations.txt`. It is not a pipeline error but a lag in the source, so the test is `warn` if there are orphans and
`error` if they exceed 1,000 rows; the marts use a `left join` and keep those data with an empty name.

![Mart checks](reports/capturas/04_checks_mart.png)

### An asset check that fails (demonstration)

The 2025 partition was materialized with `simular_datos_malos: true` (it sets 999.9 °C on ~2% of TMAX values). The
`temperatura_en_rango_fisico` check found **82,909 out-of-range rows**, the run turned red with
`DagsterAssetCheckFailedError` and, because the check is blocking, nothing downstream was recomputed with those data
([log](reports/logs/asset_check_fallido_2025.log), [metrics](reports/ingesta/crudo_2025_datos_malos.json)). Re-materializing
the partition without that config brought it back to green (0 out-of-range rows): the check's chart shows the spike and the
recovery.

![Failed run](reports/capturas/07_corrida_fallida.png)
![Check failure and recovery](reports/capturas/06_check_falla_y_recuperacion.png)

### Business queries

**2025 anomaly by country** (39 countries with ≥ 10 months with an anomaly and ≥ 3 stations per month; normal = 2022-2024
average for each station and month). Median across countries: **−0.01 °C**. Warmest: Iceland (+1.25 °C), Kyrgyzstan (+1.17),
Greenland (+1.03), Finland (+0.90), Sweden (+0.87); coldest: South Africa (−0.85), Austria (−0.82), Armenia (−0.74), Germany
(−0.64), Thailand (−0.60).

![Anomaly by country](reports/figures/01_anomalia_pais.png)

**Monthly series.** The warmest month relative to the normal was **March 2026: +2.42 °C averaging stations**, but only
+0.18 °C averaging countries: the US contributes ~6,800 of the ~9,900 stations with an anomaly and dominates the first
average. That is why the country mart averages stations *within* each country.

![Monthly anomaly](reports/figures/02_anomalia_mensual_global.png)

**2025 extremes** (values with an empty QFLAG): a maximum of **51.6 °C in Abadan (Iran, Jul 17)**, 51.1 °C in Death Valley
(US, Jul 14) and 50.5 °C in Shahbaz (Pakistan, Jun 13); a minimum of **−80.2 °C at Vostok (Antarctica, Jul 9)** and
−58.7 °C in Tegjultja (Russia, Jan 1). Full table in [extremos_pais_2025.csv](reports/extremos_pais_2025.csv).

![Extremes](reports/figures/03_extremos_tmax.png)

### Naive baseline

A comparison with the simplest approach: subtract the mean of **all** stations that reported in 2022-2024 from that of 2025,
without pairing stations. In 14 countries with ≥ 20 stations, the difference from the mart's anomaly has a median of
**0.09 °C** and a maximum of **0.70 °C (China)**: with the naive approach China looks 0.70 °C warmer; with the mart's it is at
0.00 °C. The difference comes from stations entering and leaving the network, not from the climate
([linea_base_ingenua.csv](reports/linea_base_ingenua.csv)).

![Baseline](reports/figures/04_linea_base_ingenua.png)

### Ecuador in GHCN: a limitation of the source

| Year | Stations | Station-days with TMAX | With TMIN | With PRCP |
|---|---:|---:|---:|---:|
| 2022 | 10 | 1,172 | 1,019 | 774 |
| 2023 | 9 | 1,192 | 1,088 | 871 |
| 2024 | 9 | 621 | 619 | 458 |
| 2025 | 9 | 274 | 263 | 164 |
| 2026 | 7 | 1 | 1 | 516 |

No Ecuadorian station completes a month with 20 days of TMAX and TMIN, so Ecuador **has no anomalies** in the mart. A service
that wanted to publish Ecuador would need to add INAMHI's network as another source
([cobertura_ecuador.csv](reports/cobertura_ecuador.csv)).

### Dagster screenshots

| Partitions per year | Backfill and runs |
|---|---|
| ![Partitions](reports/capturas/02_particiones_anio.png) | ![Runs](reports/capturas/05_corridas.png) |

## Technical decisions

- **Dagster (assets) instead of Airflow (tasks):** the product is tables; Dagster models them as assets with native
  partitions, checks and lineage, and `dagster-dbt` turns every model into an asset and every test into a check. (The sibling
  project `airflow-apis-postgres` shows Airflow.)
- **Partition by year:** it matches the file NOAA publishes; closed years are not touched and the current year is refreshed
  with the `ingesta_diaria_anio_en_curso` schedule (6:00, stopped by default) followed by `transformaciones_diarias` (7:00).
- **DuckDB to convert and as the warehouse:** it reads `.csv.gz` and writes Parquet straight to MinIO (`httpfs`) with bounded
  memory (2.5 GB when converting, 3 GB in dbt) and spilling to disk; Spark is not needed for 177 M rows.
- **Staging as views over MinIO:** the raw layer is not duplicated; Parquet sorted by element lets the filter
  `elemento in ('TMAX','TMIN','PRCP')` skip row groups.
- **One run at a time:** DuckDB has a single writer and the PC shares RAM with other projects.
- **Blocking checks at ingestion:** a corrupt year never reaches dbt. dbt adds the model tests and a reconciliation between
  marts.
- **Anomaly per station:** it removes the network composition bias (see the baseline). The current month does not count as
  complete even with 20 days, because comparing it with the whole month's normal biases it.
- **MinIO built from source** (`docker/minio`): since late 2025 MinIO no longer publishes images on Docker Hub.

## Limitations

- The **normal covers 3 years (2022-2024)**, not the WMO's 30 years; it serves to compare 2025-2026 out of sample, not to talk
  about climate change. Extending it means changing `ANIOS` and the `anio_normal_*` variables.
- The country indicator is the **simple average of stations**, not area-weighted: in countries with dense networks in one
  region (US, Canada, Australia) that region weighs more.
- Only TMAX, TMIN and PRCP; mean temperature is (TMAX + TMIN) / 2, not TAVG.
- Values without a QFLAG may have errors NOAA did not detect; range tests only catch the impossible ones.
- The Dagster instance storage is SQLite (fine for a PC; in production, Postgres).

## How to reproduce

Requirement: Docker Desktop. Details and interview questions in the [step-by-step guide](docs/GUIA_PASO_A_PASO.md) (Spanish).

```powershell
docker compose build
docker compose up -d                                            # http://localhost:3000 (Dagster) · :9001 (MinIO)
docker compose exec dagster-daemon dagster job backfill -w workspace.yaml -j ingesta_anual --partitions 2022,2023,2024,2025,2026 --noprompt
docker compose exec dagster-daemon dagster job launch -w workspace.yaml -j transformaciones_dbt
docker compose exec dagster-daemon sh -c "cd dbt_clima && dbt source freshness --profiles-dir . && dbt docs generate --profiles-dir ."
docker compose exec dagster-daemon python scripts/analizar.py   # reports/*.json|csv + reports/figures
docker compose down
```

Tests as in CI (no MinIO or internet, on `data/muestra`: 118,047 rows from 36 stations, 205 KB):

```powershell
docker compose run --rm --no-deps -e DBT_TARGET=ci -e UBICACION_CRUDO=/opt/proyecto/data/muestra dagster-webserver sh -c "cd dbt_clima && dbt build --profiles-dir . && cd .. && ruff check src tests scripts descargar_datos.py && pytest -rs"
```

Local result: dbt build on the sample **49/49 PASS**, ruff with no errors and **16 pytest pass**
([log](reports/logs/ci_local.log)). Terraform: [fmt and validate](reports/logs/terraform_validate.log).

## Structure

```
modern-data-stack-dagster-dbt/
├── docker-compose.yml · docker/ (Dockerfile, dagster.yaml, minio/) · workspace.yaml
├── LICENSE
├── src/clima_mds/          Dagster assets, resumable download, DuckDB/MinIO, quality checks
├── dbt_clima/              dbt project (staging, intermediate, marts, custom tests, dev/ci profiles)
├── scripts/                analizar.py, crear_muestra.py, capturas_ui.ps1
├── data/raw/               NOAA csv.gz (not in Git) · data/muestra/ (Parquet for CI)
├── reports/                metricas.json, consultas_negocio.json, ingesta/, dbt/, figures/, capturas/, logs/
├── terraform/gcp/          GCP reference (not applied)
├── tests/                  pytest
└── (CI: ../.github/workflows/modern-data-stack-dagster-dbt.yml)
```

## Estimated cloud cost (GCP, not deployed)

An order-of-magnitude estimate for the `terraform/gcp` design (GCS + BigQuery + Cloud Run job + Cloud Scheduler). **Nothing
was deployed**: these are calculations with `us-central1` list prices that should be confirmed in the
[Google Cloud calculator](https://cloud.google.com/products/calculator) before deciding.

**Assumptions** (taken from the measured runs): the Cloud Run job has 2 vCPU and 8 GiB (as in the Terraform) and processes
the current year every day: download + conversion to Parquet + dbt ≈ 3.5 min measured (57 s of 2026 ingestion + 150 s of
`dbt build`), rounded up to **10 min** per run to include startup. The lake takes ~1 GB (171 MB of Parquet + metadata +
margin) and the marts ~0.2 GB. Business queries: a few dozen a month.

**Prices used (approx.):** Cloud Run (job) 0.000024 USD per vCPU-second and 0.0000025 USD per GiB-second (≈ 0.245 USD per hour
of 2 vCPU + 8 GiB) · GCS Standard 0.020 USD/GB-month · BigQuery 0.02 USD/GB-month of storage (10 GB free) and 6.25 USD/TB
queried (1 TB/month free) · Cloud Scheduler 3 free jobs · Artifact Registry 0.10 USD/GB-month (0.5 GB free) · `e2-standard-2`
VM ≈ 49 USD/month.

| Scenario | Compute | Storage and queries | Approx. total |
|---|---:|---:|---:|
| **A. One full load** (2022–2026 backfill + dbt, ≈ 520 s in the job) | ≈ 0.04 USD | < 0.05 USD | **< 0.1 USD** |
| **B. Daily operation without a permanent orchestrator** (Cloud Scheduler → Cloud Run job, 30 runs of 10 min) | ≈ 1.2 USD/month | GCS ≈ 0.02 · BigQuery within the free tier · image ≈ 0.1 | **≈ 1.5 USD/month** |
| **C. Dagster running 24/7** (webserver + daemon on an `e2-standard-2` VM with a 30 GB disk) | ≈ 49 USD/month + ≈ 1.2 USD of disk | same as B | **≈ 50 USD/month** (≈ 60 with a small Cloud SQL instance for Dagster's storage) |

Notes for deciding:

- **What costs money is keeping Dagster always on, not the data**: 177 M rows fit in 171 MB of Parquet and the daily work
  takes minutes. That is why the Terraform triggers a job with Cloud Scheduler instead of running a VM.
- **Staying with the job and no Dagster loses lineage, partitions and checks in the UI**; it is a cost trade-off (B vs. C),
  not a design change.
- **Running dbt on BigQuery instead of DuckDB** would move the cost to scanning: an assumption of about 20 GB per full rebuild of
  the 10 models ≈ 0.12 USD per run, that is < 4 USD/month with a daily rebuild (covered today by the free 1 TB a month, but
  beyond it you pay per TB).
- **Not included:** network egress to the Internet (the download from AWS Open Data comes in free), Cloud Logging above the
  free tier, or the time of whoever operates it.

## Data source and license

- **NOAA Global Historical Climatology Network – Daily (GHCN-Daily)**, version 3, published in the
  [Registry of Open Data on AWS](https://registry.opendata.aws/noaa-ghcn/) (`s3://noaa-ghcn-pds`, anonymous access over
  HTTPS). Files: `csv.gz/by_year/2022…2026.csv.gz`, `ghcnd-stations.txt`, `ghcnd-countries.txt`.
- Citation: Menne, M. J. et al. (2012), *Global Historical Climatology Network – Daily (GHCN-Daily), Version 3*. NOAA National
  Centers for Environmental Information. doi:10.7289/V5D21VHZ.
- License: US Government data, in the public domain with no usage restrictions (NOAA open data policy).
- Downloaded on **Oct 25, 2026** (2026 contains data up to Oct 22, 2026).

**License.** The **code** in this repository is MIT ([LICENSE](LICENSE)). The **data** are not: they keep the license of their
source, cited above (NOAA data, public domain).
