# Guía paso a paso (Windows + PowerShell)

Cómo generar TPC-H, escribir las 11 variantes, medir las 22 consultas con los dos motores, reconstruir el resumen,
las figuras y el tablero, y qué se puede contestar en una entrevista con lo que se midió.

No hace falta Docker: todo corre en un entorno de Python 3.12.

## 0. Requisitos

| Qué | Para qué |
|---|---|
| Python 3.12 | DuckDB 2.0.1, DataFusion 55.0.0, deltalake 1.7.0 (versiones exactas en `requirements.txt`) |
| ~35 GB de disco libres | base DuckDB SF10 (2,8 GB) + 11 variantes de 2,2–3,3 GB cada una |
| memoria | la corrida publicada se hizo con ~22 GB libres; el pico de memoria no se midió |
| Internet la primera vez | DuckDB descarga sus extensiones `tpch` y `delta` |

```powershell
cd laboratorio-rendimiento-lakehouse
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"; $env:PYTHONUTF8 = "1"
```

## 1. Generar TPC-H

```powershell
python -m lab_lakehouse.generar --sf 10
```

Crea `data/tpch_sf10.duckdb` (2,8 GB, 86,6 millones de filas; ~20 s en la máquina de referencia) y vuelve a
escribir las 22 consultas en `sql/tpch/` tal como las trae DuckDB. `data/` no se versiona.

> Si el disco o la memoria no alcanzan, todos los comandos aceptan `--sf 5` (o `--sf 1`). Las cifras del README son
> de SF10.

## 2. Escribir las variantes

```powershell
python -m lab_lakehouse.variantes --sf 10
python -m lab_lakehouse.variantes --sf 10 --solo pq_ordenado delta_zorder --forzar   # rehacer algunas
```

| Variante | Formato | Qué cambia frente a su base |
|---|---|---|
| `pq_base` | Parquet (DuckDB `COPY`) | referencia: zstd nivel 3, grupos de 122.880 filas, archivos de ~256 MB, orden de dbgen |
| `pq_snappy` | Parquet | compresión snappy |
| `pq_grupos_16k` / `pq_grupos_1m` | Parquet | 16.384 / 1.048.576 filas por grupo |
| `pq_archivos_8mb` | Parquet | archivos de ~8 MB (253 archivos en vez de 15) |
| `pq_ordenado` | Parquet | `lineitem` por `l_shipdate`, `orders` por `o_orderdate` |
| `pq_particionado` | Parquet | `lineitem` en carpetas Hive por `l_shipmode` (7 valores) |
| `delta_base` | Delta (delta-rs) | mismos ajustes que `pq_base` |
| `delta_ordenado` | Delta | igual que `pq_ordenado` |
| `delta_zorder` | Delta | `OPTIMIZE ZORDER BY` `lineitem (l_shipdate, l_quantity)` y `orders (o_orderdate, o_custkey)` + `VACUUM` |
| `delta_particionado` | Delta | `lineitem` particionado por `l_shipmode` |

Cada variante deja `variante.json` con archivos, bytes, grupos de filas y segundos de escritura; el resumen copia
esas fichas a `reports/variantes/sf10/`.

## 3. Medir

```powershell
python -m lab_lakehouse.campana --sf 10 --reps 5          # 32 combinaciones, ~1 h en la máquina de referencia
python -m lab_lakehouse.medir --sf 10 --variante pq_ordenado --motor datafusion --modo parquet --reps 5  # una sola
```

- Cada combinación corre en **un proceso nuevo**: calentamiento (22 consultas), 5 repeticiones intercaladas y una
  pasada de perfil. El JSON queda en `reports/mediciones/sf10/<motor>__<variante>__<modo>.json`.
- `--modo delta` lee con el protocolo Delta; `--modo archivos` lee los mismos archivos como Parquet plano.
- `pq_base` se mide otra vez al final de cada motor (`__control`): si sale muy distinto, la máquina cambió durante
  la campaña.
- La campaña se puede interrumpir: al relanzarla salta lo ya medido (`--rehacer` para repetirlo todo).
- **No uses el equipo durante la campaña**. Cada repetición guarda la CPU que usaron otros procesos
  (`carga_ajena`); en la corrida publicada hubo otra sesión de trabajo usando CPU, y está en el README como límite.

## 4. Resumen, figuras y tablero

```powershell
python -m lab_lakehouse.resumen --sf 10      # reports/resultados.json + verificación de sumas de control
python -m lab_lakehouse.figuras              # reports/figures/*.png
python -m lab_lakehouse.tablero              # reports/tablero.html (un solo archivo, se abre sin servidor)
```

`resumen` imprime cada efecto con su IC95 y cuántas discrepancias de suma de control encontró. Si hay alguna, la
consulta sale de las comparaciones y queda listada en `discrepancias`.

## 5. Pruebas

```powershell
ruff check src tests
pytest -q
```

Las pruebas generan TPC-H SF 0.01 en una carpeta temporal, escriben variantes Parquet y Delta (Z-order incluido),
comprueban que los dos motores devuelven las mismas sumas de control, el parser de `EXPLAIN ANALYZE` y que el resumen
excluye una consulta con suma alterada. Tardan ~10 s. El CI (`.github/workflows/laboratorio-rendimiento-lakehouse.yml`)
corre lo mismo y además reconstruye `reports/resultados.json` desde las mediciones versionadas.

## 6. Cómo leer las cifras

- **Cociente** = tiempo de la variante / tiempo de su base. 0,80 = 20 % más rápida.
- **IC95** del total: si no incluye 1, la diferencia no se explica por la variación entre repeticiones. Sí puede
  deberse a cambios de la máquina entre combinaciones (por eso existe el control de deriva).
- **Bytes según el motor** vs **bytes pedidos al SO**: el primero es lo que el lector de Parquet decidió leer tras
  podar; el segundo incluye metadatos y el registro Delta. Los dos son con caché caliente: son bytes pedidos, no
  bytes que viajaron desde el disco.

## 7. Preguntas de entrevista

**¿Por qué mediste con caché caliente?** Porque en Windows no se puede vaciar la caché de archivos sin herramientas
de administrador, y una medición mitad fría mitad caliente es peor que una caliente declarada. La consecuencia es
que el laboratorio mide sobre todo CPU (descompresión, decodificación, ejecución); en S3 la poda y el número de
archivos pesarían más.

**¿Cómo sabes que una variante no es más rápida porque devuelve menos filas?** Cada resultado se reduce a una suma
de control (números normalizados a 2 decimales, filas ordenadas, SHA-256) y debe coincidir con la de DuckDB sobre
`pq_base` en todas las combinaciones y repeticiones antes de comparar tiempos.

**¿Qué aporta Delta frente a Parquet si los archivos son Parquet?** Un registro de transacciones con la lista exacta
de archivos y sus estadísticas: atomicidad, versiones, y poda de archivos sin abrirlos. El laboratorio separa ese
efecto (protocolo, mismos archivos) del efecto del escritor (delta-rs escribe distinto que DuckDB).

**¿Por qué el particionado por `l_shipmode` y no por fecha?** Porque las consultas TPC-H filtran por `l_shipmode`
directamente (Q12, Q19) y por fecha con rangos sobre `l_shipdate`; particionar por un año derivado no se podría usar
sin reescribir las consultas. El particionado ayuda solo a las consultas que filtran por la columna de partición.

**¿Cuándo usarías Z-order en vez de ordenar?** Cuando hay filtros frecuentes por dos o más columnas sin una
dominante. Ordenar por una columna da la mejor poda para esa columna; Z-order reparte la poda entre varias.
