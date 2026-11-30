🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Change data capture (CDC) of live Wikipedia edits · PostgreSQL logical replication → Delta Lake

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/cdc-wikipedia-delta.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/cdc-wikipedia-delta.yml)

Edits from every Wikimedia project are written to PostgreSQL as they happen, and a **CDC consumer written from scratch**
(`pgoutput` protocol, no Kafka or Debezium) carries every insert, update, delete and primary-key change to **Delta Lake**: an
append-only **bronze** log and a **silver** table equal to the PostgreSQL one. During one hour of live capture the processes
and the database were killed on purpose, and the result was compared with PostgreSQL row by row.

| | |
|---|---|
| **Data** | 86,287 live events in 60 minutes (Nov 25, 2026), 221 projects, [Wikimedia EventStreams](https://wikitech.wikimedia.org/wiki/Event_Platform/EventStreams) |
| **Replicated** | 167,793 changes, including 47 deletes and 82 primary-key changes (renamed pages) |
| **Result** | **0 rows different** from PostgreSQL and **0 duplicated changes**; the counts match an independent witness (database triggers) for every operation |
| **Failures** | 9 induced (4 consumer kills, 2 kills at exact points of a write, 1 PostgreSQL crash, 1 source kill and a 216 s pause) + 1 new column added live. 916 re-sent changes were discarded |
| **Latency, commit to silver** | Steady state: p50 2.56 s and p95 4.64 s. The whole capture, including the crashes: p50 2.66 s and p95 59.42 s |
| **Tests** | 38 (31 unit + 7 against a real PostgreSQL with processes being killed). [8 of 8 deliberate breakages](reports/mutaciones.json) are detected |
| **Scope** | One laptop (Ryzen 9 9955HX, 31 GB) and its file system. It is not a production system |

![Unconfirmed WAL and latency, with every failure marked](reports/img/captura.en.png)

The interactive dashboard is in `reports/tablero.html`: download it and open it in a browser (English and Spanish).

## Architecture

```mermaid
flowchart LR
  W[Wikimedia EventStreams] -->|SSE| F[fuente.py]
  F -->|one transaction per event| P[(PostgreSQL)]
  P -->|"logical slot (pgoutput)"| C[consumidor.py]
  C -->|data + position in one commit| B[(Delta bronze: log)]
  B -->|MERGE| S[(Delta silver: current state)]
  C -.->|confirms only afterwards| P
  P -.->|triggers: witness| V{verificar.py}
  B --> V
  S --> V
```

| File | What it does |
|---|---|
| [`fuente.py`](src/cdc/fuente.py) | Reads the live stream and applies it to PostgreSQL; resumes with `Last-Event-ID` |
| [`pgoutput.py`](src/cdc/pgoutput.py) | Binary decoder for the replication protocol |
| [`consumidor.py`](src/cdc/consumidor.py) | Initial copy, slot reading, batching and confirmation |
| [`destino.py`](src/cdc/destino.py) | Idempotent writes to bronze and silver |
| [`verificar.py`](src/cdc/verificar.py) | Compares the lake with PostgreSQL and with the witness |
| [`experimento.py`](scripts/experimento.py) | Creates a disposable PostgreSQL, launches everything, breaks it and verifies |
| [`mutaciones.py`](scripts/mutaciones.py) | Breaks each guarantee and checks that some test notices |

## How "exactly once" is achieved

1. Only complete transactions are read from the slot.
2. The data and their WAL position are written **in the same atomic Delta commit** (`txn` action).
3. PostgreSQL is only confirmed after writing bronze and silver.

If the process dies before step 3, PostgreSQL re-sends and Delta discards by position. If it dies between bronze and silver,
whatever is missing is applied to silver on startup. The initial copy uses the snapshot **exported by the slot itself**: there
is no gap or overlap with the stream. Full decision: [ADR-0001](docs/adr/0001-exactamente-una-vez-sin-kafka.md) (Spanish).

| Hard case | How it is handled |
|---|---|
| Renaming a page (the primary key changes) | Recorded as a delete of the old key + an insert of the new one, in order |
| Several operations on the same row in one transaction | Total order: transaction position and sequence within it |
| Delete and recreate | Silver keeps the latest; bronze keeps the history |
| New column added live | PostgreSQL re-sends the table shape and Delta adds it without stopping |
| Half-finished initial copy | Without its end marker it is discarded and redone |
| `TRUNCATE`, unknown type, TOAST with no value | The consumer stops: better to stop than to replicate wrongly |

## How it was verified

- **Against PostgreSQL:** `EXCEPT ALL` in both directions, on every column: silver vs. the table, and the table rebuilt from
  the log alone.
- **Against a witness that does not use CDC:** triggers that count each operation inside the transaction itself.
- **Against the tests themselves:** eight deliberate breakages of the code, with an unchanged control group
  ([result](reports/mutaciones.json)). In addition, a test tampers with the lake and requires the verifier to notice.

Evidence: [verification](reports/verificacion.json) · [measurements](reports/mediciones.json) ·
[incidents](reports/incidentes.json) · [consumer log](reports/consumidor.log) · [source log](reports/fuente.log).

## Limits

- **Latency grows with the table:** p50 from 1.88 s in the first 10 minutes to 3.55 s in the last 10, because each `MERGE`
  rewrites the single silver file. Next steps would be partitioning, deletion vectors or longer batches.
- **Disk:** 2.3 GB for 73,382 current rows, because every version was kept (no `VACUUM`).
- The guarantee starts **at PostgreSQL**. From Wikimedia to PostgreSQL the stream resumes with `Last-Event-ID` and repeats are
  discarded, but it was not audited that nothing is missing compared with Wikimedia. The stream also dropped on its own 5
  times.
- "Steady state" excludes changes committed from 30 s before to 60 s after each failure or startup.
- The latency covers 83,208 of the 83,450 changes to `pagina`: the other 242 belong to batches whose process died before
  recording them.
- The `pagina` table only contains pages edited during the capture; it is not a copy of Wikipedia.
- Editors and comments are not stored. A user page title can contain the user's name, so the lake is not published: only
  totals.
- A single capture, one laptop, PostgreSQL 18. Each repetition will give different figures.

## How to reproduce

```bash
pip install -r requirements-dev.txt
pytest                                       # 31 tests; the integration ones need PostgreSQL
python scripts/experimento.py --pg-bin /usr/lib/postgresql/18/bin --minutos 10
python scripts/informe.py
```

Details, Windows and troubleshooting: [step-by-step guide](docs/GUIA_PASO_A_PASO.md) (Spanish).

## Data and license

Wikimedia's public `recentchange` stream, no key needed. Code under the [MIT](LICENSE) license.
