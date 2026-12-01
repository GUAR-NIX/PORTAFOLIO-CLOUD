🇪🇸 **Español** · 🇺🇸 [English](README.md)

# Portafolio de ingeniería de datos y cloud

Once proyectos independientes: una plataforma de datos automatizada, captura de cambios, un almacén bitemporal, pruebas de
corrección y de rendimiento de lakehouse, streaming, orquestación, un lakehouse, un stack por activos, serverless y
Kubernetes. Cada uno tiene código, pruebas, un flujo de CI y resultados medidos en una ejecución real.

| Resultado medido | Proyecto | Evidencia |
|---|---|---|
| **20 de 20** tasas oficiales reproducidas, verificadas por un pipeline semanal programado con 37 tests de dbt y publicación auditada | [Observatorio laboral del Ecuador](observatorio-laboral-ec/README.es.md) | [Ejecuciones](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/observatorio-laboral-ec-pipeline.yml) |
| AUC **0,98 offline pero 0,50 en producción** con un join ingenuo; **0,65 en ambos** con un join bitemporal | [Almacén bitemporal](almacen-bitemporal/README.es.md) | [Fuga](almacen-bitemporal/reports/fuga.json) · [escala](almacen-bitemporal/reports/escala.json) |
| **0 anomalías** en 21.466 versiones de Delta Lake revisadas una a una con 434 procesos matados | [ACID de Delta Lake bajo fuego](delta-acid-concurrencia/README.es.md) | [Campañas](delta-acid-concurrencia/reports/campanas.json) |
| **0 filas distintas** de PostgreSQL tras 167.793 cambios en vivo y 9 fallos provocados | [CDC de Wikipedia en vivo](cdc-wikipedia-delta/README.es.md) | [Verificación](cdc-wikipedia-delta/reports/verificacion.json) · [incidentes](cdc-wikipedia-delta/reports/incidentes.json) |
| **22 de 22** consultas TPC-H con sumas de control idénticas en 32 combinaciones de diseño y motor | [Laboratorio de rendimiento de lakehouse](laboratorio-rendimiento-lakehouse/README.es.md) | [Resultados](laboratorio-rendimiento-lakehouse/reports/resultados.json) |
| **0 duplicados y 0 perdidos** en bronce y plata tras 3 `docker kill` (2,9 millones de mensajes); corrida principal con 11,4 millones de eventos | [Streaming de la actividad de GitHub](streaming-github-redpanda-spark/README.es.md) | [Recuperación](streaming-github-redpanda-spark/reports/metricas/recuperacion/verificacion.json) · [corrida principal](streaming-github-redpanda-spark/reports/metricas/principal/verificacion.json) |
| **410** ejecuciones de backfill y 6.405 controles de calidad registrados | [Ingesta programada con Airflow](airflow-apis-postgres/README.es.md) | [Resultados](airflow-apis-postgres/reports/resultados.json) |
| **3 de 7** controles fallan en un día defectuoso y `main` no cambia (write-audit-publish) | [Lakehouse](lakehouse-iceberg-trino-nessie/README.es.md) | [Ramas](lakehouse-iceberg-trino-nessie/reports/iceberg/05_ramas_nessie.json) |
| **0 errores en 39.842 solicitudes** durante una actualización progresiva | [API de clima en Kubernetes](kubernetes-api-clima/README.es.md) | [Actualización](kubernetes-api-clima/reports/rolling_update.json) |

## Por dónde empezar

