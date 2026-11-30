🇺🇸 **English (summary)** · 🇪🇸 [Español (full version)](README.es.md)

# Change data capture from live Wikipedia edits · PostgreSQL logical replication → Delta Lake

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/cdc-wikipedia-delta.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/cdc-wikipedia-delta.yml)

Edits from every Wikimedia project are written to PostgreSQL as they happen, and a **CDC consumer written from scratch**
(`pgoutput` protocol, no Kafka, no Debezium) replicates each insert, update, delete and key change to **Delta Lake**: an
append-only **bronze** log and a **silver** table equal to the PostgreSQL one. Processes and the database were killed on
purpose during a one-hour live capture, and the result was compared with PostgreSQL row by row.

| | |
|---|---|
| **Data** | 86,287 live events in 60 minutes (25 Nov 2026), 221 projects, [Wikimedia EventStreams](https://wikitech.wikimedia.org/wiki/Event_Platform/EventStreams) |
| **Replicated** | 167,793 changes, including 47 deletes and 82 primary-key changes (page renames) |
| **Result** | **0 rows different** from PostgreSQL, **0 duplicated changes**; counts match an independent witness (database triggers) for every operation |
| **Failures** | 9 injected (4 consumer kills, 2 crashes at exact points of a write, 1 PostgreSQL crash, 1 source kill, a 216 s pause) + 1 column added live. 916 resent changes were discarded |
| **Latency, commit to silver** | Normal operation: p50 2.56 s, p95 4.64 s. Whole capture, outages included: p50 2.66 s, p95 59.42 s |
| **Tests** | 38 (31 unit + 7 against a real PostgreSQL with killed processes). [8 of 8 deliberate breakages](reports/mutaciones.json) are detected by the tests |
| **Scope** | One laptop (Ryzen 9 9955HX, 31 GB), local file system. Not a production system |

![Unconfirmed WAL and latency with each failure marked](reports/img/captura.en.png)

## How exactly-once works

1. Only complete transactions are read from the replication slot.
2. Data and their WAL position are written **in the same atomic Delta commit** (`txn` action).
3. PostgreSQL is acknowledged only after bronze and silver are written.

If the process dies before step 3, PostgreSQL sends the changes again and Delta discards them by position. The initial copy
uses the snapshot **exported by the slot itself**, so there is no gap between the copy and the stream.

## Known limits

- **Latency grows with the table:** p50 went from 1.88 s (first 10 minutes) to 3.55 s (last 10) because each `MERGE` rewrites
  silver's single file. Partitioning, deletion vectors or longer batches would be the next step.
- **Disk:** 2.3 GB for 73,382 current rows, because every version was kept (no `VACUUM`).
- The guarantee starts **at PostgreSQL**. From Wikimedia to PostgreSQL the source resumes with `Last-Event-ID` and discards
  repeats; completeness against Wikimedia was not audited. The live stream also dropped 5 times on its own ([log](reports/fuente.log)).
- Latency covers 83,208 of 83,450 `pagina` changes: the other 242 belong to batches whose process was killed before logging.
- `TRUNCATE`, unknown types and unchanged TOAST values stop the consumer on purpose.

## Run it

```bash
pip install -r requirements-dev.txt
pytest
python scripts/experimento.py --pg-bin /usr/lib/postgresql/18/bin --minutos 10
python scripts/informe.py
```

Evidence: [verification](reports/verificacion.json) · [measurements](reports/mediciones.json) ·
[incidents](reports/incidentes.json) · [consumer log](reports/consumidor.log). The interactive dashboard is
`reports/tablero.html` (download it and open it in a browser). **Architecture, decisions and step-by-step guide:**
[full README (Spanish)](README.es.md).
