"""Una campaña: crea las tablas, lanza escritores, lector y compactador, mata procesos al azar y verifica al final.

    python -m acid.campana --nombre prueba --segundos 60 --escritores 6 --matar-cada 3
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import site
import subprocess
import sys
import time
from pathlib import Path

from acid.cargas import MODOS, crear_banco, crear_conjunto
from acid.comprobar import comprobar_banco, comprobar_conjunto

SRC = Path(__file__).resolve().parents[1]


def entorno() -> tuple[str, dict]:
    """Intérprete base (no el lanzador del entorno virtual): así matar el proceso mata de verdad al que escribe."""
    rutas = [str(SRC), *site.getsitepackages()]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(rutas), "PYTHONUTF8": "1", "PYTHONWARNINGS": "ignore"}
    return getattr(sys, "_base_executable", sys.executable), env


class Campana:
    def __init__(self, a: argparse.Namespace):
        self.a = a
        self.dir = a.datos / a.nombre
        self.py, self.env = entorno()
        self.procs: dict[str, tuple[subprocess.Popen, list[str]]] = {}
        self.azar = random.Random(a.semilla)
        self.muertes: list[dict] = []

    def lanzar(self, nombre: str, args: list[str]) -> None:
        log = (self.dir / "procesos.log").open("ab")
        p = subprocess.Popen([self.py, "-m", "acid.cargas", *args, "--parar", str(self.dir / "parar")], env=self.env,
                             stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        self.procs[nombre] = (p, args)

    def preparar(self) -> None:
        if self.dir.exists():
            shutil.rmtree(self.dir)
        self.dir.mkdir(parents=True)
        crear_banco(self.dir / "banco", self.a.cuentas, 1000, not self.a.sin_particiones)
        crear_conjunto(self.dir / "conjunto")
        comun = ["--reintentos", str(self.a.reintentos)]
        banco = ["--tabla", str(self.dir / "banco"), "--cuentas", str(self.a.cuentas), *comun]
        for i in range(self.a.escritores):
            semilla = str(self.a.semilla * 100 + i)
            self.lanzar(f"banco{i}", ["banco", *banco, "--modo", self.a.modo, "--semilla", semilla,
                                      "--historial", str(self.dir / f"h_banco_{i}.jsonl")])
        for i in range(self.a.agregadores):
            self.lanzar(f"conjunto{i}", ["conjunto", "--tabla", str(self.dir / "conjunto"), *comun,
                                         "--historial", str(self.dir / f"h_conjunto_{i}.jsonl")])
        if self.a.lector:
            self.lanzar("lector", ["lector", *banco, "--semilla", str(self.a.semilla),
                                   "--historial", str(self.dir / "h_banco_lector.jsonl")])
        if self.a.compactar:
            # En el banco cada MERGE reescribe el archivo de su partición: casi nunca hay nada que juntar.
            # En el conjunto cada alta crea un archivo pequeño: ahí la compactación sí compite con los escritores.
            self.lanzar("mantenimiento", ["mantenimiento", *banco, "--historial",
                                          str(self.dir / "h_banco_mantenimiento.jsonl")])
            if self.a.agregadores:
                self.lanzar("mantenimiento_conjunto", ["mantenimiento", "--tabla", str(self.dir / "conjunto"), *comun,
                                                       "--historial", str(self.dir / "h_conjunto_mantenimiento.jsonl")])

    def ejecutar(self) -> dict:
        self.preparar()
        t0 = time.monotonic()
        proxima = t0 + self.a.matar_cada if self.a.matar_cada else float("inf")
        while time.monotonic() - t0 < self.a.segundos:
            time.sleep(0.05)
            if time.monotonic() >= proxima:
                nombre = self.azar.choice([n for n in self.procs if n != "lector"])
                p, args = self.procs[nombre]
                p.kill()
                p.wait()
                self.muertes.append({"t": round(time.monotonic() - t0, 2), "proceso": nombre})
                self.lanzar(nombre, args)
                proxima = time.monotonic() + self.azar.uniform(0.5, 1.5) * self.a.matar_cada
            for nombre, (p, _) in list(self.procs.items()):
                if p.poll() is not None:
                    raise RuntimeError(f"{nombre} terminó solo con código {p.returncode}: ver procesos.log")
        (self.dir / "parar").touch()
        for p, _ in self.procs.values():
            p.wait(timeout=120)
        segundos = time.monotonic() - t0
        r = {
            "config": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(self.a).items()},
            "segundos": round(segundos, 1),
            "procesos_matados": len(self.muertes),
            "banco": comprobar_banco(self.dir / "banco", sorted(self.dir.glob("h_banco*.jsonl"))),
            "conjunto": comprobar_conjunto(self.dir / "conjunto", sorted(self.dir.glob("h_conjunto*.jsonl")))
            if self.a.agregadores else None,
        }
        r["banco"]["confirmadas_por_segundo"] = round(r["banco"]["transferencias"]["ok"] / segundos, 2)
        r["correcto"] = r["banco"]["correcto"] and (r["conjunto"] is None or r["conjunto"]["correcto"])
        (self.dir / "muertes.json").write_text(json.dumps(self.muertes), encoding="utf-8")
        (self.dir / "resultado.json").write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
        return r

    def cerrar(self) -> None:
        for p, _ in self.procs.values():
            if p.poll() is None:
                p.kill()


def argumentos(lista: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Campaña de concurrencia contra Delta Lake")
    p.add_argument("--nombre", required=True)
    p.add_argument("--datos", type=Path, default=Path("data"))
    p.add_argument("--segundos", type=float, default=60)
    p.add_argument("--escritores", type=int, default=6)
    p.add_argument("--agregadores", type=int, default=2)
    p.add_argument("--cuentas", type=int, default=8)
    p.add_argument("--modo", choices=MODOS, default="relativo")
    p.add_argument("--reintentos", type=int, default=10)
    p.add_argument("--sin-particiones", action="store_true")
    p.add_argument("--matar-cada", type=float, default=0, help="segundos medios entre muertes (0: ninguna)")
    p.add_argument("--sin-lector", dest="lector", action="store_false")
    p.add_argument("--sin-compactar", dest="compactar", action="store_false")
    p.add_argument("--semilla", type=int, default=1)
    return p.parse_args(lista)


def main() -> None:
    c = Campana(argumentos())
    try:
        r = c.ejecutar()
    finally:
        c.cerrar()
    b = r["banco"]
    print(json.dumps({"correcto": r["correcto"], "anomalias": b["anomalias_por_tipo"], "versiones": b["versiones"],
                      "transferencias": b["transferencias"], "matados": r["procesos_matados"],
                      "conjunto": r["conjunto"] and r["conjunto"]["anomalias_por_tipo"]}, indent=1, ensure_ascii=False))
    sys.exit(0 if r["correcto"] else 1)


if __name__ == "__main__":
    main()
