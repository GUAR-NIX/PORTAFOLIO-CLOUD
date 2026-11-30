"""Adaptadores de motor: registran las 8 tablas de una variante, ejecutan SQL y devuelven métricas de lectura.

Modos de lectura:
- ``parquet``: carpeta de archivos Parquet (variantes pq_*).
- ``delta``: protocolo Delta (registro de transacciones + estadísticas por archivo): ``delta_scan`` en DuckDB y el
  proveedor de tabla de delta-rs (FFI) en DataFusion.
- ``archivos``: los **mismos** archivos de una tabla Delta leídos como Parquet plano, sin el registro. Separa el
  efecto del protocolo del efecto del escritor (delta-rs escribe distinto que DuckDB).
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

import datafusion
import duckdb
import pyarrow as pa
from deltalake import DeltaTable

from lab_lakehouse import TABLAS
from lab_lakehouse.variantes import Variante

MODOS = {"parquet": ("parquet",), "delta": ("delta", "archivos")}


def _particion(v: Variante, tabla: str) -> str | None:
    return v.particion.get(tabla)


class MotorDuckDB:
    nombre = "duckdb"

    def __init__(self, carpeta: Path, v: Variante, modo: str):
        self.con = duckdb.connect()
        self.con.execute("SET produce_arrow_string_view = false")
        if modo == "delta":
            self.con.execute("INSTALL delta; LOAD delta;")
        for tabla in TABLAS:
            ruta = (carpeta / tabla).as_posix()
            if modo == "delta":
                origen = f"delta_scan('{ruta}')"
            else:
                hive = "true" if _particion(v, tabla) else "false"
                origen = f"read_parquet('{ruta}/**/*.parquet', hive_partitioning = {hive})"
            self.con.execute(f"CREATE VIEW {tabla} AS SELECT * FROM {origen}")
        self._perfil = Path(tempfile.mkdtemp()) / "perfil.json"

    def ejecutar(self, sql: str) -> pa.Table:
        return self.con.sql(sql).to_arrow_table()

    def perfilar(self, sql: str) -> dict:
        self.con.execute(f"PRAGMA enable_profiling = 'json'; PRAGMA profiling_output = '{self._perfil.as_posix()}'")
        try:
            self.ejecutar(sql)
        finally:
            self.con.execute("PRAGMA disable_profiling")
        p = json.loads(self._perfil.read_text(encoding="utf-8"))
        archivos, escaneos = 0, 0

        def recorrer(nodo: dict) -> None:
            nonlocal archivos, escaneos
            if nodo.get("type") == "TABLE_SCAN":
                escaneos += 1
                info = nodo.get("extra_info", {})
                archivos += int(info.get("Total Files Read", 0) or 0)
            for hijo in nodo.get("children", []):
                recorrer(hijo)

        for nodo in p.get("operator", []):
            recorrer(nodo)
        q = p.get("query", {})
        return {"bytes_leidos": p.get("io", {}).get("total_bytes_read"),
                "lecturas": p.get("io", {}).get("total_read_operations"),
                "archivos_leidos": archivos, "escaneos": escaneos,
                "grupos_leidos": q.get("total_row_groups_scanned"),
                "grupos_candidatos": q.get("total_row_groups_to_scan"),
                "filas_escaneadas": q.get("total_rows_scanned")}


_UNIDADES = {"": 1, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}
_NUM = r"([\d.]+)\s?([KMGT]?B?)"


def _numero(texto: str, unidad: str) -> float:
    return float(texto) * _UNIDADES.get(unidad.strip(), 1)


def metricas_explain(plan: str) -> dict:
    """Suma, sobre todos los escaneos de un EXPLAIN ANALYZE de DataFusion, las métricas de lectura."""
    bytes_leidos = archivos = grupos_total = grupos_ok = escaneos = archivos_delta = 0.0
    hay_delta = False
    for linea in plan.splitlines():
        if "DataSourceExec" in linea and "metrics=" in linea:
            escaneos += 1
            if m := re.search(r"bytes_scanned=" + _NUM, linea):
                bytes_leidos += _numero(*m.groups())
            if m := re.search(r"files_opened=" + _NUM, linea):
                archivos += _numero(*m.groups())
            if m := re.search(r"row_groups_pruned_statistics=" + _NUM + r" total → " + _NUM + " matched", linea):
                grupos_total += _numero(m.group(1), m.group(2))
                grupos_ok += _numero(m.group(3), m.group(4))
        if "DeltaScanExec" in linea and (m := re.search(r"count_files_scanned=" + _NUM, linea)):
            hay_delta = True
            archivos_delta += _numero(*m.groups())
    # files_opened cuenta rangos de archivo (DataFusion parte cada archivo entre sus hilos), no archivos distintos
    return {"bytes_leidos": int(bytes_leidos), "rangos_abiertos": int(archivos), "escaneos": int(escaneos),
            "grupos_candidatos": int(grupos_total), "grupos_leidos": int(grupos_ok),
            "archivos_delta": int(archivos_delta) if hay_delta else None}


class MotorDataFusion:
    nombre = "datafusion"

    def __init__(self, carpeta: Path, v: Variante, modo: str):
        self.ctx = datafusion.SessionContext()
        for tabla in TABLAS:
            ruta = carpeta / tabla
            if modo == "delta":
                self.ctx.register_table(tabla, DeltaTable(str(ruta)))
            else:
                col = _particion(v, tabla)
                self.ctx.register_parquet(tabla, str(ruta) + "/", file_extension=".parquet",
                                          table_partition_cols=[(col, pa.string())] if col else None)

    def ejecutar(self, sql: str) -> pa.Table:
        return self.ctx.sql(sql).to_arrow_table()

    def perfilar(self, sql: str) -> dict:
        filas = self.ctx.sql("EXPLAIN ANALYZE " + sql).to_arrow_table().to_pylist()
        return metricas_explain("\n".join(str(f.get("plan", "")) for f in filas))


MOTORES = {"duckdb": MotorDuckDB, "datafusion": MotorDataFusion}


def version(motor: str) -> str:
    return duckdb.__version__ if motor == "duckdb" else datafusion.__version__
