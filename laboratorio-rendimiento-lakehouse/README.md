🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Lakehouse format performance lab · TPC-H SF10 · Parquet vs. Delta Lake · DuckDB + DataFusion

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/laboratorio-rendimiento-lakehouse.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/laboratorio-rendimiento-lakehouse.yml)

How much does a query's time change depending on **how the data are stored**? This lab generates TPC-H SF10 (86.6 million
rows) with DuckDB, writes it in **11 ways** (compression, row group size, file size, sort order, partitioning, Z-order, plain
Parquet or Delta Lake) and runs the **22 TPC-H queries unchanged** with **two engines** (DuckDB 2.0.1 and Apache DataFusion 55).
Before comparing a single timing, it checks that **every query returns exactly the same result** in all 32 combinations
(checksums), and besides time it records **how many bytes, files and row groups** each engine read.

| | |
|---|---|
| **Data** | TPC-H SF10 generated with DuckDB's `dbgen` in 20 s: 86.6 million rows, 2.2 GB as zstd Parquet |
| **Campaign** | 11 variants × 2 engines (Delta read in 2 ways) + 2 controls = **32 combinations**, 3,520 timed executions, 62 min |
| **Correctness** | **22/22 queries with the same checksum** in all 32 combinations and every repetition (0 mismatches) |
| **Baseline** (`pq_base`) | 22 queries: DuckDB **10.65 s** (95% CI 10.50–11.17) · DataFusion **9.83 s** (95% CI 9.75–9.93) |
| **Sorting by date** | Q6 reads **47 MB instead of 390 MB** (DuckDB) and 41 instead of 357 MB (DataFusion); Q6 goes from 0.30 to 0.09 s and from 0.13 to 0.045 s |
| **…at a cost** | the same ordering makes **Q18 7.8x slower in DuckDB** (0.98 → 7.72 s): the original order by order key favored its joins |
| **Worst decisions** | 16,384-row groups: **3.3x** the total time in DuckDB (95% CI 3.1–3.5); 8 MB files: **1.9x** in DuckDB, no effect in DataFusion |
| **Delta vs. Parquet** | in DuckDB, 3.0x; almost all of it is the **writer**: delta-rs files read as plain Parquet already cost 2.7x (22% more bytes, dictionary on every column) |
| **Finding** | DataFusion with the delta-rs 1.7.0 Delta provider (FFI) **does not prune**: Q6 on `delta_ordenado` reads 373 MB and 491/491 row groups; the same files as Parquet, 57 MB. DuckDB's `delta_scan` does: it opens 2 of 8 files |
| **Noise** | `pq_base` repeated at the end: 0.85x (DuckDB) and 1.23x (DataFusion) of the start → only effects larger than ~25% are treated as conclusive |
| **Tests** | 11 pytest tests at SF 0.01 (~10 s) + CI that rebuilds the summary from the measurements stored in Git |

![Effect of each decision](reports/figures/efectos_tiempo_total.png)

Self-contained dashboard with the detail of every query and combination: [reports/tablero.html](reports/tablero.html)
(download it and open it in a browser; it has dark mode).

## What is measured and how

```mermaid
flowchart LR
    G["DuckDB dbgen<br/>TPC-H SF10<br/>86.6 M rows"] --> P["7 Parquet variants<br/>(DuckDB COPY)"]
    G --> D["4 Delta Lake variants<br/>(delta-rs 1.7.0)"]
    P --> M1["DuckDB 2.0.1<br/>read_parquet"]
    P --> M2["DataFusion 55<br/>ListingTable"]
    D --> M3["DuckDB delta_scan<br/>/ as Parquet"]
    D --> M4["DataFusion + delta-rs provider (FFI)<br/>/ as Parquet"]
    M1 & M2 & M3 & M4 --> S["checksums ✔<br/>times · bytes · row groups"]
    S --> R["resultados.json<br/>figures · tablero.html"]
```

**One factor per variant.** Each variant changes a single thing compared with its baseline, with both writers tuned the same
way (zstd level 3, 122,880 rows per group, ~256 MB files):

