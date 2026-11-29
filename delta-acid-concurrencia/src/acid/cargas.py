"""Procesos que operan sobre las tablas y anotan cada operación en un historial (JSONL, una línea por evento).

Cada operación deja primero una línea `invocar` y después `ok`, `fallo` o `incierto`:
    ok        el commit terminó y devolvió éxito
    fallo     Delta rechazó el commit por conflicto: con seguridad no se aplicó
    incierto  cualquier otra cosa (error de E/S, proceso muerto): puede haberse aplicado o no
El identificador de la operación viaja en los metadatos del commit, así el verificador sabe qué versión hizo cada una.

    python -m acid.cargas banco --tabla data/banco --historial data/h.jsonl --modo relativo
"""

from __future__ import annotations

import argparse
import json
import os
import random
import time
import uuid
from pathlib import Path

import pyarrow as pa
from deltalake import CommitProperties, DeltaTable, write_deltalake
from deltalake.exceptions import CommitFailedError

MODOS = ("relativo", "absoluto", "lectura_vieja")


class Historial:
    def __init__(self, ruta: Path, rol: str):
        # Windows reutiliza los PID: sin la parte aleatoria, un proceso relanzado repetiría los ids de uno muerto.
        self.proc = f"{rol}.{os.getpid()}.{uuid.uuid4().hex[:8]}"
        self.f = ruta.open("a", encoding="utf-8")
        self.n = 0

    def nuevo(self) -> str:
        self.n += 1
        return f"{self.proc}.{self.n}"

    def anotar(self, tipo: str, op: str | None = None, **datos) -> None:
        self.f.write(json.dumps({"t": time.time(), "proc": self.proc, "tipo": tipo, "op": op, **datos}) + "\n")
        self.f.flush()                     # al sistema operativo: sobrevive a que maten el proceso


def props(op: str, reintentos: int) -> CommitProperties:
    return CommitProperties(custom_metadata={"op": op}, max_commit_retries=reintentos)


def saldos(dt: DeltaTable) -> dict[int, int]:
    t = dt.to_pyarrow_table(engine="datafusion")
    return dict(zip(t["cuenta"].to_pylist(), t["saldo"].to_pylist(), strict=True))


def crear_banco(ruta: Path, cuentas: int, inicial: int, particionado: bool) -> None:
    datos = pa.table({"cuenta": pa.array(range(cuentas), pa.int64()),
                      "saldo": pa.array([inicial] * cuentas, pa.int64())})
    write_deltalake(ruta, datos, partition_by=["cuenta"] if particionado else None,
                    commit_properties=props("inicio", 0))


def crear_conjunto(ruta: Path) -> None:
    write_deltalake(ruta, pa.table({"op": pa.array([], pa.string())}), commit_properties=props("inicio", 0))


def ejecutar(h: Historial, op: str, accion, **datos) -> None:
    h.anotar("invocar", op, **datos)
    try:
        extra = accion() or {}
    except CommitFailedError as e:
        h.anotar("fallo", op, error=str(e).splitlines()[0][:160])
    except Exception as e:  # noqa: BLE001 - lo desconocido se anota como incierto, nunca como fallo
        h.anotar("incierto", op, error=f"{type(e).__name__}: {str(e).splitlines()[0][:160]}")
    else:
        h.anotar("ok", op, **extra)


