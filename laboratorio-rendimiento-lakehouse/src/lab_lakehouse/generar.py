"""Genera TPC-H con la extensión tpch de DuckDB y deja las 22 consultas en sql/tpch/.

    python -m lab_lakehouse.generar --sf 10
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import duckdb

from lab_lakehouse import DATOS, SQL_TPCH, TABLAS


def ruta_base(sf: float, datos: Path = DATOS) -> Path:
    return datos / f"tpch_sf{sf:g}.duckdb"


def generar(sf: float, datos: Path = DATOS) -> dict:
    """Crea data/tpch_sf<SF>.duckdb con las 8 tablas (no la regenera si ya existe)."""
    datos.mkdir(parents=True, exist_ok=True)
    destino = ruta_base(sf, datos)
    segundos = None
    if not destino.exists():
        t0 = time.perf_counter()
        con = duckdb.connect(str(destino))
        con.execute("INSTALL tpch; LOAD tpch;")
        con.execute(f"CALL dbgen(sf={sf})")
        con.execute("CHECKPOINT")
        con.close()
        segundos = round(time.perf_counter() - t0, 1)
    con = duckdb.connect(str(destino), read_only=True)
    filas = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLAS}
    con.close()
    return {"sf": sf, "archivo": destino.name, "bytes": destino.stat().st_size, "filas": filas,
            "segundos_generacion": segundos}


def exportar_consultas(destino: Path = SQL_TPCH) -> list[Path]:
    """Escribe q01.sql … q22.sql tal como las trae DuckDB (tpch_queries())."""
    destino.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("INSTALL tpch; LOAD tpch;")
    rutas = []
    for n, texto in con.execute("SELECT query_nr, query FROM tpch_queries() ORDER BY 1").fetchall():
        ruta = destino / f"q{n:02d}.sql"
        ruta.write_text(texto.strip() + "\n", encoding="utf-8", newline="\n")
        rutas.append(ruta)
    return rutas


def consultas(origen: Path = SQL_TPCH) -> dict[int, str]:
    """{1: 'SELECT …', …} desde sql/tpch/ (sin el punto y coma final)."""
    return {int(p.stem[1:]): p.read_text(encoding="utf-8").strip().rstrip(";")
            for p in sorted(origen.glob("q*.sql"))}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sf", type=float, default=10)
    args = ap.parse_args()
    exportar_consultas()
    print(json.dumps(generar(args.sf), indent=2))


if __name__ == "__main__":
    main()
