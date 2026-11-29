🇪🇸 **Español** · 🇺🇸 [English (summary)](README.md)

# Laboratorio de rendimiento de formatos de lakehouse · TPC-H SF10 · Parquet vs Delta Lake · DuckDB + DataFusion

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/laboratorio-rendimiento-lakehouse.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/laboratorio-rendimiento-lakehouse.yml)

¿Cuánto cambia el tiempo de una consulta según **cómo están guardados** los datos? Este laboratorio genera TPC-H
SF10 (86,6 millones de filas) con DuckDB, lo escribe de **11 maneras** —compresión, tamaño de grupo de filas, tamaño
de archivo, orden, particionado, Z-order, Parquet plano o Delta Lake— y ejecuta las **22 consultas TPC-H sin
cambios** con **dos motores** (DuckDB 2.0.1 y Apache DataFusion 55). Antes de comparar un solo tiempo, comprueba
que **cada consulta devuelve exactamente lo mismo** en las 32 combinaciones (sumas de control), y además del tiempo
registra **cuántos bytes, archivos y grupos de filas** leyó cada motor.

| | |
|---|---|
| **Datos** | TPC-H SF10 generado con `dbgen` de DuckDB en 20 s: 86,6 millones de filas, 2,2 GB en Parquet zstd |
| **Campaña** | 11 variantes × 2 motores (Delta leído de 2 maneras) + 2 controles = **32 combinaciones**, 3.520 ejecuciones cronometradas, 62 min |
| **Corrección** | **22/22 consultas con la misma suma de control** en las 32 combinaciones y en todas las repeticiones (0 discrepancias) |
| **Referencia** (`pq_base`) | 22 consultas: DuckDB **10,65 s** (IC95 10,50–11,17) · DataFusion **9,83 s** (IC95 9,75–9,93) |
| **Ordenar por fecha** | Q6 lee **47 MB en vez de 390 MB** (DuckDB) y 41 en vez de 357 MB (DataFusion); Q6 pasa de 0,30 a 0,09 s y de 0,13 a 0,045 s |
| **…con un costo** | el mismo orden hace **Q18 7,8x más lenta en DuckDB** (0,98 → 7,72 s): el orden original por clave de pedido favorecía sus joins |
| **Peores decisiones** | grupos de 16.384 filas: **3,3x** el tiempo total en DuckDB (IC95 3,1–3,5); archivos de 8 MB: **1,9x** en DuckDB, sin efecto en DataFusion |
| **Delta vs Parquet** | en DuckDB, 3,0x; casi todo es el **escritor**: los archivos de delta-rs leídos como Parquet plano ya cuestan 2,7x (22 % más bytes, diccionario en todas las columnas) |
| **Hallazgo** | DataFusion con el proveedor Delta de delta-rs 1.7.0 (FFI) **no poda**: Q6 sobre `delta_ordenado` lee 373 MB y 491/491 grupos de filas; los mismos archivos como Parquet, 57 MB. `delta_scan` de DuckDB sí: abre 2 de 8 archivos |
| **Ruido** | `pq_base` repetido al final: 0,85x (DuckDB) y 1,23x (DataFusion) del inicio → solo se dan por concluyentes los efectos de más de ~25 % |
| **Pruebas** | 11 pruebas pytest con SF 0.01 (~10 s) + CI que reconstruye el resumen desde las mediciones versionadas |

![Efecto de cada decisión](reports/figures/efectos_tiempo_total.png)

Tablero autónomo con el detalle de cada consulta y combinación: [reports/tablero.html](reports/tablero.html)
(descargarlo y abrirlo en el navegador; tiene modo oscuro).

## Qué se mide y cómo