def transferir(tabla: Path, op: str, a: int, b: int, x: int, modo: str, reintentos: int, azar: random.Random):
    dt = DeltaTable(tabla)
    v = dt.version()
    if modo == "relativo":
        # Delta calcula el saldo nuevo dentro de la transacción.
        fuente = pa.table({"cuenta": pa.array([a, b], pa.int64()), "d": pa.array([-x, x], pa.int64())})
        (dt.merge(fuente, "t.cuenta = s.cuenta", "s", "t", commit_properties=props(op, reintentos))
         .when_matched_update({"saldo": "t.saldo + s.d"}).execute())
        return {"v_leida": v}
    s = saldos(dt)
    nuevos = pa.table({"cuenta": pa.array([a, b], pa.int64()), "saldo": pa.array([s[a] - x, s[b] + x], pa.int64())})
    if modo == "absoluto":
        # Leer, calcular en la aplicación y escribir el valor final, todo sobre la misma instantánea.
        (dt.merge(nuevos, "t.cuenta = s.cuenta", "s", "t", commit_properties=props(op, reintentos))
         .when_matched_update({"saldo": "s.saldo"}).execute())
    else:
        # Control positivo, el error típico: leer, pensar un rato y sobrescribir con una tabla recién abierta.
        time.sleep(azar.uniform(0, 0.05))
        write_deltalake(tabla, nuevos, mode="overwrite", predicate=f"cuenta IN ({a}, {b})",
                        commit_properties=props(op, reintentos))
    return {"v_leida": v, "leido": {str(a): s[a], str(b): s[b]}}


def banco(a: argparse.Namespace, h: Historial, parar) -> None:
    azar = random.Random(a.semilla)
    while not parar():
        x, y = azar.sample(range(a.cuentas), 2)
        cant = azar.randint(1, 10)
        op = h.nuevo()
        ejecutar(h, op, lambda op=op, x=x, y=y, c=cant: transferir(a.tabla, op, x, y, c, a.modo, a.reintentos, azar),
                 f="transferir", a=x, b=y, x=cant)


def conjunto(a: argparse.Namespace, h: Historial, parar) -> None:
    while not parar():
        op = h.nuevo()

        def agregar(op=op):
            write_deltalake(a.tabla, pa.table({"op": [op]}), mode="append", commit_properties=props(op, a.reintentos))

        ejecutar(h, op, agregar, f="agregar")


def lector(a: argparse.Namespace, h: Historial, parar) -> None:
    """Lee la versión más reciente y, a veces, una antigua. Anota lo que vio para compararlo con esa versión."""
    azar = random.Random(a.semilla)
    while not parar():
        try:
            dt = DeltaTable(a.tabla)
            if azar.random() < 0.3 and dt.version() > 0:
                dt.load_as_version(azar.randint(0, dt.version()))
            h.anotar("lectura", None, v=dt.version(), saldos={str(k): v for k, v in saldos(dt).items()})
        except Exception as e:  # noqa: BLE001
            h.anotar("lectura_error", None, error=f"{type(e).__name__}: {str(e).splitlines()[0][:160]}")
        time.sleep(0.02)


def mantenimiento(a: argparse.Namespace, h: Historial, parar) -> None:
    """Compacta archivos pequeños en paralelo con los escritores: no debe cambiar ningún dato."""
    while not parar():
        time.sleep(2)
        op = h.nuevo()
        ejecutar(h, op, lambda op=op: {"metricas": DeltaTable(a.tabla).optimize.compact(
            commit_properties=props(op, a.reintentos))}, f="compactar")


def main() -> None:
    p = argparse.ArgumentParser(description="Proceso de carga contra una tabla Delta")
    p.add_argument("rol", choices=["banco", "conjunto", "lector", "mantenimiento"])
    p.add_argument("--tabla", type=Path, required=True)
    p.add_argument("--historial", type=Path, required=True)
    p.add_argument("--modo", choices=MODOS, default="relativo")
    p.add_argument("--reintentos", type=int, default=10)
    p.add_argument("--cuentas", type=int, default=8)
    p.add_argument("--semilla", type=int, default=0)
    p.add_argument("--parar", type=Path, required=True)
    a = p.parse_args()
    h = Historial(a.historial, a.rol)
    {"banco": banco, "conjunto": conjunto, "lector": lector, "mantenimiento": mantenimiento}[a.rol](
        a, h, lambda: a.parar.exists())


if __name__ == "__main__":
    main()
