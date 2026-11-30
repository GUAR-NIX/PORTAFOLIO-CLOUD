"""Disposiciones físicas de los mismos datos TPC-H: Parquet (escrito por DuckDB) y Delta Lake (escrito por delta-rs).

    python -m lab_lakehouse.variantes --sf 10              # escribe todas las que falten
    python -m lab_lakehouse.variantes --sf 10 --solo pq_base delta_zorder

Cada variante cambia **una** cosa respecto de su base (pq_base o delta_base), para que la diferencia de tiempo
se pueda atribuir a esa cosa. Las tablas que la variante no toca se escriben igual que en la base.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import duckdb
from deltalake import DeltaTable, WriterProperties, write_deltalake

from lab_lakehouse import DATOS, TABLAS
from lab_lakehouse.generar import ruta_base

MB = 1024 * 1024
FILAS_GRUPO_BASE = 122_880  # valor por defecto de DuckDB
ARCHIVO_BASE = 256 * MB
NIVEL_ZSTD = 3  # nivel por defecto de zstd; se fija explícito en los dos escritores


@dataclass(frozen=True)
class Variante:
    nombre: str
    formato: str  # "parquet" | "delta"
    descripcion: str
    cambia: str  # qué factor aísla, frente a qué base
    compresion: str = "zstd"
    filas_grupo: int = FILAS_GRUPO_BASE
    bytes_archivo: int = ARCHIVO_BASE
    orden: dict[str, list[str]] = field(default_factory=dict)
    particion: dict[str, str] = field(default_factory=dict)
    zorder: dict[str, list[str]] = field(default_factory=dict)


ORDEN_FECHAS = {"lineitem": ["l_shipdate"], "orders": ["o_orderdate"]}

VARIANTES: dict[str, Variante] = {v.nombre: v for v in [
    Variante("pq_base", "parquet", "Parquet zstd, grupos de 122.880 filas, archivos de ~256 MB, orden de dbgen",
             "referencia"),
    Variante("pq_snappy", "parquet", "Igual que pq_base pero comprimido con snappy", "compresión", compresion="snappy"),
    Variante("pq_grupos_16k", "parquet", "Grupos de filas de 16.384 filas", "tamaño de grupo de filas",
             filas_grupo=16_384),
    Variante("pq_grupos_1m", "parquet", "Grupos de filas de 1.048.576 filas", "tamaño de grupo de filas",
             filas_grupo=1_048_576),
    Variante("pq_archivos_8mb", "parquet", "Archivos de ~8 MB (muchos archivos pequeños)", "tamaño de archivo",
             bytes_archivo=8 * MB),
    Variante("pq_ordenado", "parquet", "lineitem ordenado por l_shipdate y orders por o_orderdate",
             "ordenación por columnas de filtro", orden=ORDEN_FECHAS),
    Variante("pq_particionado", "parquet", "lineitem particionado (Hive) por l_shipmode (7 valores)",
             "particionado", particion={"lineitem": "l_shipmode"}),
    Variante("delta_base", "delta", "Delta Lake con los mismos ajustes que pq_base (zstd, 122.880 filas, ~256 MB)",
             "formato de tabla (frente a pq_base)"),
    Variante("delta_ordenado", "delta", "Delta con lineitem ordenado por l_shipdate y orders por o_orderdate",
             "ordenación (frente a delta_base)", orden=ORDEN_FECHAS),
    Variante("delta_zorder", "delta", "delta_base + OPTIMIZE ZORDER: lineitem (l_shipdate, l_quantity), "
             "orders (o_orderdate, o_custkey)", "Z-order (frente a delta_ordenado)",
             zorder={"lineitem": ["l_shipdate", "l_quantity"], "orders": ["o_orderdate", "o_custkey"]}),
    Variante("delta_particionado", "delta", "Delta con lineitem particionado por l_shipmode",
             "particionado (frente a delta_base)", particion={"lineitem": "l_shipmode"}),
]}


def ruta_variante(sf: float, nombre: str, datos: Path = DATOS) -> Path:
    return datos / f"sf{sf:g}" / nombre


def _sql_origen(tabla: str, v: Variante) -> str:
    orden = v.orden.get(tabla)
    return f"SELECT * FROM {tabla}" + (f" ORDER BY {', '.join(orden)}" if orden else "")


def _escribir_parquet(con: duckdb.DuckDBPyConnection, v: Variante, destino: Path) -> None:
    for tabla in TABLAS:
        carpeta = destino / tabla
        opciones = [f"FORMAT parquet, COMPRESSION {v.compresion}", f"ROW_GROUP_SIZE {v.filas_grupo}",
                    f"FILE_SIZE_BYTES {v.bytes_archivo}"]
        if v.compresion == "zstd":
            opciones.append(f"COMPRESSION_LEVEL {NIVEL_ZSTD}")
        if tabla in v.particion:
            opciones.append(f"PARTITION_BY ({v.particion[tabla]})")
        carpeta_sql = carpeta.as_posix()
        con.execute(f"COPY ({_sql_origen(tabla, v)}) TO '{carpeta_sql}' ({', '.join(opciones)})")


def propiedades_delta(v: Variante) -> WriterProperties:
    return WriterProperties(compression=v.compresion.upper(), max_row_group_size=v.filas_grupo,
                            compression_level=NIVEL_ZSTD if v.compresion == "zstd" else None)


def _escribir_delta(con: duckdb.DuckDBPyConnection, v: Variante, destino: Path) -> dict:
    extra = {}
    for tabla in TABLAS:
        lector = con.sql(_sql_origen(tabla, v)).to_arrow_reader(batch_size=1_000_000)
        write_deltalake(str(destino / tabla), lector, partition_by=v.particion.get(tabla),
                        target_file_size=v.bytes_archivo, writer_properties=propiedades_delta(v))
        if tabla in v.zorder:
            dt = DeltaTable(str(destino / tabla))
            t0 = time.perf_counter()
            metricas = dt.optimize.z_order(v.zorder[tabla], target_size=v.bytes_archivo,
                                           writer_properties=propiedades_delta(v))
            dt.vacuum(retention_hours=0, enforce_retention_duration=False, dry_run=False)
            extra[f"zorder_{tabla}"] = {"segundos": round(time.perf_counter() - t0, 1),
                                        "archivos_quitados": metricas.get("numFilesRemoved"),
                                        "archivos_agregados": metricas.get("numFilesAdded")}
    return extra


def inventario(destino: Path) -> dict:
    """Archivos .parquet y bytes por tabla, grupos de filas incluidos (leído del pie de cada archivo)."""
    con = duckdb.connect()
    out = {}
    for tabla in TABLAS:
        archivos = sorted((destino / tabla).rglob("*.parquet"))
        patron = (destino / tabla).as_posix() + "/**/*.parquet"
        grupos = con.execute("SELECT count(DISTINCT (file_name, row_group_id)) FROM parquet_metadata(?)",
                             [patron]).fetchone()[0]
        out[tabla] = {"archivos": len(archivos), "bytes": sum(a.stat().st_size for a in archivos),
                      "grupos_filas": grupos}
    con.close()
    return out


def escribir(sf: float, v: Variante, datos: Path = DATOS, forzar: bool = False) -> dict:
    destino = ruta_variante(sf, v.nombre, datos)
    ficha = destino / "variante.json"
    if ficha.exists() and not forzar:
        return json.loads(ficha.read_text(encoding="utf-8"))
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)
    con = duckdb.connect(str(ruta_base(sf, datos)), read_only=True)
    con.execute("SET produce_arrow_string_view = false")
    t0 = time.perf_counter()
    extra = _escribir_parquet(con, v, destino) if v.formato == "parquet" else _escribir_delta(con, v, destino)
    segundos = round(time.perf_counter() - t0, 1)
    con.close()
    tablas = inventario(destino)
    resultado = {"variante": asdict(v), "sf": sf, "segundos_escritura": segundos, "extra": extra or {},
                 "tablas": tablas, "bytes_total": sum(t["bytes"] for t in tablas.values()),
                 "archivos_total": sum(t["archivos"] for t in tablas.values())}
    if v.formato == "delta":
        resultado["versiones_delta"] = {t: DeltaTable(str(destino / t)).version() for t in TABLAS}
    ficha.write_text(json.dumps(resultado, indent=2, ensure_ascii=False), encoding="utf-8")
    return resultado


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sf", type=float, default=10)
    ap.add_argument("--solo", nargs="*", default=None)
    ap.add_argument("--forzar", action="store_true")
    args = ap.parse_args()
    for nombre in args.solo or list(VARIANTES):
        r = escribir(args.sf, VARIANTES[nombre], forzar=args.forzar)
        print(f"{nombre:20s} {r['segundos_escritura']:>7} s  {r['archivos_total']:>5} archivos  "
              f"{r['bytes_total'] / MB:>9.1f} MB", flush=True)


if __name__ == "__main__":
    main()
