🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# 🌎 Serverless earthquake alerts · USGS → S3 → Lambda → DynamoDB → SNS

![Python](https://img.shields.io/badge/Python-3.12-3776AB) ![Terraform](https://img.shields.io/badge/Terraform-1.13-844FBA) ![Tests](https://img.shields.io/badge/pytest-20%20passed-success) ![Cloud](https://img.shields.io/badge/AWS-emulated%20with%20LocalStack-orange)

An event-driven pipeline that validates USGS GeoJSON, stores each earthquake exactly once and raises an alert for events of
magnitude **≥ 5** within **1,500 km** of the center of Ecuador. The AWS architecture is deployed with Terraform on
**LocalStack 4.8.1** in Docker; it needs no account, no real credentials and no cloud spend.

## Measured results (real integration on LocalStack)

Run on Oct 25, 2026 on Docker Desktop (Windows 11) with `scripts/medir_integracion.py`: each file is uploaded to S3, the
notification invokes the Lambda in its own container, which writes to DynamoDB and publishes to SNS; an SQS queue subscribed
to the topic receives the alerts. Real data: the `all_week` feed (2,080 earthquakes) and the FDSN query for Ecuador 2024 (100
earthquakes).

| Scenario | Received | Inserted | Duplicates avoided | To quarantine | Alerts in SQS |
|---|---:|---:|---:|---:|---:|
| Weekly feed, 1st delivery | 2,080 | 2,080 | 0 | 0 | 3 |
| Same file uploaded again | 2,080 | 0 | **2,080** | 0 | 0 |
| Ecuador 2024 with 5 injected errors | 100 | 95 | 0 | **5** | 5 |

| End-to-end latency (client clock) | n | p50 | p95 |
|---|---:|---:|---:|
| S3 → DynamoDB, warm Lambda | 30 | **72 ms** | **186 ms** |
| S3 → alert in SQS, warm Lambda | 30 | **165 ms** | **271 ms** |
| S3 → DynamoDB, cold start | 5 | 3,357 ms | 4,667 ms |
| S3 → alert in SQS, cold start | 5 | 3,458 ms | 4,645 ms |

- At the end of the three scenarios DynamoDB had **2,080 feed items** (plus Ecuador's 95): the conditional write absorbed the
  full repetition without creating a single duplicate or repeating alerts.
- The 2,080-event batch took **41.9 s** to be complete in DynamoDB (≈ 50 events/s with one `PutItem` per event). That is the
  cost of writing one at a time against an emulator; on AWS `BatchWriteItem` or queue-based batches would be used.
- A cold start costs **≈ 3.4 s** vs. **72 ms** warm: creating the Lambda container dominates latency. The cold start was
  forced by changing the function's configuration before each round.

Everything comes from [`reports/integracion_localstack.json`](reports/integracion_localstack.json), with every individual
measurement. [`reports/resultados.json`](reports/resultados.json) keeps the in-memory test (no network): the same logic
processes the feed in ~20 ms, so almost all the measured latency is infrastructure.

![End-to-end latencies](reports/figures/02_latencias_e2e.png)

| | |
|---|---|
| ![Cold vs. warm](reports/figures/03_frio_vs_caliente.png) | ![Event flow](reports/figures/04_flujo_eventos.png) |
| ![Latency per upload](reports/figures/06_latencia_por_subida.png) | ![USGS feed](reports/figures/01_feed_usgs.png) |

![Map of earthquakes and alerts](reports/figures/05_mapa_alertas.png)

## Architecture

```mermaid
flowchart LR
    U[USGS feed / FDSN] --> P[Resumable producer]
    P -->|entrada/*.geojson| S3[(Local S3)]
    S3 -->|ObjectCreated| L[Ingestion Lambda]
    L --> V{Valid per Pydantic}
    V -->|no| Q[cuarentena/*.errores.json]
    V -->|yes: conditional put| D[(DynamoDB)]
    D --> R{M ≥ 5 and distance ≤ 1,500 km}
    R -->|yes| N[SNS alertas-sismos]
    N --> C[SQS audit mailbox]
    R -->|no| F[End]
```

The DynamoDB key is `id_evento` and the write uses `attribute_not_exists(id_evento)`. S3 delivers events at least once; the
condition makes repeating the same file safe. Invalid records do not block the batch: their details go to `cuarentena/`.
Each invocation leaves a structured log (`resumen_lote`) with its counts.

## What it includes

- Pydantic validation of type, magnitude, dates, geometry and coordinates.
- Haversine distance with no external services and configurable thresholds.
- Small adapters for DynamoDB and SNS, separate from the pure logic.
- Producer `scripts/productor.py`: uploads a file once or, with `--cada N`, downloads the USGS feed every N minutes and uploads
  it with a new key (a network failure does not stop the loop; tested without network).
- Atomic, cached download of `all_hour`, `all_day`, `all_week` and a historical FDSN query for Ecuador in 2024.
- Terraform restricted by validation to `localhost`: S3, notification, Lambda, IAM, DynamoDB, SNS and SQS queue (with
  `.terraform.lock.hcl` in Git to pin the providers).
- 19 unit tests with no Internet and 1 integration test (`-m integracion`) against LocalStack that checks insertion, zero
  duplicates with two deliveries and quarantine.
- CI with Ruff, pytest, `terraform fmt/validate/apply` and LocalStack; Lambda package with vendored dependencies.

## Real bugs the integration found

1. **Wrongly injected endpoint.** Terraform passed `AWS_ENDPOINT_URL=http://localhost:4566` to the Lambda; inside its
   container `localhost` is the Lambda itself and every call to S3 failed. LocalStack already injects the correct endpoint, so
   the variable was removed.
2. **Quarantine that broke the batch.** Errors from Pydantic's custom validators keep a `ValueError` in `ctx`; `json.dumps`
   failed and the Lambda ended in error after inserting the valid records. It is now serialized without `ctx`, and there is a
   unit test for that case.
3. **Short timeout.** The weekly feed takes 40–55 s on the emulator; with 30 s the Lambda would have timed out and S3 would
   have retried it. It now has 120 s.

## Reproduction

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python descargar_datos.py
$env:PYTHONPATH='src'
pytest -q -m "not integracion"
python scripts\ejecutar_demo.py
```

Producer against LocalStack (with the stack running): a single upload or a periodic download of the last-hour feed.

```powershell
python scripts\productor.py                    # uploads data\raw\usgs_hora.geojson once
python scripts\productor.py --cada 5           # downloads all_hour every 5 min and uploads it (Ctrl+C to stop)
python scripts\productor.py --cada 5 --feed dia --iteraciones 12
```

With Docker Desktop running, `scripts\verificar_localstack.ps1` starts LocalStack, packages the Lambda, applies Terraform
**only to `localhost:4566`** with `test/test` credentials, and runs the integration test, the measurement and the figures.
Afterwards everything is released with `docker compose down -v`.

## Cost estimate on real AWS

The estimate in [`reports/costos_aws.json`](reports/costos_aws.json) assumes, in `us-east-1`: one file every five minutes
(8,640 invocations/month), 10 new events per file, a 256 MB Lambda running 200 ms (invocations for small files recorded a
median of 74 ms in the emulated Lambda's `REPORT` lines, n = 49, so the assumption is conservative), 0.3 GB in S3 and 10 SNS
alerts a month. The indicative total is **USD 0.12/month before the free tier** and approximately **USD 0.00 within the free
quotas**. It is not a quote: the region, payload size, retention and SNS channel change the value. Prices checked on Oct 22,
2026: [Lambda](https://aws.amazon.com/lambda/pricing/), [S3](https://aws.amazon.com/s3/pricing/),
[DynamoDB](https://aws.amazon.com/dynamodb/pricing/) and [SNS](https://aws.amazon.com/sns/pricing/).

## Decisions and limitations

| Decision | Reason and limit |
|---|---|
| Pure logic + adapters | Fast tests without an emulator; the integration checked the wiring and found two bugs. |
| DynamoDB `PAY_PER_REQUEST` | Suitable for irregular traffic; a sustained storm may cost more than provisioned capacity. |
| Geographic threshold by the country's center | Transparent and cheap, but a border/polygon would be more accurate for "near Ecuador". |
| **A single Lambda** that validates, stores and publishes to SNS, instead of a separate alert Lambda | A scope decision. The classic split (DynamoDB Streams → alert Lambda) gives independent retries and scaling, but at this volume (≈ 10 new events per file, a few alerts a week) it adds a Streams flow, another function, another IAM role and another error queue without solving a real problem. The alert only goes out when the conditional write inserted a **new** event: a repeated file does not alert (verified: 0 alerts on the second delivery). **Known limit:** if SNS fails right after the `PutItem`, the Lambda ends in error, S3 retries the file and that event already shows as a duplicate, so its alert is lost (*at-most-once* delivery for the alert; ingestion is exactly-once). With more volume or with critical alerts, it would be split with Streams or with SQS in front of an alert Lambda, with a DLQ. |
| One conditional `PutItem` per event | Simple idempotency; at 2,080 events it costs ~42 s on the emulator. With more volume: batches or SQS. |
| Latency with the client clock | It measures what a consumer experiences, but polling gives ~±100 ms of resolution; on AWS, X-Ray traces would be used. |
| LocalStack | Avoids spend and credentials; it does not reproduce AWS IAM, limits, latencies or regional failures. The absolute timings are the emulator's on Docker Desktop, not AWS's. |

## Source and license

**License.** The **code** in this repository is MIT ([LICENSE](LICENSE)). The **data** are not: they keep the license of their
source, cited below (US Government public domain).

- USGS Earthquake Hazards Program: [GeoJSON feeds](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php) and the
  [FDSN API](https://earthquake.usgs.gov/fdsnws/event/1/). US Government data in the public domain; download recorded on Oct
  22, 2026 with URL, bytes and SHA-256 in `data/raw/manifiesto_descarga.json`.

The full guide, LocalStack operation and 12 interview questions with answers are in
[`docs/GUIA_PASO_A_PASO.md`](docs/GUIA_PASO_A_PASO.md) (Spanish).
