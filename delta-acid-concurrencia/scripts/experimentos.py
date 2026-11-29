"""Batería completa: campañas con procesos que mueren, control positivo, barrido de contención y sesgo de escritura.

    python scripts/experimentos.py --minutos 4            # resultados en reports/
    python scripts/experimentos.py --minutos 0.5 --rapido # comprobación corta

El sesgo de escritura en PostgreSQL solo se ejecuta si hay variables PG* de una base desechable.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
from acid import sesgo  # noqa: E402
from acid.campana import Campana, argumentos  # noqa: E402

CAMPANAS = [
    ("relativo_particionado", ["--modo", "relativo"]),
    ("absoluto_particionado", ["--modo", "absoluto"]),
    ("relativo_un_archivo", ["--modo", "relativo", "--sin-particiones"]),
]


def correr(nombre: str, extra: list[str], datos: Path) -> dict:
    c = Campana(argumentos(["--nombre", nombre, "--datos", str(datos), *extra]))
    try:
        r = c.ejecutar()
    finally:
        c.cerrar()
    b = r["banco"]
    print(f"{nombre}: correcto={r['correcto']} versiones={b['versiones']} anomalias={b['anomalias_por_tipo']}",
          flush=True)
    return r


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--minutos", type=float, default=4)
    p.add_argument("--datos", type=Path, default=RAIZ / "data")
    p.add_argument("--rondas", type=int, default=200)
    p.add_argument("--rapido", action="store_true", help="barrido corto")
    a = p.parse_args()
    seg = str(a.minutos * 60)
    rep = RAIZ / "reports"
    rep.mkdir(exist_ok=True)
    t0 = time.time()

    def guardar(nombre: str, obj) -> None:
        (rep / nombre).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    # 1. Corrección con procesos que mueren (escritores, agregadores y compactador) cada ~2 s.
    campanas = {n: correr(n, [*x, "--segundos", seg, "--escritores", "6", "--matar-cada", "2"], a.datos)
                for n, x in CAMPANAS}
    # 2. Control positivo: el verificador tiene que encontrar actualizaciones perdidas.
    campanas["control_lectura_vieja"] = correr(
        "control_lectura_vieja", ["--modo", "lectura_vieja", "--segundos", str(min(60.0, a.minutos * 60)),
                                  "--escritores", "6", "--agregadores", "0"], a.datos)
    guardar("campanas.json", campanas)
    # 3. Contención: cuánto se confirma y cuánto se rechaza según escritores y forma de la tabla.
    barrido = []
    for particiones in (True, False):
        for n in ((1, 4, 16) if a.rapido else (1, 2, 4, 8, 16)):
            extra = ["--escritores", str(n), "--segundos", "15" if a.rapido else "40", "--agregadores", "0",
                     "--sin-lector", "--sin-compactar", "--reintentos", "10"]
            if not particiones:
                extra.append("--sin-particiones")
            r = correr(f"contencion_{'part' if particiones else 'unico'}_{n}", extra, a.datos)
            t = r["banco"]["transferencias"]
            barrido.append({"particionado": particiones, "escritores": n, "correcto": r["correcto"],
                            "confirmadas_por_segundo": r["banco"]["confirmadas_por_segundo"],
                            "tasa_de_rechazo": t["tasa_de_rechazo"], "latencia_ok_s": t["latencia_ok_s"],
                            "commits_con_reintento": r["banco"]["commits_con_reintento"]})
    guardar("contencion.json", barrido)
    # 4. Sesgo de escritura.
    variantes = [v for v in sesgo.VARIANTES if v.startswith("delta") or os.getenv("PGHOST")]
    guardar("sesgo.json", [sesgo.ejecutar(v, a.rondas) for v in variantes])
    guardar("entorno.json", {"cpu_logicas": os.cpu_count(), "plataforma": sys.platform,
                             "python": sys.version.split()[0], "deltalake": __import__("deltalake").__version__,
                             "minutos_por_campana": a.minutos, "duracion_total_min": round((time.time() - t0) / 60, 1)})
    ok = all(c["correcto"] for n, c in campanas.items() if not n.startswith("control"))
    ok = ok and not campanas["control_lectura_vieja"]["correcto"]
    print("CORRECTO" if ok else "REVISAR")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