```mermaid
flowchart LR
    G["DuckDB dbgen<br/>TPC-H SF10<br/>86,6 M filas"] --> P["7 variantes Parquet<br/>(COPY de DuckDB)"]
    G --> D["4 variantes Delta Lake<br/>(delta-rs 1.7.0)"]
    P --> M1["DuckDB 2.0.1<br/>read_parquet"]
    P --> M2["DataFusion 55<br/>ListingTable"]
    D --> M3["DuckDB delta_scan<br/>/ como Parquet"]
    D --> M4["DataFusion + proveedor delta-rs (FFI)<br/>/ como Parquet"]
    M1 & M2 & M3 & M4 --> S["sumas de control ✔<br/>tiempos · bytes · grupos de filas"]
    S --> R["resultados.json<br/>figuras · tablero.html"]
```

**Un factor por variante.** Cada variante cambia una sola cosa frente a su base, con los dos escritores ajustados
igual (zstd nivel 3, 122.880 filas por grupo, archivos de ~256 MB):

| Variante | Qué cambia | Archivos | Tamaño | Escritura |
|---|---|---:|---:|---:|
| `pq_base` | referencia: Parquet de DuckDB, zstd, orden de dbgen (por clave de pedido) | 15 | 2.244 MB | 16 s |
| `pq_snappy` | compresión snappy | 19 | 3.275 MB | 18 s |
| `pq_grupos_16k` | 16.384 filas por grupo | 15 | 2.357 MB | 57 s |
| `pq_grupos_1m` | 1.048.576 filas por grupo | 14 | 2.215 MB | 32 s |
| `pq_archivos_8mb` | archivos de ~8 MB | 253 | 2.244 MB | 37 s |
| `pq_ordenado` | `lineitem` por `l_shipdate`, `orders` por `o_orderdate` | 15 | 2.235 MB | 88 s |
| `pq_particionado` | `lineitem` particionado (Hive) por `l_shipmode` | 16 | 2.264 MB | 73 s |
| `delta_base` | Delta Lake escrito por delta-rs con los ajustes de `pq_base` | 17 | 2.744 MB | 45 s |
| `delta_ordenado` | Delta + mismo orden que `pq_ordenado` | 17 | 2.765 MB | 115 s |
| `delta_zorder` | `delta_base` + `OPTIMIZE ZORDER BY` (`l_shipdate, l_quantity`; `o_orderdate, o_custkey`) + `VACUUM` | 17 | 2.760 MB | 104 s (53 s de Z-order) |
| `delta_particionado` | Delta + `lineitem` particionado por `l_shipmode` | 23 | 2.794 MB | 47 s |

Tamaño = 8 tablas en disco (MB de 1.048.576 bytes). Los segundos de escritura son de una sola corrida.

**Delta se lee de dos maneras**: con el protocolo (registro de transacciones + estadísticas por archivo) y como
Parquet plano sobre **los mismos archivos**. Así "Delta vs Parquet" se separa en *efecto del escritor* (delta-rs
escribe distinto que DuckDB) y *efecto del protocolo*.

**Método** (detalle y alternativas en el [ADR-0001](docs/adr/ADR-0001-metodo-de-medicion.md)):

- Un proceso nuevo por combinación (variante × motor × modo); **1 pasada de calentamiento** con las 22 consultas
  (deja la caché del SO **caliente**, se declara) y **5 repeticiones** intercaladas (q1…q22, q1…q22…).
- **Mediana** por consulta, rango mín–máx, y **total = suma de medianas** con **IC95 por bootstrap** (10.000
  remuestreos de las repeticiones). Una diferencia por consulta es "clara" solo si los rangos mín–máx no se solapan.
- **Sumas de control**: el resultado de cada consulta se normaliza (números a 2 decimales, filas ordenadas) y se
  resume en SHA-256; debe coincidir con DuckDB sobre `pq_base` en todas las combinaciones y repeticiones.
- **Bytes**: los que reporta el perfil de cada motor (DuckDB: JSON de perfilado; DataFusion: `EXPLAIN ANALYZE`) y
  los que el proceso pidió al sistema de archivos (`psutil`).
- **Control de deriva**: `pq_base` se mide al principio y al final de cada motor; cada repetición guarda la CPU que
  usaron otros procesos.