| Variant | What changes | Files | Size | Write |
|---|---|---:|---:|---:|
| `pq_base` | baseline: DuckDB Parquet, zstd, dbgen order (by order key) | 15 | 2,244 MB | 16 s |
| `pq_snappy` | snappy compression | 19 | 3,275 MB | 18 s |
| `pq_grupos_16k` | 16,384 rows per group | 15 | 2,357 MB | 57 s |
| `pq_grupos_1m` | 1,048,576 rows per group | 14 | 2,215 MB | 32 s |
| `pq_archivos_8mb` | ~8 MB files | 253 | 2,244 MB | 37 s |
| `pq_ordenado` | `lineitem` by `l_shipdate`, `orders` by `o_orderdate` | 15 | 2,235 MB | 88 s |
| `pq_particionado` | `lineitem` partitioned (Hive) by `l_shipmode` | 16 | 2,264 MB | 73 s |
| `delta_base` | Delta Lake written by delta-rs with the `pq_base` settings | 17 | 2,744 MB | 45 s |
| `delta_ordenado` | Delta + the same ordering as `pq_ordenado` | 17 | 2,765 MB | 115 s |
| `delta_zorder` | `delta_base` + `OPTIMIZE ZORDER BY` (`l_shipdate, l_quantity`; `o_orderdate, o_custkey`) + `VACUUM` | 17 | 2,760 MB | 104 s (53 s of Z-order) |
| `delta_particionado` | Delta + `lineitem` partitioned by `l_shipmode` | 23 | 2,794 MB | 47 s |

Size = 8 tables on disk (MB of 1,048,576 bytes). Write seconds are from a single run.

**Delta is read in two ways**: with the protocol (transaction log + per-file statistics) and as plain Parquet over **the same
files**. That way "Delta vs. Parquet" splits into a *writer effect* (delta-rs writes differently from DuckDB) and a *protocol
effect*.

**Method** (details and alternatives in [ADR-0001](docs/adr/ADR-0001-metodo-de-medicion.md), Spanish):

- A new process per combination (variant × engine × mode); **1 warm-up pass** with the 22 queries (it leaves the OS cache
  **warm**, which is stated) and **5 interleaved repetitions** (q1…q22, q1…q22…).
- **Median** per query, min–max range, and **total = sum of medians** with a **bootstrap 95% CI** (10,000 resamples of the
  repetitions). A per-query difference is "clear" only if the min–max ranges do not overlap.
- **Checksums**: each query's result is normalized (numbers to 2 decimals, rows sorted) and summarized as SHA-256; it must match
  DuckDB on `pq_base` in every combination and repetition.
- **Bytes**: the ones reported by each engine's profile (DuckDB: profiling JSON; DataFusion: `EXPLAIN ANALYZE`) and the ones
  the process requested from the file system (`psutil`).
- **Drift control**: `pq_base` is measured at the start and at the end for each engine; each repetition stores the CPU used by
  other processes.

**Machine**: AMD Ryzen 9 9955HX (16 cores, 32 threads), 31 GB of RAM, NVMe SSD, Windows 11 Home, Python 3.12.10. Both engines
use their defaults (32 threads).

## Results

Ratio = total time of the variant / total time of its baseline (sum of the medians of the 22 queries). **< 1 = faster.** In
brackets, the bootstrap 95% CI.

| Effect | DuckDB | DataFusion |
|---|---:|---:|
| snappy compression (vs. zstd) | 1.02 [0.96–1.05] | 1.06 [1.05–1.08] |
| 16,384-row groups (vs. 122,880) | **3.31** [3.14–3.53] | 1.09 [1.08–1.11] |
| 1,048,576-row groups (vs. 122,880) | 0.90 [0.86–0.95] | 1.15 [1.13–1.18] |
| 8 MB files (vs. 256 MB) | **1.87** [1.74–1.93] | 0.99 [0.98–1.00] |
| sorted by date (Parquet) | **1.89** [1.67–1.93] | 1.02 [1.00–1.03] |
| partitioned by `l_shipmode` (Parquet) | **2.22** [1.99–2.31] | 1.16 [1.15–1.17] |
| full Delta (vs. `pq_base`) | **2.99** [2.76–3.16] | **1.45** [1.43–1.47] |
| delta-rs writer, read as Parquet (vs. `pq_base`) | **2.71** [2.48–2.73] | 1.18 [1.17–1.20] |
| Delta protocol (same files) | 1.10 [1.05–1.22] | 1.22 [1.20–1.24] |
| sorted by date (Delta) | 0.71 [0.67–0.80] | 1.12 [1.11–1.14] |
| Z-order (vs. unsorted Delta) | 0.79 [0.72–0.86] | 1.15 [1.13–1.17] |
| Z-order (vs. sorted Delta) | 1.10 [0.99–1.18] | 1.03 [1.01–1.04] |
| partitioned by `l_shipmode` (Delta) | 0.86 [0.81–0.93] | 1.17 [1.13–1.20] |

