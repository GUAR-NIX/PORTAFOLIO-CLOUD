"""Mide las 22 consultas TPC-H sobre una variante con un motor, en un proceso propio.

    python -m lab_lakehouse.medir --sf 10 --variante pq_base --motor duckdb --modo parquet --reps 5

Método:
1. **Calentamiento**: una pasada completa de las 22 consultas. Lee todos los archivos, así la caché de archivos
   del sistema operativo queda caliente (se declara: las cifras son de caché caliente) y se fijan las sumas de
   control de referencia de este motor y esta variante.
2. **Repeticiones**: ``reps`` pasadas; dentro de cada una, las 22 consultas en orden (q1…q22), no la misma consulta
   seguida, para no favorecer a ninguna con cachés internas recién llenas. Cada resultado se vuelve a verificar
   contra la suma de control del calentamiento.
3. **Perfil**: una pasada más con el perfilador del motor (DuckDB JSON / EXPLAIN ANALYZE de DataFusion), aparte de
   las cronometradas porque perfilar añade trabajo.

Por cada ejecución se guarda el tiempo de pared (``perf_counter``, de enviar el SQL a tener el resultado Arrow
completo, planificación incluida), los bytes que el proceso pidió al sistema de archivos (``psutil``:
ReadTransferCount en Windows, incluye lecturas servidas desde la caché del SO) y la carga de CPU ajena al proceso.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import time
from pathlib import Path

import psutil

from lab_lakehouse import DATOS, REPORTES
from lab_lakehouse.generar import consultas
from lab_lakehouse.motores import MOTORES, version
from lab_lakehouse.sumas import suma_control
from lab_lakehouse.variantes import VARIANTES, ruta_variante


class Carga:
    """CPU que usaron otros procesos durante un intervalo, como fracción de todos los hilos."""

    def __init__(self) -> None:
        self.proc = psutil.Process()
        self.t0 = time.perf_counter()
        self.sis0 = psutil.cpu_times()
        self.prc0 = self.proc.cpu_times()

    def ajena(self) -> float:
        pared = time.perf_counter() - self.t0
        sis, prc = psutil.cpu_times(), self.proc.cpu_times()
        ocupado = (sis.user - self.sis0.user) + (sis.system - self.sis0.system)
        propio = (prc.user - self.prc0.user) + (prc.system - self.prc0.system)
        return round(max(ocupado - propio, 0) / (pared * psutil.cpu_count()), 3) if pared > 0 else 0.0


def maquina() -> dict:
    mem = psutil.virtual_memory()
    return {"procesador": platform.processor(), "hilos": psutil.cpu_count(),
            "nucleos": psutil.cpu_count(logical=False), "memoria_gb": round(mem.total / 1024**3, 1),
            "memoria_libre_gb_al_empezar": round(mem.available / 1024**3, 1), "so": platform.platform(),
            "python": platform.python_version()}


def medir(sf: float, variante: str, motor: str, modo: str, reps: int = 5, datos: Path = DATOS,
          solo: list[int] | None = None) -> dict:
    v = VARIANTES[variante]
    carpeta = ruta_variante(sf, variante, datos)
    qs = {n: q for n, q in consultas().items() if not solo or n in solo}
    proc = psutil.Process()
    t_inicio = time.time()
    m = MOTORES[motor](carpeta, v, modo)

    referencia, filas, calentamiento = {}, {}, {}
    for n, q in qs.items():
        t0 = time.perf_counter()
        tabla = m.ejecutar(q)
        calentamiento[n] = round(time.perf_counter() - t0, 5)
        referencia[n], filas[n] = suma_control(tabla), tabla.num_rows

    ejecuciones = []
    for r in range(1, reps + 1):
        carga = Carga()
        for n, q in qs.items():
            io0 = proc.io_counters()
            t0 = time.perf_counter()
            tabla = m.ejecutar(q)
            seg = time.perf_counter() - t0
            io1 = proc.io_counters()
            ok = suma_control(tabla) == referencia[n]
            ejecuciones.append({"rep": r, "q": n, "s": round(seg, 5), "bytes_so": io1.read_bytes - io0.read_bytes,
                                "lecturas_so": io1.read_count - io0.read_count, "suma_ok": ok})
        ejecuciones.append({"rep": r, "q": 0, "carga_ajena": carga.ajena()})

    perfil = {}
    for n, q in qs.items():
        try:
            perfil[n] = m.perfilar(q)
        except Exception as e:  # el perfil es informativo; un fallo no invalida los tiempos
            perfil[n] = {"error": str(e)[:300]}

    return {"sf": sf, "variante": variante, "motor": motor, "modo": modo, "version_motor": version(motor),
            "reps": reps, "inicio_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t_inicio)),
            "segundos_total": round(time.time() - t_inicio, 1), "maquina": maquina(), "pid": os.getpid(),
            "sumas": referencia, "filas": filas, "calentamiento_s": calentamiento,
            "ejecuciones": ejecuciones, "perfil": perfil}


def ruta_medicion(sf: float, variante: str, motor: str, modo: str, etiqueta: str = "",
                  reportes: Path = REPORTES) -> Path:
    sufijo = f"__{etiqueta}" if etiqueta else ""
    return reportes / "mediciones" / f"sf{sf:g}" / f"{motor}__{variante}__{modo}{sufijo}.json"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sf", type=float, default=10)
    ap.add_argument("--variante", required=True, choices=list(VARIANTES))
    ap.add_argument("--motor", required=True, choices=list(MOTORES))
    ap.add_argument("--modo", required=True, choices=["parquet", "delta", "archivos"])
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--etiqueta", default="")
    ap.add_argument("--solo", type=int, nargs="*")
    args = ap.parse_args()
    r = medir(args.sf, args.variante, args.motor, args.modo, args.reps, solo=args.solo)
    destino = ruta_medicion(args.sf, args.variante, args.motor, args.modo, args.etiqueta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    tiempos = [e["s"] for e in r["ejecuciones"] if e["q"]]
    print(f"{args.motor:10s} {args.variante:20s} {args.modo:8s} {r['segundos_total']:>7} s  "
          f"suma de tiempos/rep {sum(tiempos) / args.reps:7.2f} s  "
          f"sumas ok {all(e.get('suma_ok', True) for e in r['ejecuciones'])}", flush=True)


if __name__ == "__main__":
    main()