**Máquina**: AMD Ryzen 9 9955HX (16 núcleos, 32 hilos), 31 GB de RAM, SSD NVMe, Windows 11 Home, Python 3.12.10.
Los dos motores usan sus valores por defecto (32 hilos).

## Resultados

Cociente = tiempo total de la variante / tiempo total de su base (suma de las medianas de las 22 consultas).
**< 1 = más rápida.** Entre corchetes, IC95 por bootstrap.

| Efecto | DuckDB | DataFusion |
|---|---:|---:|
| compresión snappy (vs zstd) | 1,02 [0,96–1,05] | 1,06 [1,05–1,08] |
| grupos de 16.384 filas (vs 122.880) | **3,31** [3,14–3,53] | 1,09 [1,08–1,11] |
| grupos de 1.048.576 filas (vs 122.880) | 0,90 [0,86–0,95] | 1,15 [1,13–1,18] |
| archivos de 8 MB (vs 256 MB) | **1,87** [1,74–1,93] | 0,99 [0,98–1,00] |
| ordenado por fecha (Parquet) | **1,89** [1,67–1,93] | 1,02 [1,00–1,03] |
| particionado por `l_shipmode` (Parquet) | **2,22** [1,99–2,31] | 1,16 [1,15–1,17] |
| Delta completo (vs `pq_base`) | **2,99** [2,76–3,16] | **1,45** [1,43–1,47] |
| escritor delta-rs, leído como Parquet (vs `pq_base`) | **2,71** [2,48–2,73] | 1,18 [1,17–1,20] |
| protocolo Delta (mismos archivos) | 1,10 [1,05–1,22] | 1,22 [1,20–1,24] |
| ordenado por fecha (Delta) | 0,71 [0,67–0,80] | 1,12 [1,11–1,14] |
| Z-order (vs Delta sin ordenar) | 0,79 [0,72–0,86] | 1,15 [1,13–1,17] |
| Z-order (vs Delta ordenado) | 1,10 [0,99–1,18] | 1,03 [1,01–1,04] |
| particionado por `l_shipmode` (Delta) | 0,86 [0,81–0,93] | 1,17 [1,13–1,20] |

En negrita, los efectos mayores que la variación del control de deriva (~25 %). El resto **no se puede separar del
ruido de la máquina** aunque su IC95 no incluya 1: el IC95 solo mide la variación entre repeticiones de una misma
combinación, no los cambios de la máquina entre combinaciones.

**El total esconde lo importante: la poda es por consulta.** Los bytes los reporta cada motor (no dependen de la
carga de la máquina) y los tiempos son medianas de 5 repeticiones:

| Consulta (filtro) | Variante | DuckDB: MB leídos · tiempo | DataFusion: MB leídos · tiempo |
|---|---|---|---|
| Q6 (`l_shipdate` 1 año) | `pq_base` | 390 MB · 0,301 s | 357 MB · 0,130 s |
| | `pq_ordenado` | **47 MB** (75/489 grupos) · **0,092 s** | **41 MB** (75/171) · **0,045 s** |
| Q14 (`l_shipdate` 1 mes) | `pq_base` | 727 MB · 0,371 s | 514 MB · 0,169 s |
| | `pq_ordenado` | **11 MB** (25/507) · **0,109 s** | **10 MB** (25/104) · **0,059 s** |
| Q19 (`l_shipmode IN ('AIR','AIR REG')`) | `pq_base` | 925 MB · 0,558 s | 507 MB · 0,314 s |
| | `pq_particionado` | **139 MB** · 0,476 s | **75 MB** · **0,086 s** |
| Q6 | `delta_ordenado` como Parquet | 64 MB · 0,108 s | 57 MB · 0,052 s |
| | `delta_ordenado` con protocolo Delta | 63 MB, **2 de 8 archivos** · 0,146 s | **373 MB, 491/491 grupos, 8 de 8 archivos** · 0,129 s |
| Q18 (join por clave de pedido) | `pq_base` | 339 MB · 0,984 s | 264 MB · 1,244 s |
| | `pq_ordenado` | 694 MB · **7,721 s** | 592 MB · 1,931 s |

