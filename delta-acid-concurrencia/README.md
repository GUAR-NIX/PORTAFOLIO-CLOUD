🇺🇸 **English (summary)** · 🇪🇸 [Español (full version)](README.es.md)

# Delta Lake ACID under fire · concurrent writers, killed processes and a version-by-version checker

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/delta-acid-concurrencia.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/delta-acid-concurrencia.yml)

Does a lakehouse table keep its ACID promises when many processes write at once, compaction runs in parallel and
processes are killed mid-commit? This project answers that for **Delta Lake (delta-rs 1.7.0)** with a test harness in
the spirit of Jepsen: every operation is logged, its id travels in the commit metadata, and a checker **rebuilds every
table version from the transaction log** and checks that each one is exactly the previous one plus its operation.

| | |
|---|---|
| **Campaigns** | 3 × 5 minutes: 6 bank writers, 2 append writers, 1 reader, 2 compactors; **a process killed every ~2 s (434 kills)** |
| **Verified** | **21,466 versions** one by one, 20,871 committed transactions, 6,939 reads, 361 compactions run alongside the writers |
| **Result** | **0 anomalies**: no lost update, no double apply, no rejected commit that was applied, no inconsistent read |
| **Uncertain outcomes** | 258 transfers whose process died mid-call: 171 were applied and 87 were not, never partially or twice |
| **Positive control** | Reading, then overwriting without a conflict check: the checker found **938 lost updates** in 60 s |
| **Write skew** | Delta breaks a cross-row rule in **199 of 200** rounds, like PostgreSQL REPEATABLE READ (200/200). Materializing the conflict: **0 of 200**, like PostgreSQL SERIALIZABLE |
| **Tests** | 17, including one per anomaly type and real processes killed at random |
| **Scope** | One laptop (Ryzen 9 9955HX, Windows 11), local file system, another heavy job sharing the CPU. Not S3 |

![Throughput and rejections by number of writers](reports/img/contencion.en.png)

## What it found

- **Delta's isolation held** under every injected failure, and its conflict detection is conservative: with a single
  file, retries never succeeded (0 commits with a retry), so 62% of attempts were rejected with 6 writers.
- **Write skew is allowed.** Delta only sees what the operation itself reads. Two withdrawals that each check the sum of
  two accounts but write different partitions both commit. Writing both rows turns it into a real conflict.
- **Throughput does not scale with writers:** with 8 partitions it peaked at 28.5 transfers/s with 8 writers; with one
  file, at 21.3/s with 4 and fell to 9.5/s with 16 (93% rejected).
- **Rejected and killed commits leave orphan Parquet files:** 16,817 files (11 MB) in the bank tables. `VACUUM` with
  its default 7-day retention removes none; a zero retention also deletes files that time travel still needs.
- **On Windows,** 10 operations failed with a generic file-system error (`os error 5` on a log file two writers raced
  for). None of them was applied, but the client cannot know that without checking.
- **The harness had a bug, and the checker caught it:** Windows reused process ids, two processes produced the same
  operation ids, and the checker reported false anomalies. Ids now carry a random part and a repeated id stops the check.

## Run it

```bash
pip install -r requirements-dev.txt
pytest
python scripts/experimentos.py --minutos 5
python scripts/informe.py
```

Evidence: [campaigns](reports/campanas.json) · [contention](reports/contencion.json) · [write skew](reports/sesgo.json) ·
[environment](reports/entorno.json). Interactive dashboard: `reports/tablero.html` (download it and open it in a browser).
**Method, decisions and step-by-step guide:** [full README (Spanish)](README.es.md).