In bold, the effects larger than the drift-control variation (~25%). The rest **cannot be separated from machine noise** even
if their 95% CI excludes 1: the CI only measures the variation between repetitions of the same combination, not the machine's
changes between combinations.

**The total hides what matters: pruning is per query.** Bytes are reported by each engine (they do not depend on machine load)
and times are medians of 5 repetitions:

| Query (filter) | Variant | DuckDB: MB read · time | DataFusion: MB read · time |
|---|---|---|---|
| Q6 (`l_shipdate` 1 year) | `pq_base` | 390 MB · 0.301 s | 357 MB · 0.130 s |
| | `pq_ordenado` | **47 MB** (75/489 groups) · **0.092 s** | **41 MB** (75/171) · **0.045 s** |
| Q14 (`l_shipdate` 1 month) | `pq_base` | 727 MB · 0.371 s | 514 MB · 0.169 s |
| | `pq_ordenado` | **11 MB** (25/507) · **0.109 s** | **10 MB** (25/104) · **0.059 s** |
| Q19 (`l_shipmode IN ('AIR','AIR REG')`) | `pq_base` | 925 MB · 0.558 s | 507 MB · 0.314 s |
| | `pq_particionado` | **139 MB** · 0.476 s | **75 MB** · **0.086 s** |
| Q6 | `delta_ordenado` as Parquet | 64 MB · 0.108 s | 57 MB · 0.052 s |
| | `delta_ordenado` with the Delta protocol | 63 MB, **2 of 8 files** · 0.146 s | **373 MB, 491/491 groups, 8 of 8 files** · 0.129 s |
| Q18 (join on order key) | `pq_base` | 339 MB · 0.984 s | 264 MB · 1.244 s |
| | `pq_ordenado` | 694 MB · **7.721 s** | 592 MB · 1.931 s |

![Q6: bytes read per variant](reports/figures/bytes_leidos_q06.png)

![DuckDB: ratio per query](reports/figures/cociente_por_consulta_duckdb.png)

More figures: [DataFusion per query](reports/figures/cociente_por_consulta_datafusion.png),
[time per query on the baseline](reports/figures/motores_por_consulta.png), [Q14](reports/figures/bytes_leidos_q14.png),
[Q12](reports/figures/bytes_leidos_q12.png), [storage](reports/figures/almacenamiento.png).

### What the data say

1. **Sorting by the filter column is the biggest lever for selective queries**: Q6 and Q14 drop to ~0.3x on both engines
   (Q15: 0.29x in DuckDB, 0.47x in DataFusion) because each row group's min/max statistics let 85–95% of the data be skipped.
   But there is only one sort order: sorting `lineitem` by date loses the `l_orderkey` order dbgen produced, and Q18/Q21 (joins
   and aggregates by order) get worse, a lot in DuckDB (7.8x and 3.3x). In DuckDB the total gets worse; in Delta, where the
   baseline was already slow, it improves (0.71x).
2. **Z-order spreads the pruning**: against unsorted Delta, 0.79x in DuckDB (Q6 reads 82 MB instead of 510). Against the linear
   sort by date it gains nothing (1.10x; Q6 reads 82 MB instead of 63): it is only worth it if there are frequent filters on the
   second column.
3. **Partitioning only helps queries that filter on the partition**: Q12 reads ~3 times less and Q19 ~6.7 times less, but the
   other queries pay for more files and the column rebuilt from the path (Q1: 2.4x in DuckDB, 1.6x in DataFusion).
4. **Do not use small row groups or small files with DuckDB**: 16,384 rows per group → 3.3x (3,664 groups instead of 494 in
   `lineitem`); 253 files of 8 MB → 1.9x. DataFusion barely notices (1.09x and 0.99x).
5. **The writer matters as much as the format**: delta-rs dictionary-encodes high-cardinality columns that DuckDB stores as
   PLAIN (`l_orderkey`: 90 MB vs. 18 MB), and the files are 22% larger. DuckDB reads them 2.7x slower even as plain Parquet;
   DataFusion, 1.18x.
6. **Check that the engine really prunes**: with deltalake 1.7.0 the filter stays in a `FilterExec` above DataFusion's
   `DeltaScanExec`, which reads every row group and every file. DuckDB's `delta_scan` skips files using the log's statistics
   (Q6: it opens 2 of the 8 `lineitem` files).