![Q6: bytes leídos por variante](reports/figures/bytes_leidos_q06.png)

![DuckDB: cociente por consulta](reports/figures/cociente_por_consulta_duckdb.png)

Más figuras: [DataFusion por consulta](reports/figures/cociente_por_consulta_datafusion.png),
[tiempo por consulta en la referencia](reports/figures/motores_por_consulta.png),
[Q14](reports/figures/bytes_leidos_q14.png), [Q12](reports/figures/bytes_leidos_q12.png),
[almacenamiento](reports/figures/almacenamiento.png).

### Qué dicen los datos

1. **Ordenar por la columna de filtro es la palanca más grande para consultas selectivas**: Q6 y Q14 bajan a
   ~0,3x en los dos motores (Q15: 0,29x en DuckDB, 0,47x en DataFusion) porque las estadísticas mín/máx de cada grupo de filas permiten saltar el 85–95 % de los
   datos. Pero el orden es uno solo: al ordenar `lineitem` por fecha se pierde el orden por `l_orderkey` que traía
   dbgen, y Q18/Q21 (joins y agregados por pedido) empeoran, mucho en DuckDB (7,8x y 3,3x). En DuckDB el total
   empeora; en Delta, donde la base ya era lenta, mejora (0,71x).
2. **Z-order reparte la poda**: frente a Delta sin ordenar, 0,79x en DuckDB (Q6 lee 82 MB en vez de 510). Frente al
   orden lineal por fecha no gana nada (1,10x; Q6 lee 82 MB en vez de 63): solo vale la pena si hay filtros
   frecuentes por la segunda columna.
3. **Particionar solo ayuda a quien filtra por la partición**: Q12 lee ~3 veces menos y Q19 ~6,7 veces menos, pero el resto de
   consultas paga más archivos y la columna reconstruida desde la ruta (Q1: 2,4x en DuckDB, 1,6x en DataFusion).
4. **No hagas grupos de filas pequeños ni archivos pequeños para DuckDB**: 16.384 filas por grupo → 3,3x
   (3.664 grupos en vez de 494 en `lineitem`); 253 archivos de 8 MB → 1,9x. DataFusion casi no los nota (1,09x y 0,99x).
5. **El escritor pesa tanto como el formato**: delta-rs codifica con diccionario columnas de alta cardinalidad que
   DuckDB guarda en PLAIN (`l_orderkey`: 90 MB frente a 18 MB), y los archivos ocupan un 22 % más. DuckDB los lee
   2,7x más lento aunque sean Parquet plano; DataFusion, 1,18x.
6. **Comprueba que el motor pode de verdad**: con deltalake 1.7.0 el filtro queda en un `FilterExec` encima del
   `DeltaScanExec` de DataFusion, que lee todos los grupos de filas y todos los archivos. `delta_scan` de DuckDB salta
   archivos con las estadísticas del registro (Q6: abre 2 de los 8 archivos de `lineitem`).
7. **snappy frente a zstd**: el mismo tiempo (1,02x / 1,06x) y **46 % más disco** (3.275 frente a 2.244 MB). Con datos
   en caché el costo de descomprimir zstd no se nota en este procesador.

## Límites (léelos antes de citar una cifra)

- **Caché caliente y un solo nodo con SSD NVMe**: se mide CPU y decodificación, no E/S. En almacenamiento de objetos,
  con latencia por petición, los archivos pequeños y la poda pesarían más.
- **La máquina no estaba en reposo**: otra sesión de trabajo seguía activa y, en una comprobación a mitad de campaña,
  el proceso con más CPU acumulada era el antivirus de Windows (MsMpEng), que escanea los archivos nuevos. La CPU
  usada por otros procesos se guardó en cada repetición: medianas entre 2 % y 35 % según la combinación. Por eso el
  control de deriva (0,85x y 1,23x) es la referencia de ruido, no el IC95.
- **Tendencia dentro de una combinación**: en DuckDB la última repetición fue hasta 1,5x más lenta que la primera
  (DataFusion ≤ 1,10x); el dato está en `tendencia_ultima_vs_primera` de cada combinación. No se encontró la causa.