| Si buscas… | Ve a |
|---|---|
| **Ingeniería de datos** | [Observatorio](observatorio-laboral-ec/README.es.md): dbt y pipeline semanal · [CDC](cdc-wikipedia-delta/README.es.md): replicación lógica a Delta · [Bitemporal](almacen-bitemporal/README.es.md): datos tardíos y joins point-in-time · [Pruebas ACID](delta-acid-concurrencia/README.es.md) · [Laboratorio de rendimiento](laboratorio-rendimiento-lakehouse/README.es.md): disposiciones de TPC-H · [Streaming](streaming-github-redpanda-spark/README.es.md): Spark y Delta · [Airflow](airflow-apis-postgres/README.es.md): backfills y calidad |
| **Cloud y DevOps** | [Kubernetes](kubernetes-api-clima/README.es.md): Helm, HPA, Prometheus · [Serverless](serverless-sismos-localstack/README.es.md): Terraform, Lambda, LocalStack |
| **Una demo en vivo** | [App del Observatorio laboral del Ecuador](https://observatorio-laboral-ec.streamlit.app) ([proyecto](observatorio-laboral-ec/README.es.md)) |
| **CI y automatización** | [Flujos](.github/workflows) · [ejecuciones](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions) |
| **Infraestructura como código** | [AWS serverless](serverless-sismos-localstack/terraform) · [AWS lakehouse](lakehouse-iceberg-trino-nessie/terraform/aws) · [AWS streaming](streaming-github-redpanda-spark/infra/terraform/aws) · [GCP](modern-data-stack-dagster-dbt/terraform/gcp) |
| **Decisiones de diseño** | [ADR del observatorio](observatorio-laboral-ec/docs/adr) y la sección de decisiones de cada README |

## Proyectos

| Proyecto | Qué es | CI | Pruebas |
|---|---|---|---|
| [Observatorio laboral del Ecuador](observatorio-laboral-ec/README.es.md) (destacado) | Microdatos de la encuesta a PostgreSQL, dbt, una API en contenedor, una app pública y un monitor de deriva | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/observatorio-laboral-ec.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/observatorio-laboral-ec.yml) | [pruebas](observatorio-laboral-ec/tests) |
| [Almacén bitemporal](almacen-bitemporal/README.es.md) | Historia bitemporal incremental demostrada igual a la reconstrucción completa con pruebas por propiedades, y joins point-in-time que no filtran el futuro | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/almacen-bitemporal.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/almacen-bitemporal.yml) | [pruebas](almacen-bitemporal/tests) |
| [ACID de Delta Lake bajo fuego](delta-acid-concurrencia/README.es.md) | Escritores concurrentes, compactación y procesos matados contra Delta Lake, con un verificador versión por versión y controles positivos | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/delta-acid-concurrencia.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/delta-acid-concurrencia.yml) | [pruebas](delta-acid-concurrencia/tests) |
| [Laboratorio de rendimiento de lakehouse](laboratorio-rendimiento-lakehouse/README.es.md) | TPC-H SF10 escrito de 11 maneras (Parquet y Delta) y consultado con DuckDB y DataFusion, con sumas de control y bytes leídos | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/laboratorio-rendimiento-lakehouse.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/laboratorio-rendimiento-lakehouse.yml) | [pruebas](laboratorio-rendimiento-lakehouse/tests) |
| [CDC de Wikipedia en vivo](cdc-wikipedia-delta/README.es.md) | Replicación lógica de PostgreSQL a Delta Lake con un decodificador escrito desde cero, exactamente una vez, con caídas provocadas durante una captura en vivo | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/cdc-wikipedia-delta.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/cdc-wikipedia-delta.yml) | [pruebas](cdc-wikipedia-delta/tests) |
| [Streaming de la actividad de GitHub](streaming-github-redpanda-spark/README.es.md) | Redpanda, Spark Structured Streaming y Delta Lake, exactamente una vez | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/streaming-github-redpanda-spark.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/streaming-github-redpanda-spark.yml) | [pruebas](streaming-github-redpanda-spark/tests) |
| [Ingesta programada con Airflow](airflow-apis-postgres/README.es.md) | Tres DAG de Airflow 3.3 cargan el clima de 13 ciudades y 10 indicadores del Banco Mundial en PostgreSQL, con controles de calidad que detienen el DAG | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/airflow-apis-postgres.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/airflow-apis-postgres.yml) | [pruebas](airflow-apis-postgres/tests) |
| [Lakehouse con Iceberg, Trino y Nessie](lakehouse-iceberg-trino-nessie/README.es.md) | Time travel, evolución de esquema y de particiones, compactación y write-audit-publish con ramas | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/lakehouse-iceberg-trino-nessie.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/lakehouse-iceberg-trino-nessie.yml) | [pruebas](lakehouse-iceberg-trino-nessie/tests) |
| [Stack de datos con Dagster y dbt](modern-data-stack-dagster-dbt/README.es.md) | Pipeline por activos sobre 177,5 millones de observaciones diarias de unas 45.000 estaciones meteorológicas | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/modern-data-stack-dagster-dbt.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/modern-data-stack-dagster-dbt.yml) | [pruebas](modern-data-stack-dagster-dbt/tests) |
| [Alertas serverless de sismos](serverless-sismos-localstack/README.es.md) | S3, Lambda, DynamoDB y SNS desplegados con Terraform sobre LocalStack, con escrituras idempotentes | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/serverless-sismos-localstack.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/serverless-sismos-localstack.yml) | [pruebas](serverless-sismos-localstack/tests) |
| [API de clima en Kubernetes](kubernetes-api-clima/README.es.md) | FastAPI y Streamlit en un clúster kind local con Helm, Ingress, HPA, Prometheus y Grafana, con pruebas de carga medidas | [![CI](https://img.shields.io/github/actions/workflow/status/GUAR-NIX/PORTAFOLIO-CLOUD/kubernetes-api-clima.yml?branch=main&label=CI)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/kubernetes-api-clima.yml) | [pruebas](kubernetes-api-clima/tests) |

## Qué se desplegó y qué no

- **Público:** la app del observatorio, su tablero y su pipeline semanal programado, en capas gratuitas de la nube.
- **Local o emulado:** todo lo demás corre en Docker, kind, LocalStack o un PostgreSQL local. El Terraform para AWS y GCP de
  los proyectos de lakehouse, streaming y Dagster se valida en la CI y nunca se aplicó; las cifras de costo son estimaciones.
- Las cifras de carga y latencia salen de un portátil y no son capacidad de producción.

## Cómo usar este repositorio

```bash
git clone https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD.git
cd PORTAFOLIO-CLOUD/<proyecto>
```

Cada proyecto tiene su README completo en inglés (`README.md`) y en español (`README.es.md`); las guías paso a paso en
`docs/GUIA_PASO_A_PASO.md` están en español. Los datos crudos no se guardan en Git: cada proyecto trae un script que los
descarga desde la fuente oficial. Los archivos grandes (el modelo publicado del observatorio y el archivo de Power BI) son
adjuntos del [Release `artifacts-v1`](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/releases/tag/artifacts-v1), listados con su
SHA-256 en [`artifacts.json`](artifacts.json) y se descargan con `python scripts/artifacts.py fetch`.

## Historial del repositorio

Los seis primeros proyectos (Airflow, Kubernetes, lakehouse, Dagster, serverless y streaming) los trabajé en local, en
mi computadora, y los publiqué juntos en un primer commit el 8 de noviembre de 2026, así que su historial empieza ahí.
El [observatorio laboral](observatorio-laboral-ec/README.es.md) se construyó en este repositorio con un commit por fase
([historial](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/commits/main/observatorio-laboral-ec)).

## Autor

**Erick Guarnizo** · [LinkedIn](https://www.linkedin.com/in/erick-g-571a7b3b4) · [Perfil de GitHub](https://github.com/GUAR-NIX)

## Licencia

El código está bajo licencia [MIT](LICENSE). Los datos de cada proyecto conservan la licencia de su fuente, indicada en su
README.
