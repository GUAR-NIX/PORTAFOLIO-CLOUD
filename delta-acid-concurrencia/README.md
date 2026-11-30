🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Delta Lake ACID under fire · concurrent writers, dying processes and a version-by-version checker

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/delta-acid-concurrencia.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/delta-acid-concurrencia.yml)

Does a lakehouse table keep its promises when many processes write at once, compaction runs in parallel and processes die in
the middle of a commit? This project checks it with **Delta Lake (delta-rs 1.7.0)** and a Jepsen-style test harness: every
operation is logged, its identifier travels in the commit metadata, and a checker **rebuilds every version of the table from the
transaction log** and requires it to be exactly the previous one plus its operation.

| | |
|---|---|
| **Campaigns** | 3 of 5 minutes: 6 bank writers, 2 insert writers, 1 reader and 2 compactors; **one process killed every ~2 s (434 kills)** |
| **Verified** | **21,466 versions** one by one, 20,871 committed transactions, 6,939 reads and 361 compactions running in parallel with the writers |
| **Result** | **0 anomalies**: no lost update, nothing applied twice, no rejection that was actually applied, no inconsistent read |
| **Uncertain outcomes** | 258 transfers whose process died midway: 171 ended up applied and 87 did not; never half-applied and never twice |
| **Positive control** | Read, then overwrite without conflict control: the checker found **938 lost updates** in 60 s |
| **Write skew** | Delta breaks a cross-row rule in **199 of 200** rounds, like PostgreSQL REPEATABLE READ (200/200). Materializing the conflict: **0 of 200**, like PostgreSQL SERIALIZABLE |
| **Tests** | 17, with one for each kind of anomaly and real processes killed at random |
| **Scope** | One laptop (Ryzen 9 9955HX, Windows 11), local file system and another heavy workload using the CPU at the same time. It is not S3 |

![Throughput and rejections by number of writers](reports/img/contencion.en.png)

The interactive dashboard is in `reports/tablero.html`: download it and open it in a browser (English and Spanish).

## How it works

```mermaid
flowchart LR
  subgraph procesos [Concurrent processes]
    E[6 writers: transfers] --> B[(Delta: bank)]
    A[2 writers: inserts] --> C[(Delta: set)]
    K[2 compactors] --> B
    K --> C
    L[reader] --> B
  end
  M[killer: kills one every ~2 s] -.-> procesos
  procesos -->|JSONL history| H[histories]
  B -->|_delta_log| V{checker}
  C -->|_delta_log| V
  H --> V
```

| File | What it does |
|---|---|
| [`cargas.py`](src/acid/cargas.py) | The processes: transfers, inserts, reads and compaction; they log `invocar` (invoke) and then `ok`, `fallo` (fail) or `incierto` (uncertain) |
| [`campana.py`](src/acid/campana.py) | Launches the processes, kills one at random and relaunches it, and verifies at the end |
| [`comprobar.py`](src/acid/comprobar.py) | Rebuilds every version from the log and compares it with the history |
| [`sesgo.py`](src/acid/sesgo.py) | Synchronized write-skew rounds on Delta and PostgreSQL |
| [`experimentos.py`](scripts/experimentos.py) | The full battery that produces `reports/` |

## What the checker verifies

Each transfer moves an amount between two accounts. Delta orders the commits into versions. If the history is equivalent to
running the transfers serially in that order, every version must be **exactly** the previous one plus its transfer. Looking
only at the bank total is not enough: two errors can cancel each other out.

| Anomaly | What it means |
|---|---|
| `actualizacion_perdida` (lost update) | A version is not the previous one plus its transfer: someone wrote over stale data |
| `aplicada_dos_veces` (applied twice) | Two versions carry the same operation |
| `confirmada_y_perdida` (committed and lost) | Delta said yes and the operation is not there |
| `rechazada_pero_aplicada` (rejected but applied) | Delta said no and the operation is there |
| `lectura_inconsistente` (inconsistent read) | A reader saw something different from the version it claims to have read |
| `compactacion_cambio_datos` (compaction changed data) | Compacting changed the contents |