- **Bytes de DataFusion** vienen del texto de `EXPLAIN ANALYZE`, que los redondea a 4 cifras ("365.7 K").
  `files_opened` de DataFusion cuenta rangos de archivo, no archivos; por eso solo se informa el conteo de archivos de
  DuckDB y el de `DeltaScanExec`.
- **Valores por defecto de cada motor** (32 hilos). Otros ajustes (filtros dentro del lector de Parquet, cachés de
  metadatos) pueden cambiar los resultados; no se exploraron.
- **SF10 cabe en memoria**: con SF100 el balance cambiaría hacia la E/S. La memoria máxima usada no se midió.
- **Una sola campaña**: no se repitió en otro orden ni en otra máquina.

## Reproducir

```powershell
cd laboratorio-rendimiento-lakehouse
python -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"; $env:PYTHONUTF8 = "1"
python -m lab_lakehouse.generar --sf 10        # data/tpch_sf10.duckdb (~20 s)
python -m lab_lakehouse.variantes --sf 10      # 11 variantes en data/sf10/ (~11 min)
python -m lab_lakehouse.campana --sf 10        # 32 combinaciones (~1 h)
python -m lab_lakehouse.resumen --sf 10; python -m lab_lakehouse.figuras; python -m lab_lakehouse.tablero
pytest -q; ruff check src tests                # 11 pruebas con SF 0.01 (~10 s)
```

Paso a paso, cómo leer las cifras y preguntas de entrevista: [docs/GUIA_PASO_A_PASO.md](docs/GUIA_PASO_A_PASO.md).

## Estructura

| Ruta | Qué hay |
|---|---|
| `src/lab_lakehouse/generar.py` | `CALL dbgen(sf=…)` y exportación de las 22 consultas a `sql/tpch/` |
| `src/lab_lakehouse/variantes.py` | las 11 disposiciones físicas y sus escritores (DuckDB `COPY`, `write_deltalake`, `optimize.z_order`) |
| `src/lab_lakehouse/motores.py` | adaptadores DuckDB y DataFusion: registro de tablas, ejecución y métricas de lectura |
| `src/lab_lakehouse/medir.py` · `campana.py` | calentamiento, repeticiones, perfil; un proceso por combinación |
| `src/lab_lakehouse/sumas.py` | suma de control independiente del motor y del orden de filas |
| `src/lab_lakehouse/resumen.py` · `figuras.py` · `tablero.py` | estadística, figuras PNG y tablero HTML autónomo |
| `reports/mediciones/sf10/` | las 32 mediciones crudas (cada ejecución, cada perfil) |
| `reports/variantes/sf10/` | fichas de cada variante: archivos, bytes, grupos de filas, segundos de escritura |
| `reports/resultados.json` · `reports/figures/` · `reports/tablero.html` | resultados agregados |

## Fuente de datos y licencia

| Fuente | Qué se usa | Licencia |
|---|---|---|
| [TPC-H](https://www.tpc.org/tpch/) vía la [extensión `tpch` de DuckDB](https://duckdb.org/docs/stable/core_extensions/tpch) | datos generados localmente con `dbgen` (SF10) y las 22 consultas en `sql/tpch/` | La extensión de DuckDB es MIT; TPC-H y TPC Benchmark son marcas del [Transaction Processing Performance Council](https://www.tpc.org/). **Estas cifras no son resultados TPC-H oficiales ni comparables con resultados auditados**: es un laboratorio derivado de TPC-H |

**Licencia.** El **código** de este repositorio es MIT ([LICENSE](LICENSE)). Los datos no se versionan (`data/` se
regenera con `dbgen`).

## Parte de un portafolio

Los otros proyectos del [portafolio](../README.es.md) construyen pipelines (streaming con Spark y Delta, Airflow,
dbt, Iceberg con Trino); este responde la pregunta que viene después de construirlos: **qué disposición física de
los datos conviene y cuánto importa**, medido en lugar de supuesto.
