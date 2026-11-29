"""Junta las mediciones de reports/mediciones/sf<SF>/ en reports/resultados.json.

    python -m lab_lakehouse.resumen --sf 10

- Verifica que cada consulta devuelve la misma suma de control en todas las combinaciones (referencia:
  DuckDB sobre pq_base). Una consulta que no coincide queda fuera de las comparaciones de tiempo.
- Por combinación y consulta: mediana, mínimo y máximo de las repeticiones.
- Tiempo total = suma de las medianas de las 22 consultas; intervalo al 95 % por bootstrap (se remuestrean las
  repeticiones de cada consulta, 10.000 veces, semilla fija). Lo mismo para el cociente variante / base.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import numpy as np

from lab_lakehouse import DATOS, REPORTES
from lab_lakehouse.variantes import VARIANTES, ruta_variante

REMUESTREOS = 10_000
REFERENCIA = ("duckdb", "pq_base", "parquet", "")

# (nombre del efecto, combinación medida, combinación base) — motor aparte
EFECTOS = [
    ("compresión snappy (vs zstd)", ("pq_snappy", "parquet"), ("pq_base", "parquet")),
    ("grupos de 16.384 filas (vs 122.880)", ("pq_grupos_16k", "parquet"), ("pq_base", "parquet")),
    ("grupos de 1.048.576 filas (vs 122.880)", ("pq_grupos_1m", "parquet"), ("pq_base", "parquet")),
    ("archivos de 8 MB (vs 256 MB)", ("pq_archivos_8mb", "parquet"), ("pq_base", "parquet")),
    ("ordenado por fecha (Parquet)", ("pq_ordenado", "parquet"), ("pq_base", "parquet")),
    ("particionado por l_shipmode (Parquet)", ("pq_particionado", "parquet"), ("pq_base", "parquet")),
    ("Delta completo (vs Parquet de DuckDB)", ("delta_base", "delta"), ("pq_base", "parquet")),
    ("escritor delta-rs, leído como Parquet", ("delta_base", "archivos"), ("pq_base", "parquet")),
    ("protocolo Delta (mismos archivos)", ("delta_base", "delta"), ("delta_base", "archivos")),
    ("ordenado por fecha (Delta)", ("delta_ordenado", "delta"), ("delta_base", "delta")),
    ("Z-order (vs Delta sin ordenar)", ("delta_zorder", "delta"), ("delta_base", "delta")),
    ("Z-order (vs Delta ordenado)", ("delta_zorder", "delta"), ("delta_ordenado", "delta")),
    ("particionado por l_shipmode (Delta)", ("delta_particionado", "delta"), ("delta_base", "delta")),
]


def clave(motor: str, variante: str, modo: str, etiqueta: str = "") -> str:
    return "|".join([motor, variante, modo, etiqueta])


def cargar(carpeta: Path) -> dict[str, dict]:
    out = {}
    for f in sorted(carpeta.glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        etiqueta = f.stem.split("__")[3] if f.stem.count("__") == 3 else ""
        out[clave(r["motor"], r["variante"], r["modo"], etiqueta)] = r
    return out


def tiempos_por_consulta(r: dict) -> dict[int, list[float]]:
    t: dict[int, list[float]] = {}
    for e in r["ejecuciones"]:
        if e["q"]:
            t.setdefault(e["q"], []).append(e["s"])
    return t


def _boot_totales(t: dict[int, list[float]], qs: list[int], rng: np.random.Generator) -> np.ndarray:
    total = np.zeros(REMUESTREOS)
    for q in qs:
        x = np.asarray(t[q])
        idx = rng.integers(0, len(x), size=(REMUESTREOS, len(x)))
        total += np.median(x[idx], axis=1)
    return total


def _ic(x: np.ndarray) -> list[float]:
    return [round(float(np.percentile(x, 2.5)), 4), round(float(np.percentile(x, 97.5)), 4)]


def resumir(sf: float, reportes: Path = REPORTES, datos: Path = DATOS) -> dict:
    med = cargar(reportes / "mediciones" / f"sf{sf:g}")
    ref = med[clave(*REFERENCIA)]["sumas"]
    qs_todas = sorted(int(q) for q in ref)

    discrepancias = []
    for k, r in med.items():
        for q in qs_todas:
            obtenida = r["sumas"].get(str(q))
            if obtenida != ref[str(q)]:
                discrepancias.append({"combinacion": k, "q": q, "esperada": ref[str(q)], "obtenida": obtenida})
        malas = [e for e in r["ejecuciones"] if e["q"] and not e["suma_ok"]]
        for e in malas:
            discrepancias.append({"combinacion": k, "q": e["q"], "rep": e["rep"],
                                  "motivo": "cambió entre repeticiones"})
    excluidas = sorted({d["q"] for d in discrepancias})
    qs = [q for q in qs_todas if q not in excluidas]

    rng = np.random.default_rng(20261129)
    combinaciones, boots = {}, {}
    for k, r in med.items():
        t = tiempos_por_consulta(r)
        consultas = {}
        for q in qs_todas:
            bytes_so = [e["bytes_so"] for e in r["ejecuciones"] if e["q"] == q]
            consultas[str(q)] = {"mediana_s": round(statistics.median(t[q]), 5), "min_s": min(t[q]),
                                 "max_s": max(t[q]), "n": len(t[q]),
                                 "bytes_so_mediana": int(statistics.median(bytes_so)),
                                 "perfil": r["perfil"].get(str(q), {}), "filas": r["filas"][str(q)]}
        boots[k] = _boot_totales(t, qs, rng)
        totales_rep = {}
        for e in r["ejecuciones"]:
            if e["q"] in qs:
                totales_rep[e["rep"]] = totales_rep.get(e["rep"], 0) + e["s"]
        combinaciones[k] = {
            "motor": r["motor"], "variante": r["variante"], "modo": r["modo"], "version_motor": r["version_motor"],
            "inicio_utc": r["inicio_utc"], "reps": r["reps"],
            "total_s": round(sum(consultas[str(q)]["mediana_s"] for q in qs), 4), "total_ic95_s": _ic(boots[k]),
            "total_por_rep_s": [round(totales_rep[x], 4) for x in sorted(totales_rep)],
            # > 1: las repeticiones se fueron haciendo más lentas dentro de la misma combinación
            "tendencia_ultima_vs_primera": round(totales_rep[max(totales_rep)] / totales_rep[min(totales_rep)], 3),
            "carga_ajena_mediana": statistics.median(e["carga_ajena"] for e in r["ejecuciones"] if e["q"] == 0),
            "bytes_so_total": sum(consultas[str(q)]["bytes_so_mediana"] for q in qs),
            "bytes_motor_total": sum(int(consultas[str(q)]["perfil"].get("bytes_leidos") or 0) for q in qs),
            "consultas": consultas}

    efectos = []
    for motor in ("duckdb", "datafusion"):
        for nombre, (var, modo), (var_b, modo_b) in EFECTOS:
            a, b = clave(motor, var, modo), clave(motor, var_b, modo_b)
            if a not in combinaciones or b not in combinaciones:
                continue
            ca, cb = combinaciones[a], combinaciones[b]
            por_q = {}
            for q in qs:
                qa, qb = ca["consultas"][str(q)], cb["consultas"][str(q)]
                claro = qa["max_s"] < qb["min_s"] or qa["min_s"] > qb["max_s"]
                por_q[str(q)] = {"cociente": round(qa["mediana_s"] / qb["mediana_s"], 4), "claro": claro}
            efectos.append({"efecto": nombre, "motor": motor, "medida": a, "base": b,
                            "cociente_total": round(ca["total_s"] / cb["total_s"], 4),
                            "cociente_ic95": _ic(boots[a] / boots[b]), "por_consulta": por_q})

    deriva = {}
    for motor in ("duckdb", "datafusion"):
        a, b = clave(motor, "pq_base", "parquet", "control"), clave(motor, "pq_base", "parquet")
        if a in combinaciones and b in combinaciones:
            deriva[motor] = {"cociente_control": round(combinaciones[a]["total_s"] / combinaciones[b]["total_s"], 4),
                             "ic95": _ic(boots[a] / boots[b])}

    almacenamiento = {}
    fichas = reportes / "variantes" / f"sf{sf:g}"
    for nombre in VARIANTES:
        ficha, copia = ruta_variante(sf, nombre, datos) / "variante.json", fichas / f"{nombre}.json"
        if ficha.exists():  # data/ no se versiona: se guarda una copia de la ficha en reports/
            fichas.mkdir(parents=True, exist_ok=True)
            copia.write_text(ficha.read_text(encoding="utf-8"), encoding="utf-8")
        if copia.exists():
            f = json.loads(copia.read_text(encoding="utf-8"))
            almacenamiento[nombre] = {k: f[k] for k in ("segundos_escritura", "bytes_total", "archivos_total", "tablas",
                                                         "extra")}
    una = next(iter(med.values()))
    return {"sf": sf, "maquina": una["maquina"], "referencia": clave(*REFERENCIA), "consultas": qs_todas,
            "consultas_comparadas": qs, "consultas_excluidas": excluidas, "discrepancias": discrepancias,
            "remuestreos_bootstrap": REMUESTREOS, "variantes": {n: v.descripcion for n, v in VARIANTES.items()},
            "almacenamiento": almacenamiento, "deriva": deriva, "efectos": efectos, "combinaciones": combinaciones}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sf", type=float, default=10)
    ap.add_argument("--salida", type=Path, default=REPORTES / "resultados.json")
    args = ap.parse_args()
    r = resumir(args.sf)
    args.salida.write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(r['combinaciones'])} combinaciones, {len(r['consultas_comparadas'])} consultas comparadas, "
          f"{len(r['discrepancias'])} discrepancias de suma de control")
    for e in r["efectos"]:
        print(f"{e['motor']:10s} {e['efecto']:42s} x{e['cociente_total']:.3f}  IC95 {e['cociente_ic95']}")
    print("deriva:", r["deriva"])


if __name__ == "__main__":
    main()
