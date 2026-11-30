"""Sesgo de escritura (write skew): la anomalía que el aislamiento por instantánea sí permite.

Regla del negocio: la suma de dos cuentas nunca puede quedar negativa. Empiezan con 50 y 50. Dos procesos leen a la vez
(suma 100), cada uno ve que puede retirar 60 de SU cuenta y lo hace. Escriben filas distintas, así que nadie choca: al
final la suma es -20. Se repite por rondas y se cuenta cuántas veces se rompe la regla.

Variantes:
    delta                Delta Lake, cada cuenta en su partición, retirada con MERGE solo sobre la propia cuenta
    delta_materializado  igual, pero el MERGE también reescribe la otra cuenta (+0): ahora sí chocan
    pg_repeatable_read   PostgreSQL REPEATABLE READ (aislamiento por instantánea)
    pg_serializable      PostgreSQL SERIALIZABLE (SSI)

    python -m acid.sesgo --variante delta --rondas 200
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import shutil
import tempfile
import time
from pathlib import Path

import pyarrow as pa

INICIAL, RETIRO = 50, 60
VARIANTES = ("delta", "delta_materializado", "pg_repeatable_read", "pg_serializable")


def _delta(ruta: str, yo: int, materializar: bool, barrera, resultado) -> None:
    from deltalake import CommitProperties, DeltaTable
    from deltalake.exceptions import CommitFailedError

    from acid.cargas import saldos

    while True:
        barrera.wait()                              # ronda nueva preparada
        dt = DeltaTable(ruta)
        s = saldos(dt)
        barrera.wait()                              # los dos ya leyeron la misma versión
        if s[0] + s[1] < RETIRO:
            resultado.put("sin_retiro")
            continue
        otro = 1 - yo
        filas = {"cuenta": [yo, otro] if materializar else [yo], "d": [-RETIRO, 0] if materializar else [-RETIRO]}
        try:
            (dt.merge(pa.table(filas), "t.cuenta = s.cuenta", "s", "t",
                      commit_properties=CommitProperties(max_commit_retries=10))
             .when_matched_update({"saldo": "t.saldo + s.d"}).execute())
            resultado.put("ok")
        except CommitFailedError:
            resultado.put("rechazo")
        except OSError:                             # carrera de Windows al crear el mismo archivo del registro
            resultado.put("incierto")


def _pg(nivel: str, yo: int, barrera, resultado) -> None:
    import psycopg2
    import psycopg2.errors

    con = psycopg2.connect("")
    while True:
        barrera.wait()
        cur = con.cursor()
        cur.execute(f"BEGIN ISOLATION LEVEL {nivel}")
        cur.execute("select sum(saldo) from sesgo.cuenta")
        suma = cur.fetchone()[0]
        barrera.wait()
        try:
            if suma < RETIRO:
                con.rollback()
                resultado.put("sin_retiro")
                continue
            cur.execute("update sesgo.cuenta set saldo = saldo - %s where id = %s", (RETIRO, yo))
            con.commit()
            resultado.put("ok")
        except psycopg2.errors.SerializationFailure:
            con.rollback()
            resultado.put("rechazo")


def ejecutar(variante: str, rondas: int, dir_trabajo: Path | None = None) -> dict:
    ctx = mp.get_context("spawn")
    barrera, resultado = ctx.Barrier(3), ctx.Queue()
    tmp = Path(dir_trabajo or tempfile.mkdtemp(prefix="sesgo_"))
    ruta = tmp / "cuentas"
    if variante.startswith("delta"):
        from deltalake import DeltaTable, write_deltalake

        def reiniciar() -> None:
            datos = pa.table({"cuenta": pa.array([0, 1], pa.int64()), "saldo": pa.array([INICIAL] * 2, pa.int64())})
            write_deltalake(ruta, datos, mode="overwrite", partition_by=["cuenta"])

        def suma() -> int:
            from acid.cargas import saldos

            return sum(saldos(DeltaTable(ruta)).values())

        if ruta.exists():
            shutil.rmtree(ruta)
        args = [(str(ruta), i, variante == "delta_materializado", barrera, resultado) for i in (0, 1)]
        objetivo = _delta
    else:
        import psycopg2

        con = psycopg2.connect("")
        con.autocommit = True
        cur = con.cursor()
        cur.execute("create schema if not exists sesgo; drop table if exists sesgo.cuenta;"
                    "create table sesgo.cuenta (id int primary key, saldo int not null)")

        def reiniciar() -> None:
            cur.execute("truncate sesgo.cuenta; insert into sesgo.cuenta values (0, %s), (1, %s)", (INICIAL, INICIAL))

        def suma() -> int:
            cur.execute("select sum(saldo) from sesgo.cuenta")
            return cur.fetchone()[0]

        nivel = "REPEATABLE READ" if variante == "pg_repeatable_read" else "SERIALIZABLE"
        args = [(nivel, i, barrera, resultado) for i in (0, 1)]
        objetivo = _pg
    procs = [ctx.Process(target=objetivo, args=a, daemon=True) for a in args]
    for p in procs:
        p.start()
    cuenta = {"rondas": rondas, "regla_rota": 0, "ok": 0, "rechazo": 0, "incierto": 0, "sin_retiro": 0}
    t0 = time.perf_counter()
    try:
        for _ in range(rondas):
            reiniciar()
            barrera.wait()
            barrera.wait()
            for _ in range(2):
                cuenta[resultado.get(timeout=60)] += 1
            cuenta["regla_rota"] += suma() < 0
    finally:
        for p in procs:
            p.kill()
    cuenta["segundos"] = round(time.perf_counter() - t0, 1)
    cuenta["variante"] = variante
    if dir_trabajo is None:
        shutil.rmtree(tmp, ignore_errors=True)
    return cuenta


def main() -> None:
    p = argparse.ArgumentParser(description="Rondas de sesgo de escritura")
    p.add_argument("--variante", choices=VARIANTES, nargs="+", default=list(VARIANTES))
    p.add_argument("--rondas", type=int, default=200)
    p.add_argument("--salida", type=Path)
    a = p.parse_args()
    r = [ejecutar(v, a.rondas) for v in a.variante]
    texto = json.dumps(r, indent=2, ensure_ascii=False)
    if a.salida:
        a.salida.write_text(texto + "\n", encoding="utf-8")
    print(texto)


if __name__ == "__main__":
    main()