Only a conflict declared by Delta counts as a "failure". Everything else (a dead process, an I/O error) is "uncertain": it may
or may not be applied, but at most once. In addition, 60 versions per campaign are also read with the delta-rs reader to
cross-check both paths. Full decision: [ADR-0001](docs/adr/0001-verificar-cada-version.md) (Spanish).

**What if the checker detects nothing because it is badly written?** That is what the positive controls are for: one test per
anomaly with a deliberately broken history, and a campaign that makes the classic mistake (read, wait and overwrite without
conflict control). There it found 938 lost updates.

## Results

| Campaign (5 min, kills every ~2 s) | Committed | Rejected | Uncertain | Versions | Anomalies |
|---|---|---|---|---|---|
| Relative transfer (`saldo + d`), 8 partitions | 4,096 | 2,457 | 82 | 4,147 | **0** |
| Read and write the final value, 8 partitions | 4,578 | 2,428 | 85 | 4,642 | **0** |
| Relative transfer, a single file | 4,302 | 7,003 | 91 | 4,358 | **0** |
| Control: overwrite with a stale read (60 s, no kills) | 1,617 | 880 | 0 | 1,617 | **1,818** (expected) |

In addition, the insert table (append only) received 7,895 committed inserts and 361 compactions in parallel, with no row
lost or duplicated. Inserts never conflict with each other: 0 rejections.

### Write skew

Rule: the sum of two accounts cannot go negative. They start at 50 and 50; two processes read at the same time and each
withdraws 60 from **its own** account.

| Variant | Rounds that break the rule |
|---|---|
| Delta, MERGE only on its own account | **199 of 200** (1 round with a Windows I/O error) |
| Delta, the MERGE also rewrites the other account (+0) | **0 of 200** (199 rejections) |
| PostgreSQL REPEATABLE READ | **200 of 200** |
| PostgreSQL SERIALIZABLE | **0 of 200** |

Delta only detects conflicts with what **the operation itself** reads and writes. A read made by the application does not
count. It is snapshot isolation, not serializable: for cross-row rules the conflict has to be materialized.

## Findings

1. **Delta's isolation held** through every induced kill, and its conflict detection is conservative. With a single file, no
   retry ever got committed: 62% of attempts were rejected.
2. **Throughput does not grow with writers.** With 8 partitions, the maximum was 28.5 transfers/s with 8 writers. With one
   file, 21.3/s with 4, falling to 9.5/s with 16 (93% rejected).
3. **Rejected or interrupted commits leave orphan Parquet files:** 16,817 files (11 MB) in the bank tables. A test `VACUUM`
   with the default retention (7 days) deleted none; with zero retention it would also delete files that time travel still
   needs.
4. **On Windows,** 10 operations ended with a generic file error (`os error 5`, two writers fighting over the same log file).
   None was applied, but the client cannot know that without checking.
5. **The harness had a bug and the checker caught it.** The first battery showed anomalies in all three campaigns with kills.
   All came from processes with the same PID: Windows reuses PIDs, and a relaunched process repeated the identifiers of a dead
   one. Identifiers now carry a random part, and a repeated identifier stops the verification (there is a test for it). With
   the battery repeated: 0 anomalies.

## Limits

- Local file system on Windows. On S3 the commit depends on conditional writes or an external lock: it would need to be
  repeated there.
- A single engine (delta-rs from Python). Spark and other Delta clients have their own commit code.
- The checker covers a simple model (balance per account and a total order of versions). It is not Elle and does not detect
  every possible anomaly.
- Throughput was measured with another heavy workload using the CPU at the same time: it serves to compare variants with each
  other, not as capacity.
- 15 minutes of campaigns with failures. More time or more kinds of failure (full disk, clock) could find other things.

## How to reproduce

```bash
pip install -r requirements-dev.txt
pytest                                   # ~2 min; the PostgreSQL comparison needs PGHOST...
python scripts/experimentos.py --minutos 5
python scripts/informe.py
```

Details, options and what each anomaly means: [step-by-step guide](docs/GUIA_PASO_A_PASO.md) (Spanish).

Evidence: [campaigns](reports/campanas.json) · [contention](reports/contencion.json) · [skew](reports/sesgo.json) ·
[environment](reports/entorno.json).

## License

Code under the [MIT](LICENSE) license. The data are synthetic.
