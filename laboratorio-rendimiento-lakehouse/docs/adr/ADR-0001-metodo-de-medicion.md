# ADR-0001 · Método de medición: un factor por variante, sumas de control antes que tiempos

**Estado:** aceptada · **Fecha:** 2026-11-29

## Contexto
Comparar formatos de lakehouse es fácil de hacer mal: se cambia a la vez el formato, el escritor, la compresión y
el orden, se mide una vez con la caché fría y otra caliente, y se atribuye la diferencia a lo que uno quería probar.
Además, un motor puede ser "más rápido" porque devolvió otra cosa (un filtro mal aplicado, una partición olvidada).
El laboratorio corre en un portátil (Ryzen 9 9955HX, 32 hilos, 31 GB, Windows 11) que comparte CPU con otros
procesos, sin Docker y sin permisos para vaciar la caché de archivos del sistema operativo.

## Decisión
- **Datos**: TPC-H SF10 generado localmente por la extensión `tpch` de DuckDB (`CALL dbgen(sf=10)`), 86,6 millones
  de filas en 8 tablas. Las 22 consultas son las que trae DuckDB (`tpch_queries()`), versionadas en `sql/tpch/` y
  ejecutadas **sin cambios** en los dos motores.
- **Un factor por variante**. Cada variante cambia una sola cosa frente a su base (`pq_base` para Parquet,
  `delta_base` para Delta): compresión, filas por grupo, tamaño de archivo, orden, particionado o Z-order. Los dos
  escritores reciben los mismos ajustes explícitos (zstd nivel 3, 122.880 filas por grupo, ~256 MB por archivo).
- **Separar protocolo y escritor**. Delta se lee de dos maneras: con el protocolo (`delta_scan` / proveedor de
  delta-rs) y como Parquet plano sobre los mismos archivos. Así "Delta vs Parquet" se descompone en "lo que cambia
  el escritor delta-rs" y "lo que cuesta o ahorra el registro de transacciones".
- **Sumas de control antes que tiempos**. Cada resultado se normaliza (números a 2 decimales, filas ordenadas) y se
  resume en SHA-256. Se exige la misma suma en todas las combinaciones (referencia: DuckDB sobre `pq_base`) y en
  todas las repeticiones; una consulta que no coincida se excluye de las comparaciones y se informa.
- **Repeticiones**: un proceso nuevo por combinación; 1 pasada de calentamiento + 5 cronometradas, consultas
  intercaladas (q1…q22, q1…q22, …); mediana por consulta; total = suma de medianas, IC95 por bootstrap
  (10.000 remuestreos de las repeticiones, semilla fija). Una diferencia por consulta se llama "clara" solo si los
  rangos mín–máx no se solapan.
- **Caché del SO caliente, declarada**. El calentamiento lee todos los archivos de la variante; no se mide en frío
  (vaciar la caché en Windows exige herramientas de administrador).
- **Bytes leídos, de dos fuentes**: lo que el proceso pidió al sistema de archivos (`psutil`, igual para los dos
  motores) y lo que reporta cada motor en su perfil (DuckDB: JSON de perfilado con bytes, archivos y grupos de filas;
  DataFusion: `EXPLAIN ANALYZE`, con `bytes_scanned`, grupos podados por estadísticas y archivos de Delta).
- **Control de deriva**: `pq_base` se mide al principio y al final de cada motor, y se registra la CPU usada por
  otros procesos durante cada repetición.

## Alternativas consideradas
- **Polars en vez de DataFusion** como segundo motor: su SQL no cubre las 22 consultas sin reescribirlas, y reescribir
  rompe la comparación "mismo SQL, distinto motor". DataFusion ejecuta las 22 tal cual y lee Delta con el proveedor
  de delta-rs por FFI.
- **Spark**: es el motor habitual de Delta, pero sin Docker y en un solo nodo añade minutos de arranque de JVM y
  ruido que taparían diferencias de décimas de segundo.
- **Caché fría**: más realista para un lago en S3, pero no reproducible en esta máquina; se deja como límite.
- **Una sola variante "optimizada"** (ordenada + particionada + zstd…): da una cifra bonita y no explica nada.

## Consecuencias
- Las cifras son de **caché caliente en un solo nodo con SSD**: miden CPU y decodificación más que E/S. En
  almacenamiento de objetos, con latencia por petición, los archivos pequeños y la poda pesan más.
- El SF10 cabe en memoria en Parquet comprimido (2,2 GB); un SF mayor cambiaría el balance hacia la E/S.
- El laboratorio se repite con `python -m lab_lakehouse.campana` y el resumen se reconstruye desde las mediciones
  versionadas (el CI lo comprueba).
