"""Batería completa → reports/.

    python scripts/experimentos.py                 # completa (~20 min)
    python scripts/experimentos.py --rapido        # comprobación corta

1. fuga: carga incremental día a día de un mundo de 20.000 clientes, comprobación contra la reconstrucción completa y
   contra la referencia en Python, y el experimento de modelos con las tres uniones.
2. escala: con 10.000, 50.000 y 200.000 clientes, carga histórica de golpe y luego 30 días de lotes diarios; coste de
   cada lote frente a reconstruir todo, y que ambos caminos dan lo mismo.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import statistics
import sys
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
from bitemporal import pit, referencia  # noqa: E402
from bitemporal.generador import DIA, Parametros, generar  # noqa: E402
from bitemporal.motor import Almacen  # noqa: E402


def por_dia(ev: pa.Table) -> tuple[pa.Table, list[int]]:
    ev = ev.append_column("dia", pc.divide(ev["llegada"], DIA).cast(pa.int64()))
    return ev, sorted(set(ev["dia"].to_pylist()))


def diferencias(alm: Almacen) -> int:
    alm.sql("create or replace table h_inc as select * from historia")
    alm.reconstruir()
    return alm.sql("select (select count(*) from (from h_inc except all from historia)) + "
                   "(select count(*) from (from historia except all from h_inc))")[0][0]


def contra_referencia(alm: Almacen, ev: pa.Table, n: int, semilla: int = 1) -> dict:
    """Claves al azar recalculadas con la implementación de referencia en Python."""
    claves = alm.sql("select distinct cliente, atributo from historia")
    muestra = random.Random(semilla).sample(claves, min(n, len(claves)))
    distintas = 0
    for cliente, atributo in muestra:
        sel = ev.filter(pc.and_(pc.equal(ev["cliente"], cliente), pc.equal(ev["atributo"], atributo)))
        esperado = referencia.historia(sel.drop_columns(["dia"]).to_pylist() if "dia" in sel.column_names
                                       else sel.to_pylist())
        visto = set(alm.sql("select cliente, atributo, valor, vd, vh, sd, sh from historia where cliente = ? and "
                            "atributo = ?", [cliente, atributo]))
        distintas += esperado != visto
    return {"claves_comprobadas": len(muestra), "claves_distintas": distintas}


def fuga(clientes: int) -> dict:
    ev, verdad = generar(Parametros(clientes=clientes))
    ev, dias = por_dia(ev)
    alm = Almacen()
    t0 = time.perf_counter()
    for d in dias:
        alm.cargar(ev.filter(pc.equal(ev["dia"], d)))
    seg = time.perf_counter() - t0
    tipos = dict(alm.sql("select atributo, count(*) from eventos group by 1 order by 1"))
    r = {
        "clientes": clientes, "eventos": ev.num_rows, "eventos_por_atributo": tipos,
        "anulaciones": alm.sql("select count(*) from eventos where tipo = 'anula'")[0][0],
        "duplicados": alm.sql("select count(*) - count(distinct id) from eventos")[0][0],
        "llegan_despues_de_su_validez_dias_p50_p95": [
            round(x / DIA, 2) for x in alm.sql("select quantile_cont(llegada - vd, 0.5), "
                                               "quantile_cont(llegada - vd, 0.95) from eventos")[0]],
        "lotes_diarios": len(dias), "segundos_carga_incremental": round(seg, 1),
        "filas_historia": alm.sql("select count(*) from historia")[0][0],
        "bajas": sum(1 for b in verdad["baja"].to_pylist() if b >= 0),
    }
    r["diferencias_incremental_vs_completo"] = diferencias(alm)
    r["contra_referencia_python"] = contra_referencia(alm, ev, 400)
    dias_c = [d * DIA for d in range(90, 241, 14)]
    r["modelos"] = pit.evaluar(alm, verdad, dias_c, [d * DIA for d in range(272, 330, 14)])
    r["modelos"]["cortes_entreno_dias"] = [90, 240]
    r["modelos"]["cortes_prueba_dias"] = [272, 328]
    return r


def escala(clientes: int, desde: int = 300, dias_medidos: int = 30) -> dict:
    ev, _ = generar(Parametros(clientes=clientes, semilla=11))
    ev, dias = por_dia(ev)
    alm = Almacen()
    t0 = time.perf_counter()
    alm.cargar(ev.filter(pc.less(ev["dia"], desde)))
    historico = time.perf_counter() - t0
    tiempos, claves = [], []
    for d in [x for x in dias if desde <= x < desde + dias_medidos]:
        t0 = time.perf_counter()
        claves.append(alm.cargar(ev.filter(pc.equal(ev["dia"], d))))
        tiempos.append(time.perf_counter() - t0)
    alm.cargar(ev.filter(pc.greater_equal(ev["dia"], desde + dias_medidos)))     # el resto, sin medir
    alm.sql("create or replace table h_inc as select * from historia")
    rehacer = []
    for _ in range(3):
        t0 = time.perf_counter()
        alm.reconstruir()
        rehacer.append(time.perf_counter() - t0)
    dif = alm.sql("select (select count(*) from (from h_inc except all from historia)) + "
                  "(select count(*) from (from historia except all from h_inc))")[0][0]
    tiempos.sort()
    return {
        "clientes": clientes, "eventos": ev.num_rows, "filas_historia": alm.sql("select count(*) from historia")[0][0],
        "segundos_carga_historica": round(historico, 2), "lotes_medidos": len(tiempos),
        "claves_por_lote_mediana": statistics.median(claves),
        "segundos_por_lote": {"p50": round(statistics.median(tiempos), 3),
                              "p95": round(tiempos[int(0.95 * (len(tiempos) - 1))], 3), "max": round(tiempos[-1], 3)},
        "segundos_reconstruccion_completa": {"mediana": round(statistics.median(rehacer), 2),
                                             "min": round(min(rehacer), 2), "max": round(max(rehacer), 2)},
        "diferencias_incremental_vs_completo": dif,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--rapido", action="store_true")
    a = p.parse_args()
    rep = RAIZ / "reports"
    rep.mkdir(exist_ok=True)

    def guardar(nombre: str, obj) -> None:
        (rep / nombre).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    t0 = time.time()
    f = fuga(3000 if a.rapido else 20_000)
    guardar("fuga.json", f)
    print("fuga:", json.dumps({k: v["auc_en_produccion"] for k, v in f["modelos"]["estrategias"].items()}), flush=True)
    esc = []
    for n in ((2000, 8000) if a.rapido else (10_000, 50_000, 200_000)):
        esc.append(escala(n))
        print("escala:", json.dumps(esc[-1]), flush=True)
        guardar("escala.json", esc)
    import duckdb
    import sklearn

    guardar("entorno.json", {"cpu_logicas": os.cpu_count(), "cpu": platform.processor(), "sistema": platform.platform(),
                             "python": platform.python_version(), "duckdb": duckdb.__version__,
                             "scikit_learn": sklearn.__version__, "minutos": round((time.time() - t0) / 60, 1)})
    ok = f["diferencias_incremental_vs_completo"] == 0 and f["contra_referencia_python"]["claves_distintas"] == 0
    ok = ok and all(e["diferencias_incremental_vs_completo"] == 0 for e in esc)
    print("CORRECTO" if ok else "REVISAR")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
