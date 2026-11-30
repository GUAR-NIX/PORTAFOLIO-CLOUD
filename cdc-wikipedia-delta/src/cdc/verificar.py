"""Comprueba que el lago es exactamente lo que hay en PostgreSQL, con testigos independientes del CDC.

    python -m cdc.verificar --destino data/lago --metricas data/metricas.jsonl --salida reports/verificacion.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import duckdb
import psycopg2
import pyarrow as pa
from deltalake import DeltaTable

from cdc.destino import leer

TABLAS = {"pagina": ("wiki", "titulo"), "proyecto": ("wiki",)}


def postgres(tabla: str) -> pa.Table:
    with psycopg2.connect("") as con, con.cursor() as cur:
        cur.execute("set time zone 'UTC'")
        cur.execute(f"select * from wiki.{tabla}")
        cols = [d[0] for d in cur.description]
        filas = [dict(zip(cols, f, strict=True)) for f in cur.fetchall()]
    return pa.Table.from_pylist(filas) if filas else pa.table({c: pa.array([], pa.string()) for c in cols})


def reconstruir(con: duckdb.DuckDBPyConnection, bronce: str, clave: tuple[str, ...], hasta: int | None = None) -> str:
    """SQL que recompone el estado desde la bitácora: último cambio de cada clave que no sea un borrado."""
    k = ", ".join(clave)
    filtro = f"where _lsn <= {hasta}" if hasta is not None else ""
    return (f"select * from (select *, row_number() over (partition by {k} order by _lsn desc, _seq desc) as _n "
            f"from {bronce} {filtro}) where _n = 1 and _op <> 'D'")


def consulta(con, sql: str) -> list[tuple]:
    """Ejecuta y consume el resultado completo (DuckDB no deja otro trabajo con un resultado abierto)."""
    return con.execute(sql).fetchall()


def uno(con, sql: str):
    return consulta(con, sql)[0][0]


def diferencias(con, a: str, b: str, cols: list[str]) -> int:
    c = ", ".join(f'"{x}"' for x in cols)
    return uno(con, f"select (select count(*) from (select {c} from {a} except all select {c} from {b})) + "
                    f"(select count(*) from (select {c} from {b} except all select {c} from {a}))")


def verificar(destino: Path, metricas: Path | None = None) -> dict:
    con = duckdb.connect()
    con.execute("set timezone = 'UTC'").fetchall()
    inst = json.loads((destino / "instantanea.json").read_text(encoding="utf-8"))
    antes = {(c["tabla"], c["op"]): c["n"] for c in inst["conteo"]}
    with psycopg2.connect("") as pg, pg.cursor() as cur:
        cur.execute("select tabla, op, n from control.conteo")
        testigo = {(t, o): n for t, o, n in cur.fetchall()}
        cur.execute("select eventos from control.marca")
        eventos = (cur.fetchone() or [0])[0]
    r: dict = {"eventos_en_vivo": eventos, "instantanea": inst["filas"], "tablas": {}}
    for tabla, clave in TABLAS.items():
        bronce_dt, plata_dt = DeltaTable(destino / "bronce" / tabla), DeltaTable(destino / "plata" / tabla)
        con.register("b", leer(bronce_dt))
        con.register("p", leer(plata_dt))
        origen = postgres(tabla)
        con.register("o", origen)
        cols = origen.column_names
        ops = dict(consulta(con, "select _op, count(*) from b group by 1"))
        k = ops.get("K", 0)
        visto = {"I": ops.get("I", 0), "U": ops.get("U", 0) + k, "D": ops.get("D", 0) - k}
        real = {o: testigo.get((tabla, o), 0) - antes.get((tabla, o), 0) for o in "IUD"}
        medio = uno(con, "select quantile_disc(_lsn, 0.5) from b")
        consulta(con, f"create or replace temp table rec as {reconstruir(con, 'b', clave)}")
        consulta(con, f"create or replace temp table rec_medio as {reconstruir(con, 'b', clave, medio)}")
        r["tablas"][tabla] = {
            "filas_postgres": uno(con, "select count(*) from o"),
            "filas_plata": uno(con, "select count(*) from p"),
            "diferencias_plata_vs_postgres": diferencias(con, "p", "o", cols),
            "diferencias_reconstruida_vs_postgres": diferencias(con, "rec", "o", cols),
            "claves_duplicadas_en_plata": uno(
                con, f"select count(*) from (select 1 from p group by {', '.join(clave)} having count(*) > 1)"),
            "cambios_en_bronce": sum(visto.values()),
            "cambios_segun_el_testigo": sum(real.values()),
            "por_operacion": {o: {"bronce": visto[o], "testigo": real[o]} for o in "IUD"},
            "cambios_duplicados_en_bronce": uno(
                con, "select count(*) - count(distinct (_lsn, _seq)) from b where _op <> 'R'"),
            "filas_a_mitad_de_la_captura": uno(con, "select count(*) from rec_medio"),
            "versiones_delta_plata": plata_dt.version(),
        }
    if metricas and metricas.exists():
        con.execute("create or replace temp table m as select * from read_json_auto(?)", [str(metricas)]).fetchall()
        con.register("b", leer(DeltaTable(destino / "bronce" / "pagina")))
        q = consulta(con, """
            with l as (select date_diff('millisecond', b._commit_ts, m.listo::timestamptz) / 1000.0 as s
                       from b join m on m.lote = b._lote)
            select count(*), quantile_cont(s, 0.5), quantile_cont(s, 0.95), quantile_cont(s, 0.99), max(s) from l
        """)[0]
        r["latencia_commit_a_plata_s"] = {
            "cambios_medidos": q[0], "p50": round(q[1], 2), "p95": round(q[2], 2), "p99": round(q[3], 2),
            "max": round(q[4], 2)}
        r["lotes"], r["procesos_consumidor"] = consulta(con, "select count(*), count(distinct pid) from m")[0]
        rec, esc = consulta(con, "select sum(recibidos), sum(escritos) from m")[0]
        r["reenviados_y_descartados"] = int(rec - esc)
    r["correcto"] = all(
        t["diferencias_plata_vs_postgres"] == 0 and t["diferencias_reconstruida_vs_postgres"] == 0
        and t["claves_duplicadas_en_plata"] == 0 and t["cambios_duplicados_en_bronce"] == 0
        and all(v["bronce"] == v["testigo"] for v in t["por_operacion"].values())
        for t in r["tablas"].values())
    return r


def main() -> None:
    p = argparse.ArgumentParser(description="Verifica el lago contra PostgreSQL")
    p.add_argument("--destino", type=Path, required=True)
    p.add_argument("--metricas", type=Path)
    p.add_argument("--salida", type=Path)
    a = p.parse_args()
    r = verificar(a.destino, a.metricas)
    texto = json.dumps(r, indent=2, ensure_ascii=False)
    if a.salida:
        a.salida.parent.mkdir(parents=True, exist_ok=True)
        a.salida.write_text(texto + "\n", encoding="utf-8")
    print(texto)
    sys.exit(0 if r["correcto"] else 1)


if __name__ == "__main__":
    main()
