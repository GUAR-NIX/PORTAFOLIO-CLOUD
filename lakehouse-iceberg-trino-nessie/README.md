🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# 🧊 Local lakehouse with Apache Iceberg + Trino + Nessie on Wikipedia pageviews

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/lakehouse-iceberg-trino-nessie.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/lakehouse-iceberg-trino-nessie.yml)
![Iceberg](https://img.shields.io/badge/Apache%20Iceberg-v2-3A7BD5)
![Trino](https://img.shields.io/badge/Trino-483-DD00A1)
![Nessie](https://img.shields.io/badge/Nessie-0.108.8-2E9E9E)
![PyIceberg](https://img.shields.io/badge/PyIceberg-0.12.0-3776AB)
![MinIO](https://img.shields.io/badge/MinIO-local%20S3-C72E49)
![Terraform](https://img.shields.io/badge/Terraform-AWS%20(no%20apply)-7B42BC)
![Tests](https://img.shields.io/badge/pytest-32%20%2B%201%20integration-brightgreen)

A complete lakehouse on Docker Compose: **MinIO** as S3, **Nessie** as an Iceberg REST catalog with git-like branches,
**Trino** as the SQL engine and a **Python loader (PyIceberg)**. It ingests **96 hourly dumps** of Wikipedia pageviews (July 18
to 21, 2026, around the **World Cup final**), filters them to Spanish and English Wikipedia and organizes them in layers
raw → clean → aggregates. On top of that it demonstrates with evidence what makes Iceberg special: time travel, schema and
partition evolution, compaction, and **write-audit-publish with Nessie branches** (a day is loaded into `dev`, audited, and
only merged into `main` if it passes the checks).

**Business problem.** A content team wants to know, hour by hour, which articles are trending in each language and to detect
spikes of interest as soon as they happen. It needs an open store (not tied to one engine), cheap to query, where a badly
loaded day **never** reaches the dashboards and where the data can be rolled back to how they were yesterday.

## Results (real run, Oct 27, 2026)

| | |
|---|---|
| **Data** | 96 hourly files, **5,247 MB** downloaded (594.8 M lines from every wiki) → **30.7 M es/en rows** with ≥ 5 views per hour, **262 MB** after filtering (20× less), keeping **69.3%** of es/en views |
| **Layers** | raw **30,677,014** rows · clean **30,432,442** rows (614.3 M views) · 6 aggregate tables |
| **Time travel** | Nessie tag on the Jul 18 11 p.m. commit: **7,618,728** rows, vs. **15,263,513** on `main` at that moment |
| **Schema** | `ADD COLUMN lote` in **0.12 s**: 96 files and 161.0 MB **identical** before and after (no file rewritten) |
| **Partitions** | from daily to hourly without rewriting: spec 0 (96 files, daily) and spec 1 (48 files, hourly) coexist; the 2 old queries give **exactly** the same result |
| **Compaction** | raw: **72 → 3 files** (4.25 → 73 MB average) in 21.8 s; MinIO 306 MB → 525 MB after `optimize` → **219 MB** after `nessie-gc` |
| **Branches (WAP)** | day with defects: **3 of 7 checks fail** and `main` does not change · correct day: **7/7**, merge in **0.07 s** and `main` receives 7,603,553 rows |
| **Pruning** | one hour in Spanish: **0.28 MB and 75 ms** with pruning vs. **323.7 MB and 850 ms** without (median of 5) |
| **Tests** | 32 pytest with no containers (cleaning, checks, download, Nessie client) + 1 integration test (branch → merge → Trino) · ruff · Terraform `fmt`/`validate` |
| **Memory** | limits: Trino 3 GB, MinIO 1 GB, Nessie 1 GB, loader 2 GB (max 7 GB); measured at the end: Trino 1.8 GB, MinIO 0.7 GB, Nessie 0.5 GB |
| **Cloud** | `terraform/aws`: S3 + Glue Data Catalog (Iceberg) + Athena · never `apply` · **~7 USD/month** with 1 year of data (assumptions below) |

> **Wikimedia regenerated these dumps after this run.** The July 2026 files were republished between Oct 31 and Nov 1, 2026
> (`Last-Modified` header) and are smaller. A run on Nov 8, 2026 read 4,341 MB and 496.0 M lines (vs. 5,247 MB and 594.8 M)
> and stored 30.3 M rows (vs. 30.7 M). The conclusions do not change: the same top 3 on the day of the final, 19 or 20 of every
> 20 articles match in each ranking and every demonstration gives the same result. When reproducing the project, the exact
> figures in this table may differ by a few percentage points.

![Views per hour](reports/figures/01_vistas_por_hora.png)

## Architecture

```mermaid
flowchart LR
    subgraph WM["dumps.wikimedia.org (CC0)"]
        D["pageviews-YYYYMMDD-HH0000.gz<br/>~55 MB per hour"]
    end
    subgraph C["loader (Python 3.12 · PyIceberg 0.12)"]
        B["descarga.py<br/>1 connection, pauses, sha256<br/>es/en and ≥ 5 views filter"]
        L["limpieza.py<br/>types · %XX · no special pages<br/>deduplicated"]
        Q["controles.py<br/>7 quality checks"]
    end
    D -->|streaming| B -->|"data/pageviews<br/>~2.7 MB per hour"| L
    subgraph N["Nessie 0.108 (Iceberg REST + RocksDB)"]
        M(["main"])
        V(["dev"])
        T(["tag historia"])
        V -->|"merge only if it passes"| M
    end
    subgraph S3["MinIO · s3://lakehouse/warehouse"]
        CR[("pageviews_crudo<br/>day(hora)")]
        LI[("pageviews_limpio<br/>idioma + day → hour")]
        AG[("agg_* (6 tables)")]
    end
    L -->|"append per hour"| N
    N -. metadata .- S3
    TR["Trino 483<br/>catalogs iceberg · iceberg_dev · iceberg_historia"] --> N
    TR --> S3
    Q -->|"metrics via Trino"| TR
    GC["nessie-gc"] -.->|"deletes files no live commit uses"| S3
```

| Layer | Table | Partition | Rows | Contents |
|---|---|---|---:|---|
| Raw | `wiki.pageviews_crudo` | `day(hora)` | 30,677,014 | lines as they arrive (text), with file and line number |
| Clean | `wiki.pageviews_limpio` | `idioma` + `day(hora)` → `hour(hora)` | 30,432,442 | typed, normalized title, no special pages, deduplicated, platform |
| Aggregates | `agg_vistas_hora` | `idioma` | 384 | views per hour, language and platform |
| | `agg_candidatos` · `agg_articulo_hora` | — · `idioma` + `day` | 67,467 · 5,163,393 | exact hourly series of articles with any hour ≥ 50 views |
| | `agg_top_hora` · `agg_top_dia` | — | 1,920 · 400 | top 10 per hour and language · top 50 per day and language |
| | `agg_picos` | — | 280 | hour with ≥ 5,000 views and ≥ 5× the average of the previous 24 h |

**Raw → clean reconciliation** (`reports/carga/`): of 30,677,014 lines, 243,899 pages that are not articles are discarded
(`Special:`, `User:`, main pages…; 45.8 M views), plus 384 `-` titles, and 289 rows that were the same article with two
spellings (`Caf%C3%A9` and `Café`) are merged: 30,677,014 − 243,899 − 384 − 289 = **30,432,442**.

![main commits in Nessie](reports/capturas/01_nessie_commits_main.png)

## What makes Iceberg special, with evidence (`reports/iceberg/`)

### 1. Time travel: by Nessie commit, not by snapshot

**Finding.** With Nessie as the REST catalog, each table's metadata keeps **only the current snapshot**
(`snapshots_en_tabla_main = 1` after ~100 commits); the history lives in Nessie's commits. That is why
`FOR VERSION AS OF <Jul 18 snapshot>` fails with `Iceberg snapshot ID does not exists`, and time travel is done by pointing to
a commit:

1. Walk the history of `main` and find the commit in which `pageviews_limpio` ended at hour `2026-07-18T23:00` (the snapshot's
   `lakehouse.hora` property).
2. Move the `historia` tag to that commit; Trino has a fixed catalog `iceberg_historia` pointing to it.

| Query | Rows | Views | Up to |
|---|---:|---:|---|
| `iceberg.wiki.pageviews_limpio` (main, at that moment) | 15,263,513 | 316,670,305 | Jul 19 11 p.m. |
| `iceberg_historia.wiki.pageviews_limpio` (tag) | **7,618,728** | **146,328,747** | **Jul 18 11 p.m.** |

The Spanish top 5 also changes: at the close of Jul 18 *La Odisea (película de 2026)* was leading; with the day of the final,
*Lamine Yamal*. The tag also protects those files from the garbage collector (see 4).

### 2. Schema evolution without rewriting

`ALTER TABLE iceberg.wiki.pageviews_limpio ADD COLUMN lote varchar` took **0.12 s**. Before and after: **96 files, 161,015,545
bytes**, same paths. The 15,263,513 old rows read `lote = NULL`; the loader detects the column and fills it from the next load
on (batch traceability). The `historia` tag still shows the old schema.

### 3. Partition evolution: from daily to hourly

`ALTER TABLE ... SET PROPERTIES partitioning = ARRAY['idioma', 'hour(hora)']` before loading Jul 20:

| spec_id | Partition | Files | Rows | MB |
|---:|---|---:|---:|---:|
| 0 | `idioma`, `day(hora)` (Jul 18 and 19) | 96 | 15,263,513 | 161.0 |
| 1 | `idioma`, `hour(hora)` (Jul 20) | 48 | 7,565,376 | 80.1 |

The queries saved before the change (views per day and language; English top 5 during the final) return **exactly** the same
afterwards. Trino plans each spec separately. A single hour reads **3.77 MB** in the daily part and **3.76 MB** in the hourly
one: since each loader append writes one file per hour, **each file's min and max values** already pruned by hour inside the
daily partition. The hourly partition is what guarantees that pruning when files are compacted or loaded in large batches.

### 4. Small-file compaction + cleanup of old files

On `pageviews_crudo` (Jul 18–20, one file per hour):

| Stage | Table files | Average MB | Data objects in MinIO | MB in MinIO | Metadata objects |
|---|---:|---:|---:|---:|---:|
| Before | 72 | 4.25 | 72 | 306.4 | 217 |
| `ALTER TABLE ... EXECUTE optimize(file_size_threshold => '128MB')` (21.8 s) | **3** | 73.0 | 75 | 525.4 | 292 |
| `nessie-gc` (cutoff = now, 434 files deleted in ~3 s) | 3 | 73.0 | **3** | **219.1** | 75 |

Rows (23,014,078) and views (522,589,734) identical in all three stages. The compacted files take 29% less space than the small
ones: Parquet compresses better with larger row groups.

**Why `nessie-gc` and not `expire_snapshots`.** Trino replied `Cannot expire snapshots: GC is disabled (deleting files may
corrupt other tables)`: Nessie creates tables with `gc.enabled=false`, because a file `main` no longer uses may still be used
by another branch or tag. The correct equivalent is `nessie-gc`: it walks **every** reference, marks what is live and deletes
the rest (`reports/logs/nessie_gc.log`). For the same reason Trino's `remove_orphan_files` is not used: it only sees the
catalog's branch.

![Compaction](reports/figures/05_compactacion.png)

### 5. Data branches with Nessie: write-audit-publish

`scripts/ramas.py` loads Jul 21 into `dev`, computes metrics with Trino (`iceberg_dev`) and compares them with the days in
`main` (`lakehouse/controles.py`, logic tested with pytest):

| Check | Day with defects | Correct day |
|---|---|---|
| 24 hours present | ❌ 21 hours | ✅ 24 |
| no duplicates (hour, domain, title) | ❌ 274,207 repeated rows | ✅ 0 |
| views > 0 and non-null title | ✅ | ✅ |
| no pages that are not articles | ❌ 50 `Special:` rows | ✅ 0 |
| plausible volume (en) · 0.6–1.5× the median | ✅ 0.82× | ✅ 0.90× |
| plausible volume (es) | ✅ 0.67× | ✅ 0.75× |
| complete languages | ✅ | ✅ |
| **Decision** | **not merged**; `dev` is reset to `main` | **merged in 0.07 s** |
| `main` hash | `194b36d6…` before and after | `194b36d6…` → `85df3193…` |
| Jul 21 rows in `main` | 0 → 0 | 0 → 7,603,553 (clean) and 7,662,936 (raw) |

The injected defects simulate real failures: three hours that never arrived, an hour loaded twice and a process that skipped
cleaning. The merge is atomic and covers both tables at once: `main` never sees the raw layer without the clean one.

![main tables in the Nessie console](reports/capturas/02_nessie_tablas_main.png)

## Performance: with and without pruning (`reports/rendimiento.json`)

Same query (top 10 of one hour in Spanish) over 30.4 M rows of the clean layer; median of 5 runs after one warm-up:

| Case | ms | MB read | Rows processed | Splits |
|---|---:|---:|---:|---:|
| clean · hour in an hourly partition (Jul 20, 7 p.m.) | **75** | **0.28** | 26,019 | 35 |
| clean · hour in a daily partition (Jul 19, 7 p.m.) | 73 | 0.31 | 27,105 | 35 |
| clean · language pruning only (`date_format(hora)`) | 180 | 22.22 | 1,980,798 | 130 |
| clean · no pruning (`substr(dominio)` and `date_format(hora)`) | **850** | **323.71** | 30,432,442 | 226 |
| compacted raw · one hour (Jul 19, 7 p.m.) | 200 | 65.25 | 7,711,580 | 35 |
| compacted raw · no pruning | 666 | 168.58 | 30,677,014 | 61 |

![Performance](reports/figures/04_rendimiento_poda.png)

- **1,150× fewer bytes** with pruning. A filter on the raw column (`hora = TIMESTAMP ...`) prunes; wrapping it in a function
  (`date_format(hora, ...)`) prevents it.
- Trino prunes **identity partitions even with functions** (`lower(idioma) = 'es'` pruned) and uses each file's min/max:
  `dominio IN ('es', 'es.m')` also pruned, because each file holds a single language.
- **Compaction has a cost**: the compacted raw layer mixes 24 hours per file, so one hour reads the whole day (65 MB, 7.7 M
  rows). The fix is to compact sorted by `hora` (`sorted_by`) or to partition by hour.

| With pruning (23.7 thousand input rows) | Without pruning (30.4 M rows, 309 MB physical) |
|---|---|
| ![Query with pruning in Trino](reports/capturas/03_trino_detalle_con_poda.png) | ![Query without pruning in Trino](reports/capturas/04_trino_detalle_sin_poda.png) |

## Business analysis (`reports/negocio/`)

**The day of the final (Jul 19) lifts Wikipedia traffic** compared with Jul 18: +14.9% in English (138.3 M → 158.9 M views)
and **+42.2% in Spanish** (8.0 M → 11.4 M). The peak is at 11 p.m. UTC in English: 10.9 M views in one hour, vs. 6.1–7.3 M at
the same hour on the other three days. Mobile dominates: 79–81% in English and 91–93% in Spanish over the weekend, dropping to
~73% and ~85% on Monday and Tuesday.

![Top 10 on the day of the final](reports/figures/03_top10_dia_final.png)

- **Trends (increase on the 19th vs. the 18th):** in English, *Lamine Yamal* (+916,821), *2026 FIFA World Cup* (+573,044) and
  *Lionel Messi* (+541,325); in Spanish, *Lamine Yamal* (+211,226), *Ferran Torres* (+174,991) and *Copa Mundial de Fútbol*
  (+110,840).
- **Comparison between languages:** 20 of the 50 most viewed articles on Jul 19 match by exact title in both languages (almost
  all are people's names). *Lamine Yamal* is number 1 in both. The tournament articles do not match because they have different
  titles (*2026 FIFA World Cup* / *Copa Mundial de Fútbol de 2026*).
- **Spikes with a real event:** articles in a spike go from 0–5 in a typical hour to **18 (English) and 21 (Spanish)** during
  the hours of the final. Halftime (9 p.m. UTC) is the clearest spike: *Shakira* (439,605 views, 202× her baseline), *Justin
  Bieber*, *Madonna*, *BTS* and conductor *Gustavo Dudamel* (188× in Spanish). Before the match, the ceremony's artists appear
  (*Jennifer Hudson*, *Tom Cruise*, *Nicole Scherzinger*). The largest spike outside the World Cup is *Kevin Keegan* (Jul 20,
  3 p.m., 708×). That case shows the detector does not depend on the expected event.
- The article on the final totals 693,554 views in English (a maximum of 57,550 in one hour, at 11 p.m.) and 97,436 in
  Spanish.

![Spikes per hour](reports/figures/02_picos_por_hora.png)

## Decisions

- **Iceberg and not Delta Lake.** Iceberg is an open standard with a REST catalog understood equally by Trino, Spark, Flink,
  PyIceberg, Snowflake, Athena and BigQuery. Partitioning is hidden (you query `hora`, not a derived column) and evolves without
  rewriting. Delta works very well inside Databricks and Spark, but its partitions are physical columns and changing them
  requires a rewrite.
- **Nessie as the catalog.** It brings what a Hive or Glue catalog lacks: commits spanning several tables, branches, tags and
  merges, which allow write-audit-publish without copying data. It is used in **REST catalog** mode: Nessie writes the metadata
  to MinIO and the clients (PyIceberg and Trino) only need the URI `.../iceberg/<branch>`.
- **PyIceberg to load and Trino for everything else.** Cleaning is pure Python (tested without containers) and each hour is
  written with an atomic `append`. Set transformations (aggregates, compaction, DDL) are SQL in Trino.
- **Idempotency by reading the data.** At first each hour was marked in the snapshot properties, but with Nessie only the
  current snapshot survives. The loader now reads the hours present in the branch's `hora` column (cheap: it is almost
  constant per file).
- **Volume filter at download.** Only rows with ≥ 5 views in the hour are kept: that is 5.2% of the source lines and keeps
  69.3% of es/en views. In a sample hour, the long tail (1–4 views) was 86% of the es/en rows; it changes no top list and no
  spike. That way the project fits on a laptop (262 MB on disk).
- **Verified candidate cutoff.** The top lists are computed only over articles with some row ≥ 50 views, and
  `scripts/agregados.py` checks that this is exact: the 10th place per hour has 508 views (a non-candidate adds at most 98) and
  the 50th place per day has 8,143 (at most 2,352).
- **Respect for Wikimedia's servers.** A single connection, a pause between files, retries with increasing backoff and a custom
  User-Agent. Downloading the next hour overlaps with processing the current one, without opening a second connection.

## Limitations

- **Views are for articles with ≥ 5 views per hour.** The per-language totals are not Wikipedia's total traffic: in Spanish
  the threshold cuts more, because its long tail weighs more.
- **User traffic only.** The pageview dumps exclude spiders and traffic flagged as automated, although some undetected
  automated traffic remains.
- **Nessie REST keeps a single snapshot per table.** Time travel by Iceberg `snapshot_id` is not available; `branch@hash` or
  tags are used, and retention is decided by `nessie-gc`, not `expire_snapshots`.
- The loader makes **one commit per table** (PyIceberg does not expose Nessie's multi-table transactions). If it crashes between
  the two, the next start only completes the missing table. The branch merge is atomic.
- Trino runs on **a single node** with a 2 GB heap; the timings come from a laptop and serve to compare cases with each other,
  not as an absolute reference.
- The cloud cost is an **estimate with list prices** and my own assumptions; nothing was deployed.

## Cloud: reference Terraform (not applied) and cost

`terraform/aws/` translates the lakehouse to AWS: **S3** (with public access block, encryption and lifecycle), **Glue Data
Catalog** with Iceberg v2 tables and an **Athena workgroup** (engine v3, with a 10 GB per-query cutoff) with saved queries for
`OPTIMIZE` and `VACUUM`. It was validated with the `hashicorp/terraform:1.13` image (`reports/logs/terraform_validate.log`):
`fmt -check` and `validate` OK, **never `apply`**. Glue has no branches: for write-audit-publish on AWS, Iceberg branches
(`branch`/`fast_forward`) or a staging table are used.

| Scenario (`scripts/costo_nube.py`) | GB in S3 | S3 | Athena | Fargate (loader) | Glue | **Total/month** |
|---|---:|---:|---:|---:|---:|---:|
| Trial: 1 month of data, 3,000 dashboard queries and 50 analysis queries | 7.0 | 0.22 | 0.72 | 0.20 | 0 | **≈ 1.1 USD** |
| Production: 1 year of data, 30,000 dashboard and 300 analysis queries | 84.8 | 2.10 | 4.88 | 0.20 | 0 | **≈ 7.2 USD** |

Assumptions: ~172 MB/day of Iceberg plus 66 MB/day of filtered dumps (measured here); S3 Standard at 0.023 USD/GB-month; Athena
at 5 USD/TB with a 10 MB minimum per query; dashboard query = one pruned hour; analysis query = 30 days of the clean layer
without hourly pruning; loader on Fargate with 0.5 vCPU and 1 GB, 40 s per hour; Glue within the free tier. **What moves the
cost most is Athena**: one analysis query (30 days without hourly pruning, ~2.4 GB) scans ~240× what is billed for a dashboard
query (10 MB minimum).

## How to reproduce

Requirements: Docker with ~7 GB of free RAM, ~2 GB of disk (images and data) and Python 3.12+ for the tests.

```bash
docker compose build                 # builds MinIO from source (there is no official image) and the loader
docker compose up -d --wait          # MinIO + bucket, Nessie (dev branch, historia tag) and Trino
sh scripts/ejecutar_todo.sh          # load, demos, aggregates, performance and analysis (~1.5 h, resumable)
```

For Nessie's GC (between `compactacion` and `compactacion_final`), see the command in
[docs/GUIA_PASO_A_PASO.md](docs/GUIA_PASO_A_PASO.md) (Spanish).

- Nessie console: <http://localhost:19120> · Trino: <http://localhost:8080/ui/> · MinIO: <http://localhost:9001>
  (`minioadmin`/`minioadmin`, **local-only** credentials).
- Query by hand: `docker compose exec trino trino`, for example
  `SELECT * FROM iceberg.wiki.agg_top_dia WHERE dia = DATE '2026-07-19' AND idioma = 'es' ORDER BY puesto;`
- Unit tests (no containers): `pip install -r requirements-dev.txt && ruff check . && pytest -q`
- Integration test (with the compose running): `sh scripts/prueba_integracion.sh`
- Shut down: `docker compose down` (the data stay in the `minio-datos` and `nessie-datos` volumes; `down -v` deletes them).

```
lakehouse/          download · cleaning · checks · nessie (API v2 client) · tables · catalog · queries
scripts/            cargar · demos_iceberg · ramas · agregados · rendimiento · analisis · costo_nube · descargar
sql/agregados.sql   aggregate layer (Trino)
trino/              catalogs iceberg (main), iceberg_dev (dev), iceberg_historia (tag) and JVM
terraform/aws/      S3 + Glue (Iceberg) + Athena, validate only
tests/              32 unit + test_integracion.py (marked `integracion`)
reports/            iceberg/ · carga/ · negocio/ · figures/ · capturas/ · logs/ and result JSON files
```

## Source and license

- **Data:** [Wikimedia pageviews](https://dumps.wikimedia.org/other/pageviews/), published by the Wikimedia Foundation under
  **CC0 1.0** (public domain), subject to the
  [Wikimedia Terms of Use](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use). The download follows the User-Agent
  policy and the recommendation not to open parallel connections. The dumps are not stored in Git.
- **Code:** MIT license (see `LICENSE`). The data keep their own license.
