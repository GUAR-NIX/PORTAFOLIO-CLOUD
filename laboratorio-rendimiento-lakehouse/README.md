🇺🇸 **English (summary)** · 🇪🇸 [Español (full version)](README.es.md)

# Lakehouse format performance lab · TPC-H SF10 · Parquet vs Delta Lake · DuckDB + DataFusion

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/laboratorio-rendimiento-lakehouse.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/laboratorio-rendimiento-lakehouse.yml)

How much does query time depend on **how the data is laid out on disk**? This lab generates TPC-H SF10 (86.6 million
rows) with DuckDB, writes it **11 ways** (compression, row-group size, file size, sort order, partitioning, Z-order,
plain Parquet or Delta Lake) and runs the **22 TPC-H queries unchanged** on **two engines** (DuckDB 2.0.1 and Apache
DataFusion 55). Before comparing any time it checks that **every query returns exactly the same result** in all
32 combinations (checksums), and besides time it records **how many bytes, files and row groups** each engine read.

| | |
|---|---|
| **Data** | TPC-H SF10 generated with DuckDB `dbgen` in 20 s: 86.6 M rows, 2.2 GB as zstd Parquet |
| **Campaign** | 11 layouts × 2 engines (Delta read 2 ways) + 2 controls = **32 combinations**, 3,520 timed runs, 62 min |
| **Method** | fresh process per combination, 1 warm-up + 5 interleaved repetitions, median per query, total with bootstrap 95% CI; **warm OS cache** (declared) |
| **Correctness** | **22/22 queries with identical checksums** across all 32 combinations and every repetition |
| **Baseline** (`pq_base`) | 22 queries: DuckDB **10.65 s** (95% CI 10.50–11.17) · DataFusion **9.83 s** (9.75–9.93) |
| **Sorting by date** | Q6 reads **47 MB instead of 390 MB** (DuckDB) and 41 vs 357 MB (DataFusion); Q6 drops from 0.30 to 0.09 s and from 0.13 to 0.045 s |
| **…at a cost** | the same order makes **Q18 7.8x slower on DuckDB** (0.98 → 7.72 s): dbgen's order-key order was helping its joins |
| **Worst choices** | 16,384-row groups: **3.3x** total time on DuckDB; 8 MB files: **1.9x** on DuckDB, no effect on DataFusion |
| **Delta vs Parquet** | 3.0x on DuckDB, mostly due to the **writer**: delta-rs files read as plain Parquet already cost 2.7x (22% more bytes, dictionary encoding on high-cardinality columns) |
| **Finding** | DataFusion with the delta-rs 1.7.0 Delta provider (FFI) **does not prune**: Q6 on sorted Delta reads 373 MB and 491/491 row groups; the same files as Parquet, 57 MB. DuckDB's `delta_scan` does: it opens 2 of 8 files |
| **Noise** | `pq_base` re-measured at the end: 0.85x (DuckDB) and 1.23x (DataFusion) of the start → only effects above ~25% are treated as conclusive |
| **Tests** | 11 pytest tests on SF 0.01 (~10 s) + CI that rebuilds the summary from the versioned raw measurements |

![Effect of each layout decision](reports/figures/efectos_tiempo_total.png)

**Machine**: AMD Ryzen 9 9955HX (16 cores, 32 threads), 31 GB RAM, NVMe SSD, Windows 11. The machine was not idle
(another work session and the antivirus were using CPU; foreign CPU is recorded per repetition), single node, warm
cache: the numbers measure CPU and decoding, not object-storage I/O. These are **not official TPC-H results**.

Method, all results per query, limitations and reproduction commands: [full README (Spanish)](README.es.md) ·
method decision record: [ADR-0001](docs/adr/ADR-0001-metodo-de-medicion.md) · self-contained dashboard:
[reports/tablero.html](reports/tablero.html). Commands are language-independent.
