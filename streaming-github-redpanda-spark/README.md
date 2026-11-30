🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Real-time streaming of GitHub activity · Redpanda + Spark Structured Streaming + Delta Lake

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/streaming-github-redpanda-spark.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/streaming-github-redpanda-spark.yml)

A 100% local streaming platform on Docker: **11.4 million public GitHub events** (GH Archive, Sep 16–18, 2025) are replayed
into **Redpanda** (Kafka) honoring their timestamps, and **Spark Structured Streaming** carries them in layers to **Delta
Lake tables on MinIO** (local S3): **bronze** (raw message) → **silver** (typed and deduplicated) → **gold** (event-time window
aggregates, trending repos, languages and spike detection). The pipeline is **exactly-once**: it was hit with `docker kill` in
the middle of the load and the counts reconcile to the event.

| | |
|---|---|
| **Data** | GH Archive, 72 hours, 6.2 GB compressed, 11,425,689 events (15 types) |
| **Main run** | 3 days of GitHub replayed at **120x** in 36 min · 5,285 events/s sustained |
| **Latency (p50 / p95)** | bronze 11.6 / 20.5 s · silver 20.4 / 32.2 s, from publication to Redpanda to the write to Delta |
| **Exactly once** | 3 `docker kill` + 1 failure injected after writing a batch: **0 duplicates and 0 lost** in bronze and silver; gold matches except late events dropped by the watermark (3 and 24) |
| **Peak throughput** | 20,801 events/s written to bronze with the producer at full speed |
| **Gold** | 5.03 million rows in 5 tables · 99 star spikes and 241 activity spikes detected in streaming |
| **Queries** | DuckDB directly over Delta on MinIO (7 SQL queries) + a Streamlit dashboard |
| **Tests** | 27 tests (local Spark, a real GH Archive sample) + CI on GitHub Actions |
| **Cloud** | Reference Terraform for MSK Serverless + EMR Serverless + S3 + Glue, **validated and not applied**; [estimated cost](#estimated-cloud-cost-aws-not-deployed): ≈ 60–900 USD/month depending on the scenario |

![Dashboard](reports/capturas/dashboard.jpg)

## Architecture

```mermaid
flowchart LR
    GA["GH Archive<br/>72 hourly files<br/>6.2 GB .json.gz"] --> PR["preparar.py<br/>shrinks 4.2 KB → 0.4 KB<br/>sorts by created_at"]
    PR --> P["productor.py<br/>virtual clock ×factor<br/>+1% duplicates, +0.2% late"]
    P -->|"topic gh-eventos-*<br/>6 partitions, lz4, idempotent"| RP[("Redpanda<br/>(Kafka API)")]
    subgraph SP["Spark 3.5 Structured Streaming · 1 driver, 5 queries · checkpoints and RocksDB state on MinIO"]
        direction TB
        B["bronze<br/>trigger 3 s"] --> S["silver<br/>from_json + types<br/>dropDuplicatesWithinWatermark(id, 2 h)"]
        S --> G1["gold · actividad_5min<br/>+ spikes (z-score)"]
        S --> G2["gold · repos_hora<br/>+ star spikes"]
        S --> G3["gold · lenguajes_hora"]
    end
    RP --> B
    subgraph MN["MinIO (S3) · lakehouse bucket · Delta Lake"]
        TB[("bronce/eventos")] --> TS[("plata/eventos")] --> TG[("oro/*")]
    end
    B -. "foreachBatch<br/>txnAppId + txnVersion" .-> TB
    S -.-> TS
    G1 & G2 & G3 -.-> TG
    TG --> DK["DuckDB<br/>delta_scan + httpfs"]
    DK --> ST["Streamlit"]
```

| Layer | Table | Grain | What it shows |
|---|---|---|---|
| bronze | `eventos` | one Kafka message (JSON text + topic, partition, offset, timestamp, headers) | raw ingestion, replayable from the offsets |
| silver | `eventos` | one GitHub event, typed (20 columns), partitioned by date | explicit schema, validation, **deduplication by id with bounded state** |
| gold | `actividad_5min` | 5-min window × event type | event-time windows, **10-min watermark** |
| gold | `repos_hora` | 1-h window × repository | stars, forks, pushes, commits, PRs opened/merged |
| gold | `lenguajes_hora` | 1-h window × language | language of the base repo of each pull request |
| gold | `picos_actividad` | window with z ≥ 3 vs. the previous hour | analytics with history inside `foreachBatch` |
| gold | `picos_repos` | repo with ≥ 15 stars in 1 h and ≥ 5× its 24-h average | detection of repos that take off |

## Results (real run)

Every figure comes from `reports/metricas/<run>/` (every micro-batch and every Spark `StreamingQueryProgress`, as JSON lines),
summarized by `streaming_gh.analizar` in [`reports/resultados.json`](reports/resultados.json). Machine: Ryzen 5 4600G, Spark
in a container with `local[4]` and 4 GB; 5 queries in the same driver.

### Main run: 3 days of GitHub in 36 minutes

| | |
|---|---|
| Data window | Sep 16, 2025 00:00 → Sep 19, 2025 00:00 UTC, replayed at **120x** (1 h of GitHub = 30 s) |
| Published to Redpanda | 11,539,694 messages = 11,425,689 unique events + 114,005 injected re-sends (1%), 6 partitions |
| Injected late events | 11,433 of 3–8 min (within the gold watermark) + 11,103 of 20–40 min (outside it) |
| Pace | producer 5,342 events/s (maximum lag vs. the virtual clock: 1.1 s) · **bronze 5,285 events/s** sustained for 36 min |
| Micro-batches | 273 bronze and 255 silver; median duration 7.1 and 7.4 s (3 s trigger: batches run back to back) |
| **End-to-end latency** | **bronze p50 11.6 s · p95 20.5 s** · silver p50 20.4 s · p95 32.2 s (max 26.1 and 37.1 s) |
| Gold freshness | p50 51–61 s · p95 75–87 s depending on the table (includes waiting for the watermark, see *Real problems*) |
| Storage (MinIO) | bronze 976 MiB (1,701 Parquet files) · silver 669 MiB · gold 176 MiB · checkpoints and state 1.0 GiB |

![Main run latency](reports/figures/latencia_principal.png)

Bronze latency stays between 7 and 20 s for the whole run: the system keeps pace without building up lag. Silver runs ~9 s
behind because it reads bronze as a stream (one more trigger).

### Exactly once, with counts

`streaming_gh.verificar` compares each layer with the previous one and with gold recomputed in batch from silver:

| Run | Kafka | Bronze (dup.) | Silver = producer's unique ids | Dup. in silver | Lost | Gold vs. batch recompute |
|---|---:|---:|---:|---:|---:|---|
| main (3 days, 120x) | 11,539,694 | 11,539,694 (0) | 11,425,689 | 0 | 0 | identical except 475 late events dropped by the watermark |
| recovery (18 h, 240x, **3 `docker kill`**) | 2,911,774 | 2,911,774 (0) | 2,882,926 | 0 | 0 | identical except 3 late events dropped |
| injected failure (3 h, 120x) | 485,125 | 485,125 (0) | 480,329 | 0 | 0 | identical except 24 late events dropped |
| benchmarks 60x · 600x · max | 1,002,041 each | 1,002,041 (0) | 992,129 | 0 | 0 | identical except 366 · 59 · 0 late events dropped |

The main run's 114,005 re-sends reached bronze (bronze keeps what is on the topic) and none passed into silver. No gold window
has more events than its batch recompute; the ones with fewer are exactly those that received a late event outside the
watermark (212 in `actividad_5min`, 353 in `repos_hora`, matching the `numRowsDroppedByWatermark` reported by Spark).

### Recovery after `docker kill`

![Recovery](reports/figures/recuperacion.png)

18 h of events were published at 240x (≈ 10,800 events/s for 270 s) and the Spark container was killed with `docker kill`
(SIGKILL, no clean shutdown) at 45, 130 and 215 s; the orchestrator brought it back up 20 s after each crash.

| Crash | New driver ready (5 queries) | First write to bronze after the crash | Resumed batch |
|---|---:|---:|---|
| t = 45 s | 27.1 s | 60.8 s | 299,997 rows (`maxOffsetsPerTrigger` cap) |
| t = 130 s | 26.9 s | 61.8 s | 299,997 rows |
| t = 215 s | 27.1 s | 64.3 s | 299,997 rows |

After the last crash, bronze caught up with what had been published at ~364 s and silver at ~384 s, with no duplicates or
losses. In two of the crashes the process died **after writing a batch to Delta and before committing it to the checkpoint**
(bronze batch 10, gold `repos_hora` batch 4): on resume, Spark repeated those batches and Delta ignored the write
(`escritura_omitida_por_txn` in `lotes.jsonl`). To show this deterministically, the `falla_inyectada` run kills the process
right after writing silver batch 8 (`FALLA_TRAS_ESCRIBIR=plata:8`): on resume, silver repeated batch 8 (23,279 rows) and bronze
batch 10 (32,179), and Delta wrote neither.

In a trial with crashes every 50 s, the second and third hit *during* the restart (the driver takes ~27 s to come up and the
first catch-up batch ~15 s more) and bronze wrote nothing for 2.5 minutes; the counts still reconciled. That is why the crashes
were spaced out in the final run.

### Throughput at three speeds

The same 6 hours of GitHub (Sep 17, 12:00–18:00 UTC, 1,002,041 messages) with the producer at 60x, at 600x and with no waits.

![Throughput](reports/figures/rendimiento_velocidades.png)

| Speed | Published | Written to bronze | Silver | Bronze latency p50 / p95 | Silver latency p50 / p95 |
|---|---:|---:|---:|---:|---:|
| 60x | 2,784 ev/s for 6 min | 2,534 ev/s* | 2,537 ev/s* | 9.5 / 23.2 s | 17.1 / 37.0 s |
| 600x | 27,829 ev/s for 36 s | 16,478 ev/s | 14,500 ev/s | 10.0 / 26.9 s | 35.2 / 41.7 s |
| max | 35,009 ev/s for 29 s | **20,801 ev/s** | 17,368 ev/s | 20.5 / 31.5 s | 41.2 / 50.3 s |

\* At 60x Spark keeps pace with the producer (the average rate includes the last batch); the ceiling appears at 600x.

- **The local ceiling is ~16,000–21,000 events/s into bronze** with the 5 queries sharing 4 cores. Above that, Redpanda absorbs
  the difference and Spark consumes it in batches of up to 300,000 messages; the fastest batch wrote 43,306 ev/s.
- p50 latency barely changes between 60x and 600x because the fixed cost per batch (Delta commit on MinIO, checkpoint)
  dominates; it rises at full speed because the batches grow (median 12 s).
- The main run (120x, 5,342 ev/s) sits at a third of the ceiling: there is headroom for spikes.

### What the data say (gold, queried with DuckDB)

![Activity per hour](reports/figures/actividad_por_hora.png)

- **11,389,608 events** in closed windows: 62.3% `PushEvent`, 12.0% `CreateEvent`, 7.4% `PullRequestEvent`, 3.1% stars
  (`WatchEvent`). The busiest hour is **14:00 UTC** (168,577 events per hour on average, 9:00 in Ecuador) and the quietest
  23:00 UTC (133,936): GitHub never sleeps, but it follows the working day in Europe and the Americas.
- **Trending repos:** `microsoft/markitdown` gained 2,269 stars in 3 days, followed by `Gar-b-age/CookLikeHOC` (1,565, which
  went from 3rd to 1st place for the day on Sep 18), `github/spec-kit` (1,494) and `Alibaba-NLP/DeepResearch` (1,200).
- **Languages** (by pull request events): TypeScript 21.5%, Python 15.3%, JavaScript 9.6%, Go 6.7%, Java 6.7%.
- **Spikes detected in streaming:** 99 repos that took off against their 24-h average (the largest,
  `databuddy-analytics/Databuddy`: 246 stars in one hour vs. 2.1 per hour, 118x) and 241 5-min windows with z ≥ 3, mostly
  `ReleaseEvent` (bursts of automated releases of up to 629 in 5 min, z = 15.8).
- **Gap in the source:** on Sep 18 between 16:05 and 16:20 UTC, GH Archive has only 147 events (vs. ~13,000 every 5 min). It is
  an outage on GitHub's/GH Archive's side, not the pipeline's: the complete hours have their ~160,000 events and the pipeline
  processed them all.

![Trending repos](reports/figures/repos_tendencia.png)
![Languages](reports/figures/lenguajes.png)
![Spikes](reports/figures/actividad_5min_picos.png)

Queries in [`sql/`](sql) and results in [`reports/consultas/`](reports/consultas).

### Real problems that appeared when running it

1. **A late event "outside the watermark" was not being dropped.** The test expected an event 59 min older than the maximum to
   be dropped and it was not. Since Spark 3.4, each micro-batch filters late events with the **previous batch's** watermark and
   evicts state with the current one. The test now pins that behavior with controlled batches, and it explains why in the main
   run only 475 of the 11,056 late events of 20–40 min were dropped: at 120x one gold batch (10 s + processing) covers 20–30 min
   of event time, so the effective tolerance was ~40–60 min. The benchmarks confirm it: with the same data, 366 late events were
   dropped at 60x, 59 at 600x and 0 at full speed (the faster the clock runs, the more event time each batch covers). In real
   time (factor 1) the tolerance would be ~10 min and a few seconds. For the same reason, gold freshness (~1 min) is mostly
   waiting: silver (20 s) + gold trigger (10 s) + one more batch until the watermark passes the end of the window.
2. **No evidence of the idempotent write.** The first crashes never landed between the Delta write and the checkpoint commit,
   and the record of the skip was being overwritten by the latencies. The logging was fixed, detection was added (Delta version
   before/after via `DeltaLog.update(False, Option.empty())`, because Py4J does not see Scala's default parameters), and
   deterministic **failure injection** was added.
3. **The producer died of out-of-memory at 31 min** (exit code 137): it kept the 10 M seen ids in a Python `set` (~900 MB in a
   768 MB container). It now uses an `array('q')` with 8 bytes per id (~90 MB).
4. **Spark was brushing against its memory limit** (3.9 GB RSS with a 2 GB heap): RocksDB, direct buffers and malloc arenas
   live outside the heap. They were bounded (RocksDB `boundedMemoryUsage` at 512 MB, `-XX:MaxDirectMemorySize=512m`,
   `MALLOC_ARENA_MAX=2`) and the main run was repeated from scratch with a 4 GB container; it stabilized at ~3.6 GB without any
   OOM.
5. **The dashboard crashed** (`duckdb::OutOfMemoryException`): two sessions were aggregating the 5 M rows of `repos_hora` at
   the same time. DuckDB now has a `memory_limit` with spilling to disk, one cursor per query (the connection is not
   thread-safe) and the ranking filters the hours with stars first.
6. **MinIO no longer publishes images** (`minio/minio` does not exist on Docker Hub or quay.io since late 2025): it is built from
   the official source code in `docker/minio/Dockerfile`.

## Technical decisions

| Decision | Why | Alternative discarded |
|---|---|---|
| **Delta Lake** | `txnAppId`/`txnVersion` give idempotent writes from `foreachBatch`; pip package aligned with Spark 3.5 | Iceberg: needs a catalog (REST/Hive/Glue) for the same thing |
| **Redpanda** | Kafka API with no ZooKeeper or JVM, starts in seconds with 1 GB | Kafka + ZooKeeper/KRaft: more memory |
| **One driver with 5 queries** | shares the JVM and memory; each layer has its own checkpoint and can restart on its own | one `spark-submit` per layer: 3 JVMs in 8 GB |
| **Bronze → silver → gold chained through Delta** | each layer can be reprocessed from the previous one; bronze is the replayable source of truth | parse and aggregate in a single query from Kafka |
| **2-h watermark in silver and 10 min in gold** | silver only forgets old ids (a 30-min late event still enters the typed data); gold needs to close windows soon | a single watermark: either silver loses late events or gold takes 2 h to close |
| **`dropDuplicatesWithinWatermark`** | bounded state (each id lives 2 h); it does not require the duplicate to carry the same timestamp | `dropDuplicates`: unbounded state |
| **RocksDB as the state store** | off-heap state with *changelog checkpointing*; the hundreds of thousands of open keys in `repos_hora` and silver ids do not pressure the GC | HDFSBackedStateStore: all state on the heap |
| **Shrinking events in the producer** | 4.2 KB → 0.4 KB per event; 90% of the payload is unused | sending the full JSON: ~48 GB through the topic in 3 days |
| **Checkpoints on MinIO** | same as in the cloud (S3); they survive the container disappearing | local volume: faster but unlike production |
| **Latency measured with the Kafka timestamp** | `CreateTime` = publication time; the driver measures when it finishes writing to Delta | a custom timestamp in the message: pollutes the event |
| **Spikes inside `foreachBatch`** with history read from gold | window functions do not exist in streaming; the state lives in Delta and survives crashes | `mapGroupsWithState`: more code and opaque state |
| **DuckDB to query gold** | reads Delta on S3 with no cluster; the dashboard does not compete with Spark | Trino: one more service with 1–2 GB |

**Limitations.** It is a single node: the throughput figures hold for 4 cores and say nothing about a cluster. The accelerated
clock compresses event time, so gold freshness and late-event tolerance do not translate 1:1 to real time (see point 1 above).
The last windows of each run never close because no later events arrive to advance the watermark. The language is only known
for repos with pull request activity in the period. Bronze and silver are not compacted (`OPTIMIZE`): thousands of small
Parquet files remain.

## Structure

```
src/streaming_gh/          config · reducir · preparar · productor · spark_comun · transformaciones (pure logic)
                           pipeline (5 queries, idempotent foreachBatch, metrics) · verificar · consultas_oro · analizar
scripts/                   descargar_datos.py · crear_muestra.py · orquestar.py (resumable runs)
sql/                       7 business queries on gold (DuckDB)
dashboard/app.py           Streamlit + DuckDB
tests/                     27 tests: shrinking, producer, batch layers, watermark and dedup in streaming, pipeline, sample
docker/                    spark/Dockerfile (Python 3.11 + Java 17 + PySpark 3.5.3 + connectors) · minio/Dockerfile
docker-compose.yml         redpanda · redpanda-console · minio · minio-init · spark · productor · tareas · pruebas · dashboard
infra/terraform/aws/       MSK Serverless + EMR Serverless + S3 + Glue (reference, not applied)
reports/                   resultados.json · metricas/<run>/ · figures/ · consultas/ · capturas/ · terraform_validate.txt
data/muestra/              1,514 real raw events (emails anonymized) for tests and CI
docs/GUIA_PASO_A_PASO.md   how to run it, recovery, cloud and interview questions
```

## How to reproduce

Step by step in [docs/GUIA_PASO_A_PASO.md](docs/GUIA_PASO_A_PASO.md) (Spanish).

```powershell
python scripts\descargar_datos.py                                          # 6.2 GB, resumable
docker compose build
docker compose run --rm productor python -m streaming_gh.preparar          # ~5 min
docker compose run --rm pruebas                                            # 27 tests
python scripts\orquestar.py corrida --nombre principal --factor 120        # ~45 min
python scripts\orquestar.py recuperacion --repetir                         # ~10 min, 3 docker kill
python scripts\orquestar.py falla                                          # ~5 min
python scripts\orquestar.py benchmark --factores 60,600,0                  # ~15 min
docker compose run --rm tareas python -m streaming_gh.consultas_oro --corrida principal
docker compose run --rm tareas python -m streaming_gh.analizar
docker compose up -d dashboard                                             # http://localhost:8501
docker compose down
```

## Estimated cloud cost (AWS, not deployed)

An order-of-magnitude estimate for taking this design to AWS (`infra/terraform/aws/`: MSK Serverless + EMR Serverless + S3 +
Glue). **Nothing was deployed**: these are calculations with `us-east-1` list prices that should be confirmed in the
[AWS calculator](https://calculator.aws/) before deciding.

**Load assumptions** (taken from the measured runs): 11.4 M events in 3 days ≈ 3.8 M/day ≈ 44 events/s in real time; ~0.4 KB
per event after shrinking ≈ 1.5 GB/day ≈ 46 GB/month into the topic; 6 partitions; a single consumer (Spark). S3 storage:
2.8 GiB every 3 days (bronze + silver + gold + checkpoints) ≈ 28 GiB/month. EMR Serverless with 6 vCPU and 24 GB in total (1
driver of 2 vCPU/8 GB + 1 executor of 4 vCPU/16 GB).

**Prices used (approx.):** MSK Serverless 0.75 USD per cluster-hour + 0.0015 USD per partition-hour + 0.10 USD/GB in and
0.05 USD/GB out · Kinesis Data Streams with 1 provisioned *shard* 0.015 USD/hour + 0.014 USD per million PUT units · EMR
Serverless 0.0526 USD per vCPU-hour and 0.00578 USD per GB-hour · S3 0.023 USD/GB-month · Athena 5 USD/TB scanned · Glue Data
Catalog free under 1 M objects.

| Scenario | Streaming | Compute (EMR Serverless) | S3 + Glue + Athena + logs | Approx. total |
|---|---:|---:|---:|---:|
| **A. Reproducible demo**: one 3-day run at 120x (~1 h) | MSK ≈ 1.5 USD (1 h of cluster + 4.6 GB) | ≈ 0.5 USD (1 h × 0.45 USD/h) | < 0.5 USD | **≈ 2.5 USD per run** |
| **B. 24/7 production** with MSK Serverless | MSK ≈ 561 USD/month (730 h × 0.75 + partitions + traffic) | ≈ 332 USD/month (730 h × 0.45 USD/h) | ≈ 3 USD/month | **≈ 900 USD/month** |
| **C. 24/7 production** with Kinesis (1 *shard*) | Kinesis ≈ 13 USD/month | ≈ 332 USD/month | ≈ 3 USD/month | **≈ 350 USD/month** |
| **D. Hourly micro-batches** (`trigger(availableNow=True)`, ~8 min per run) with Kinesis | ≈ 13 USD/month | ≈ 44 USD/month (96 h × 0.45 USD/h) | ≈ 3 USD/month | **≈ 60 USD/month** |

Notes for deciding:

- **At 44 events/s the cost is driven by compute and the fixed cluster, not by volume.** MSK Serverless charges ~550 USD a
  month just for keeping the cluster running; this load fits in 1 Kinesis *shard* (1,000 records/s), 40 times cheaper.
- **Switching to Kinesis is not just a Terraform change:** the code reads from Kafka (`readStream.format("kafka")`) and the
  Kinesis connector for Spark would be needed; that is why the reference Terraform keeps MSK.
- **If minutes of latency are enough, D is the sensible option** (≈ 6 times cheaper than C): the measured 12–30 s low latency is
  lost, but idempotency and deduplication are kept.
- **Not included:** cross-zone or Internet transfer, NAT gateway (≈ 33 USD/month per gateway if the private subnets need it),
  KMS, or the dashboard (Streamlit on App Runner ≈ 5–25 USD/month).

## Data source and license

| Source | What is used | License |
|---|---|---|
| [GH Archive](https://www.gharchive.org/) (`https://data.gharchive.org/YYYY-MM-DD-H.json.gz`) | public GitHub events from September 16 to 18, 2025, 72 hourly files | The GH Archive project is open source ([MIT](https://github.com/igrigorik/gharchive.org/blob/master/LICENSE.md)); the events are public data from the [GitHub API](https://docs.github.com/en/rest/activity/events), subject to its [terms](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service) |

September 2025 was chosen because since Oct 7, 2025 GitHub trims the payloads of the events API (no commits or `pull_request`
object), which loses the repository's language.

**License.** The **code** in this repository is MIT ([LICENSE](LICENSE)). The **data** are not: they keep the license and
terms of their source, those in the table above. The test sample `data/muestra/` contains real public GH Archive events whose
commit emails were replaced with a hash (`u…@ejemplo.invalid`, see `scripts/crear_muestra.py`); GitHub usernames, which are
public, are kept.
