"""Campaña completa: cada combinación (variante × motor × modo) en un proceso nuevo, una tras otra.

    python -m lab_lakehouse.campana --sf 10 --reps 5

Un proceso por combinación evita que la memoria o las cachés de una variante favorezcan a la siguiente. La
referencia (pq_base) se mide al principio **y** al final (etiqueta ``control``): si las dos difieren mucho, la
máquina cambió durante la campaña (otra carga de trabajo, temperatura) y hay que repetir.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

from lab_lakehouse.medir import ruta_medicion
from lab_lakehouse.motores import MODOS
from lab_lakehouse.variantes import VARIANTES


def combinaciones(motores: list[str], variantes: list[str]) -> list[tuple[str, str, str, str]]:
    out = []
    for motor in motores:
        for nombre in variantes:
            for modo in MODOS[VARIANTES[nombre].formato]:
                out.append((motor, nombre, modo, ""))
        if "pq_base" in variantes:
            out.append((motor, "pq_base", "parquet", "control"))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sf", type=float, default=10)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--motores", nargs="*", default=["duckdb", "datafusion"])
    ap.add_argument("--variantes", nargs="*", default=list(VARIANTES))
    ap.add_argument("--rehacer", action="store_true", help="vuelve a medir aunque exista el JSON")
    args = ap.parse_args()
    for motor, variante, modo, etiqueta in combinaciones(args.motores, args.variantes):
        if ruta_medicion(args.sf, variante, motor, modo, etiqueta).exists() and not args.rehacer:
            print(f"ya medido: {motor} {variante} {modo} {etiqueta}", flush=True)
            continue
        cmd = [sys.executable, "-m", "lab_lakehouse.medir", "--sf", str(args.sf), "--variante", variante,
               "--motor", motor, "--modo", modo, "--reps", str(args.reps)]
        if etiqueta:
            cmd += ["--etiqueta", etiqueta]
        subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
