🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# ☁️ Ecuador weather API on Kubernetes · FastAPI, Helm and observability

![Python](https://img.shields.io/badge/Python-3.12-3776AB) ![Kubernetes](https://img.shields.io/badge/Kubernetes-kind%20v1.34-326CE5) ![Helm](https://img.shields.io/badge/Helm-3.19-0F1689) ![Tests](https://img.shields.io/badge/pytest-21%20passed-success)

A FastAPI service and a Streamlit app to query **4,392 daily weather observations** for **12 cities in Ecuador** during 2024,
deployed on a local **kind** cluster with Helm, Ingress, HPA, metrics-server, Prometheus and Grafana. Everything below was
actually run on Docker Desktop (Windows, 16 GB for the engine): the figures come from `reports/` and no cloud infrastructure
is created.

## Measured results

### Horizontal scaling: 1 replica vs. 4 and HPA

A **Locust Job inside the cluster** (not `kubectl port-forward`) with 50 concurrent users and a 3/7 `/indicadores/{ciudad}`,
3/7 `/clima` (random city and date) and 1/7 `/ciudades` mix. Each API pod has a CPU `request` of 200m and a `limit` of 500m.

| Scenario | Duration | Requests | Errors | Requests/s | p50 | p95 | p99 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 fixed replica | 120 s | 8,237 | 0 | 68.5 | 720 ms | 970 ms | 1,100 ms |
| 4 fixed replicas | 120 s | 57,172 | 0 | 476.3 | 70 ms | 140 ms | 160 ms |
| HPA 1→4, traffic to the Service (ClusterIP) | 300 s | 39,658 | 0 | 132.2 | 350 ms | 460 ms | 500 ms |
| HPA 1→4, traffic through ingress-nginx | 300 s | 109,115 | 0 | 363.7 | 27 ms | 370 ms | 460 ms |

Source: [`reports/carga_cluster_resumen.csv`](reports/carga_cluster_resumen.csv) and
[`reports/carga_cluster.json`](reports/carga_cluster.json) (includes the per-endpoint detail).

![Scenario comparison](reports/figures/03_carga_cluster_comparacion.png)

**Reading:**

- With 4 fixed replicas, throughput is 7 times that of a single one. That single pod spends 100% of its CFS periods throttled
  at its 500m limit, and the queues blow up latency.
- **Finding:** with the HPA and traffic going straight to the Service, the cluster reached 4 replicas, but throughput barely
  changed. kube-proxy balances per **connection**, and the Locust users (keep-alive) opened all their connections while only
  one pod existed. Grafana shows one pod at 0.5 cores and three near zero. The HPA saw ~63% on average, above target, and kept
  4 replicas that did not help.
- Through **ingress-nginx**, which balances every request across the Endpoints, all four pods worked (465–500m each with
  `kubectl top`) and steady-state throughput rose to ~400 requests/s.

**Scaling time** (HPA and Deployment sampled every 2 s;
[`reports/carga_cluster_hpa-ingress_muestras.csv`](reports/carga_cluster_hpa-ingress_muestras.csv)):

| Run | First scale-up decision | 4 replicas ready | Scale-downs during load | End of load to 1 replica |
|---|---:|---:|---:|---:|
| HPA via ClusterIP | 23.3 s | 44.4 s | 0 | 129.1 s |
| HPA via Ingress | 22.5 s | 43.6 s | 0 | 144.2 s |

![Scaling with HPA](reports/figures/04_hpa_escalado.png)

**Steady-state latency** (from second 60 to the end, with scaling already finished), measured with the Prometheus histogram.
Locust's history percentiles are cumulative from the start, so in the HPA runs they carry the first minute with one saturated
pod.

| Scenario | Requests/s | p50 | p95 | p99 |
|---|---:|---:|---:|---:|
| 1 fixed replica | 76.0 | 449 ms | 940 ms | 992 ms |
| 4 fixed replicas | 522.2 | 44 ms | 108 ms | 142 ms |
| HPA via ClusterIP | 134.5 | 289 ms | 479 ms | 496 ms |
| HPA via Ingress | 399.5 | 18 ms | 372 ms | 478 ms |

Source: [`reports/carga_cluster_regimen.csv`](reports/carga_cluster_regimen.csv). Through Ingress the median drops to 18 ms,
but the tail stays at ~370 ms. Requests were split almost exactly (~23,800 per pod), but throttling was not: one pod spent 99%
of its CFS periods throttled (p95 of 470 ms) vs. 48–78% for the others. With all four pods at their limit, any CPU imbalance
shows in the tail. More replicas or a higher limit would soften it; here the maximum of 4 replicas is deliberate so as not to
exhaust the laptop.

### Zero-downtime update and rollback

While a Locust Job was running (30 users, 150 s, traffic **straight to the Service**, the toughest case because there are no
Ingress retries), a `helm upgrade` moved the image from 1.0.0 to 1.0.1 with 2 replicas, `maxSurge: 1` and
`maxUnavailable: 0`. Then a `helm rollback` to the previous revision. The served version was checked with `/salud` before,
between and after both steps.

| Run | Requests | Errors | Requests/s | p95 | Upgrade | Rollback |
|---|---:|---:|---:|---:|---:|---:|
| No draining: preStop with only `sleep 5` | 37,165 | **14** (`ConnectionResetError`) | 247.7 | 170 ms | 14.9 s | 14.5 s |
| With draining in the preStop | 39,842 | **0** | 265.5 | 180 ms | 16.8 s | 16.4 s |

Sources: [`reports/rolling_update.json`](reports/rolling_update.json),
[`reports/rolling_helm_history.json`](reports/rolling_helm_history.json) (revision 5: "Rollback to 3") and, for the run
without draining, [`reports/rolling_update_sin_drenaje.json`](reports/rolling_update_sin_drenaje.json) with its
`rolling_sin_drenaje_*.csv` files.

**Why it failed without draining.** `maxUnavailable: 0` and the readiness probe guarantee there are always ready pods, but
removing a pod from the Endpoints only affects **new** connections. Already-open keep-alive connections kept reaching the old
pod. On SIGTERM, Uvicorn closed them, and clients that were sending at that moment got `Connection reset by peer`: 10 errors
during the upgrade and 4 during the rollback.

**The fix.** The `preStop` calls `POST /drenar` (only accepted from 127.0.0.1) and waits 10 s. From then on every response
carries `Connection: close` and `/listo` returns 503, so clients open new connections to the live pods before the SIGTERM.
Uvicorn starts with `--timeout-graceful-shutdown 10` and `terminationGracePeriodSeconds` is 30, more than draining and
shutdown together. A client that sends nothing during those 10 s could still see a close: the fix narrows the window, it does
not eliminate it in theory.

![Rolling update and rollback](reports/figures/05_rolling_update.png)

![Grafana during the rolling update](reports/figures/07_grafana_rolling.png)

Grafana shows the new pods appearing in the CPU panel (each line is a pod) while available replicas stay at 2 and 5xx errors
at 0.

### Observability: Prometheus and Grafana

- Prometheus scrapes `/metricas` through the chart's `ServiceMonitor`. kube-state-metrics provides replicas and HPA status.
- The dashboard in Git, [`monitoreo/dashboard-clima.json`](monitoreo/dashboard-clima.json), is loaded by the Grafana
  sidecar. It shows requests/s per endpoint, p50/p95, available and desired replicas, CPU per pod, 5xx errors and the
  utilization the HPA sees vs. its target.
- **Histogram buckets:** the defaults in `prometheus-fastapi-instrumentator` are 0.1 / 0.5 / 1 s, and with responses of a few
  milliseconds the Prometheus p95 was meaningless. Buckets from 5 ms to 2.5 s are used. With them, the Prometheus p95 is within
  19 ms of what Locust measures in all four scenarios
  ([`reports/p95_prometheus_vs_locust.csv`](reports/p95_prometheus_vs_locust.csv)).

| Scenario | p95 Locust (client) | p95 Prometheus (server) |
|---|---:|---:|
| 1 fixed replica | 970 ms | 961 ms |
| 4 fixed replicas | 140 ms | 123 ms |
| HPA via ClusterIP | 460 ms | 479 ms |
| HPA via Ingress | 370 ms | 384 ms |

The screenshot shows the HPA runs. Until 23:30 traffic goes to the Service: 4 replicas, but only one pod using CPU. After that
it goes through Ingress, with all four pods at ~0.5 cores.

![Grafana during the HPA runs](reports/figures/06_grafana_durante_carga.png)

### Data

| Metric | Result |
|---|---:|
| Rows | 4,392 |
| Cities | 12 |
| Period | Jan 1, 2024 → Dec 31, 2024 (366 days per city) |
| Nulls / city-date duplicates | 0 / 0 |
| Warmest city on average | Guayaquil · 26.15 °C |
| Highest accumulated rainfall | Nueva Loja · 3,266.8 mm |

These figures come from [`reports/resultados_datos.json`](reports/resultados_datos.json) and from the Parquet file generated
from Open-Meteo.

![Mean temperature by city](reports/figures/01_temperatura_media.png)

The local baseline without a container (Uvicorn, 50 users, 30 s: 410.64 requests/s, p95 of 110 ms) is kept in
[`reports/carga_local.json`](reports/carga_local.json). It is not comparable with kind: it had no CPU limit and used a different
endpoint mix, without `/clima`.

## Architecture

```mermaid
flowchart LR
    O[Open-Meteo Archive API] --> D[Resumable download]
    D --> P[(Parquet 4,392 rows)]
    P --> A[FastAPI · pods 1 to 4]
    I[ingress-nginx · /api] --> A
    S[Service ClusterIP] --> A
    W[Streamlit] --> S
    U[User] -->|NodePort 8080| W
    U -->|8081 Host clima.local| I
    H[HPA · CPU 60% of 200m] --> A
    MS[metrics-server v0.8.1] --> H
    SM[ServiceMonitor] --> PR[Prometheus]
    KSM[kube-state-metrics] --> PR
    PR --> G[Grafana dashboard]
    L[Locust Job] --> S
    L --> I
```

## API and operations

- `GET /salud`: liveness with no dependencies; also returns the deployed version.
- `GET /listo`: readiness; requires the Parquet file to be readable and returns 503 while the pod drains.
- `GET /ciudades`: sorted catalog.
- `GET /clima?ciudad=Quito&fecha=2024-01-01`: daily observation (422 with invalid parameters, 404 if there is no data).
- `GET /indicadores/{ciudad}`: annual summary.
- `GET /metricas`: Prometheus counters and histograms.
- `POST /drenar`: only from 127.0.0.1; called by the preStop.

Multi-stage images with Python 3.12 slim, an unprivileged user, no capabilities and an API with a read-only filesystem.

## Decisions and limitations

| Decision | Reason and limit |
|---|---|
| HPA at 60% of a 200m request | Measured: ~4.2 ms of CPU per request, so 200m ≈ 47 requests/s per pod. At rest a pod uses 3m (1–2%): probes and scraping do not trigger scaling. A 50% target on a 50m request (25m) was crossed by any burst. |
| HPA `behavior` | Scales up to double every 15 s and down at most one pod every 30 s after 60 s of stabilization. Measured: 0 scale-downs during load and back to 1 replica in 129–144 s. |
| No `replicas` in the Deployment when there is an HPA | Otherwise every `helm upgrade` would reset it to 1 replica in the middle of the load. |
| Draining in the preStop | Without it, the rolling update gave 14 connection errors; with it, 0 in 39,842 requests. |
| Probes with a 2–3 s timeout | With CPU throttled, the default 1 s timeout restarted healthy pods. |
| Parquet inside the image | A self-contained demo; for changing data, external storage would be used. |
| One Uvicorn worker per pod | Kubernetes scales simple, observable units; throughput depends on the requested CPU. |
| HPA on CPU | Available with metrics-server; latency or queue length would be better signals for irregular traffic. |
| Pinned versions | metrics-server v0.8.1, ingress-nginx v1.15.1, kube-prometheus-stack 92.13.1, kind v0.30.0 (Kubernetes v1.34.0), Locust 2.41.5. No `releases/latest`. |
| Slimmed-down monitoring | No Alertmanager, node-exporter or default rules ([`monitoreo/valores-kube-prometheus.yaml`](monitoreo/valores-kube-prometheus.yaml)); full cluster ≈ 2.5 GB. |
| Measured on a laptop | kind shares CPU with Windows and other processes: these are figures for this environment, one run per scenario, not production capacity. |

## Verification performed

| Check | Status |
|---|---|
| Real download and Parquet | OK · 4,392 rows, SHA-256 in `data/procesados/manifiesto.json` |
| Pytest | OK · 21 tests (API, `/clima`, draining, histogram and Streamlit app with `AppTest`) |
| Ruff | OK |
| `helm lint --strict` | OK · no warnings (the chart has an icon) |
| Images, kind, Ingress, metrics-server and chart | OK · `scripts/desplegar_kind.ps1`, all pods Ready |
| kube-prometheus-stack and dashboard | OK · targets `up`, dashboard loaded by the sidecar |
| In-cluster load and HPA | OK · 4 scenarios, 214,182 requests and 0 errors |
| Rolling update and `helm rollback` | OK · 0 errors in 39,842 requests (without draining: 14 in 37,165) |
| GitHub Actions CI | Updated, but not run locally: `act` is not installed. It runs on GitHub. |

The CI builds the images, creates a kind cluster, installs metrics-server with the same pinned version, installs the chart
**with the HPA enabled**, queries `/clima` from inside the cluster and waits for the HPA to receive CPU metrics.

## Reproduce

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python descargar_datos.py
pytest -q
python scripts\generar_reporte.py
.\scripts\descargar_herramientas.ps1
.\tools\helm.exe lint --strict charts\clima-ecuador
```

With Docker Desktop running:

```powershell
.\scripts\desplegar_kind.ps1       # images, kind, metrics-server, ingress-nginx and chart
.\scripts\instalar_monitoreo.ps1   # Prometheus, Grafana, ServiceMonitor and dashboard
.\scripts\prueba_carga.ps1         # 1 fixed, 4 fixed, HPA via ClusterIP and via Ingress (~25 min)
.\scripts\demostrar_rolling.ps1    # helm upgrade 1.0.0→1.0.1 and helm rollback under load
.\scripts\eliminar_cluster.ps1
```

## Path to EKS, GKE or AKS (estimated cost below)

The images would go to ECR, Artifact Registry or ACR, and workload identity, managed secrets, TLS, a managed Ingress or load
balancer (which also solves per-request balancing), external data, node autoscaling and alerts would be added. The manifests
contain no credentials and this project never performs that deployment.

## Estimated cloud cost (not deployed)

Order of magnitude for running this same design on a managed cluster. **Nothing was deployed**: these are calculations with list
prices (`us-east-1`, `us-central1` and US East, without discounts or free tier except where stated) that should be confirmed in
the [AWS](https://calculator.aws/), [Google Cloud](https://cloud.google.com/products/calculator) and
[Azure](https://azure.microsoft.com/pricing/calculator/) calculators.

**Assumptions** (taken from this project): the API requests 200m of CPU and 160 MiB per pod and scales from 1 to 4 replicas
(average of 2); Streamlit requests 25m and 128 MiB; ingress-nginx and metrics-server ≈ 0.2 vCPU in total; monitoring
(Prometheus + Grafana + operator + kube-state-metrics) ≈ 0.6 vCPU and 2.5 GiB, the same order of memory measured on kind. In
total ≈ 1.2 vCPU and 3.2 GiB requested on average, with peaks of ≈ 1.6 vCPU. One load balancer, one region, 730 h/month,
negligible egress and a 20 GB disk for Prometheus.

**Prices used (approx.):** EKS control plane 0.10 USD/h · `t3.medium` 0.0416 USD/h · ALB 0.0225 USD/h + ≈ 5 USD of LCU · NAT
Gateway 0.045 USD/h · EBS gp3 0.08 USD/GB-month · GKE Autopilot 0.0445 USD/vCPU-h and 0.0049 USD/GiB-h (the 0.10 USD/h
management fee is offset by the ≈ 74 USD monthly credit for one cluster per billing account) · AKS Free tier with no control
plane cost (the Standard tier with SLA adds ≈ 73 USD/month) · `Standard_B2s` VM 0.0416 USD/h · Azure standard load balancer
≈ 18 USD/month.

| Option | Control plane | Compute | Load balancer and network | Disks and registry | Approx. total |
|---|---:|---:|---:|---:|---:|
| **EKS** · 2 `t3.medium` nodes | 73 USD | 61 USD | ALB ≈ 22 USD + NAT ≈ 33 USD | ≈ 6 USD (EBS, ECR, logs) | **≈ 195 USD/month** (≈ 160 without NAT, with nodes in public subnets) |
| **GKE Autopilot** (you pay for what the pods request) | ≈ 0 USD (credit) | ≈ 50 USD | ≈ 18 USD | ≈ 3 USD | **≈ 70 USD/month** |
| **AKS** Free tier · 2 `Standard_B2s` nodes | 0 USD | 61 USD | ≈ 18 USD | ≈ 5 USD | **≈ 85 USD/month** |
| **Repeating the load tests** (≈ 3 h of cluster running, then destroyed) | — | — | — | — | **≈ 1 USD** on EKS, < 1 USD on GKE and AKS |

Notes for deciding:

- **Fixed costs dominate**, not traffic: with 4 fixed replicas the API served ≈ 476 requests/s, that is ≈ 1.2 billion a month,
  and still the cost does not change as long as they fit on the same nodes. On EKS the control plane, NAT and load balancer
  add up to more than the pods' compute.
- **GKE Autopilot is the cheapest option here** because the load is small and variable (the request is billed, not the whole
  node); when the load is high and constant, your own nodes with *committed use* or *savings plans* win.
- **Self-hosted monitoring is ≈ 80% of the requested memory.** With Amazon Managed Service for Prometheus or Google Managed
  Prometheus the cost depends on series and samples (tens of USD a month with this number of metrics), but that compute and
  disk are freed.
- **Not included:** egress to the Internet, container registry beyond a few cents, domain or certificates, or the CI tool.

## Source and license

Open-Meteo Historical Weather API, downloaded on Oct 22, 2026 for the full year 2024, `America/Guayaquil` time zone:
[documentation and CC BY 4.0 license](https://open-meteo.com/en/docs/historical-weather-api). The coordinates and the Parquet
hash are recorded in `data/procesados/manifiesto.json`.

**License.** The **code** in this repository is MIT ([LICENSE](LICENSE)). The **data** are not: they keep the license of their
source, cited above (Open-Meteo's CC BY 4.0).

Full operations and 13 interview questions are in [`docs/GUIA_PASO_A_PASO.md`](docs/GUIA_PASO_A_PASO.md) (Spanish).