7. **snappy vs. zstd**: the same time (1.02x / 1.06x) and **46% more disk** (3,275 vs. 2,244 MB). With the data in cache, the
   cost of decompressing zstd does not show on this processor.

## Limits (read them before quoting a figure)

- **Warm cache and a single node with an NVMe SSD**: this measures CPU and decoding, not I/O. On object storage, with per-request
  latency, small files and pruning would weigh more.
- **The machine was not idle**: another work session was still active and, in a check halfway through the campaign, the
  process with the most accumulated CPU was Windows' antivirus (MsMpEng), which scans new files. The CPU used by other
  processes was stored with every repetition: medians between 2% and 35% depending on the combination. That is why the drift
  control (0.85x and 1.23x) is the noise reference, not the 95% CI.
- **Trend within a combination**: in DuckDB the last repetition was up to 1.5x slower than the first (DataFusion ≤ 1.10x); the
  data are in `tendencia_ultima_vs_primera` for each combination. The cause was not found.
- **DataFusion bytes** come from the text of `EXPLAIN ANALYZE`, which rounds them to 4 digits ("365.7 K"). DataFusion's
  `files_opened` counts file ranges, not files; that is why only DuckDB's and `DeltaScanExec`'s file counts are reported.
- **Each engine's defaults** (32 threads). Other settings (filters inside the Parquet reader, metadata caches) may change the
  results; they were not explored.
- **SF10 fits in memory**: at SF100 the balance would shift toward I/O. Peak memory was not measured.
- **A single campaign**: it was not repeated in another order or on another machine.

## Reproduce

```powershell
cd laboratorio-rendimiento-lakehouse
python -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"; $env:PYTHONUTF8 = "1"
python -m lab_lakehouse.generar --sf 10        # data/tpch_sf10.duckdb (~20 s)
python -m lab_lakehouse.variantes --sf 10      # 11 variants in data/sf10/ (~11 min)
python -m lab_lakehouse.campana --sf 10        # 32 combinations (~1 h)
python -m lab_lakehouse.resumen --sf 10; python -m lab_lakehouse.figuras; python -m lab_lakehouse.tablero
pytest -q; ruff check src tests                # 11 tests at SF 0.01 (~10 s)
```

Step by step, how to read the figures and interview questions: [docs/GUIA_PASO_A_PASO.md](docs/GUIA_PASO_A_PASO.md)
(Spanish).

## Structure

| Path | Contents |
|---|---|
| `src/lab_lakehouse/generar.py` | `CALL dbgen(sf=…)` and export of the 22 queries to `sql/tpch/` |
| `src/lab_lakehouse/variantes.py` | the 11 physical layouts and their writers (DuckDB `COPY`, `write_deltalake`, `optimize.z_order`) |
| `src/lab_lakehouse/motores.py` | DuckDB and DataFusion adapters: table registration, execution and read metrics |
| `src/lab_lakehouse/medir.py` · `campana.py` | warm-up, repetitions, profiling; one process per combination |
| `src/lab_lakehouse/sumas.py` | checksum independent of engine and row order |
| `src/lab_lakehouse/resumen.py` · `figuras.py` · `tablero.py` | statistics, PNG figures and self-contained HTML dashboard |
| `reports/mediciones/sf10/` | the 32 raw measurements (every execution, every profile) |
| `reports/variantes/sf10/` | profile of each variant: files, bytes, row groups, write seconds |
| `reports/resultados.json` · `reports/figures/` · `reports/tablero.html` | aggregated results |

## Data source and license

| Source | What is used | License |
|---|---|---|
| [TPC-H](https://www.tpc.org/tpch/) via [DuckDB's `tpch` extension](https://duckdb.org/docs/stable/core_extensions/tpch) | data generated locally with `dbgen` (SF10) and the 22 queries in `sql/tpch/` | The DuckDB extension is MIT; TPC-H and TPC Benchmark are trademarks of the [Transaction Processing Performance Council](https://www.tpc.org/). **These figures are not official TPC-H results and are not comparable with audited results**: this is a lab derived from TPC-H |

**License.** The **code** in this repository is MIT ([LICENSE](LICENSE)). The data are not stored in Git (`data/` is
regenerated with `dbgen`).

## Part of a portfolio

The other projects in the [portfolio](../README.md) build pipelines (streaming with Spark and Delta, Airflow, dbt, Iceberg with
Trino); this one answers the question that comes after building them: **which physical data layout pays off and how much it
matters**, measured rather than assumed.
