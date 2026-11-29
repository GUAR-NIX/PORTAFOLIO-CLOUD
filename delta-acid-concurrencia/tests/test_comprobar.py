"""El verificador, con historias construidas a mano: una limpia y una por cada anomalía que debe encontrar."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

from acid.cargas import Historial, crear_banco, crear_conjunto, ejecutar, props, saldos, transferir
from acid.comprobar import comprobar_banco, comprobar_conjunto, leer_historial

AZAR = random.Random(3)


class Banco:
    def __init__(self, tmp: Path):
        self.tabla, self.ruta_h = tmp / "banco", tmp / "h_banco_0.jsonl"
        crear_banco(self.tabla, 4, 100, True)
        self.h = Historial(self.ruta_h, "banco")

    def transferir(self, a=0, b=1, x=5, modo="relativo") -> str:
        op = self.h.nuevo()
        ejecutar(self.h, op, lambda: transferir(self.tabla, op, a, b, x, modo, 0, AZAR), f="transferir", a=a, b=b, x=x)
        return op

    def anotar(self, tipo, op, **d):
        self.h.anotar(tipo, op, **d)

    def comprobar(self) -> dict:
        return comprobar_banco(self.tabla, [self.ruta_h])


@pytest.fixture
def b(tmp_path) -> Banco:
    return Banco(tmp_path)


def test_historia_limpia(b):
    for i in range(12):
        b.transferir(i % 4, (i + 1) % 4, i + 1, "relativo" if i % 2 else "absoluto")
    DeltaTable(b.tabla).optimize.compact(commit_properties=props("compactar", 0))
    b.h.anotar("lectura", None, v=3, saldos={str(k): v for k, v in saldos(_version(b.tabla, 3)).items()})
    r = b.comprobar()
    assert r["correcto"], r["anomalias"]
    # La compactación solo deja commit si había archivos pequeños que juntar; las campañas sí los generan.
    assert r["versiones"] in (12, 13) and r["transferencias"]["ok"] == 12 and r["total_final"] == 400


def _version(tabla, v):
    dt = DeltaTable(tabla)
    dt.load_as_version(v)
    return dt


def test_actualizacion_perdida(b):
    viejo = saldos(DeltaTable(b.tabla))
    b.transferir(0, 1, 7)                                   # otro proceso cambia la cuenta 0
    op = b.h.nuevo()                                        # este escribe a partir de lo que leyó antes
    b.anotar("invocar", op, f="transferir", a=0, b=2, x=3)
    nuevos = pa.table({"cuenta": pa.array([0, 2], pa.int64()), "saldo": pa.array([viejo[0] - 3, viejo[2] + 3],
                                                                                   pa.int64())})
    write_deltalake(b.tabla, nuevos, mode="overwrite", predicate="cuenta IN (0, 2)", commit_properties=props(op, 0))
    b.anotar("ok", op)
    r = b.comprobar()
    assert r["anomalias_por_tipo"] == {"actualizacion_perdida": 1, "total_alterado": 1}


def test_confirmada_pero_perdida(b):
    b.transferir()
    b.anotar("invocar", "fantasma", f="transferir", a=0, b=1, x=1)
    b.anotar("ok", "fantasma")
    assert b.comprobar()["anomalias_por_tipo"] == {"confirmada_y_perdida": 1}


def test_rechazada_pero_aplicada(b):
    op = b.transferir()
    lineas = b.ruta_h.read_text(encoding="utf-8").splitlines()
    fin = json.loads(lineas[-1])
    lineas[-1] = json.dumps({**fin, "tipo": "fallo", "error": "conflicto"})
    b.ruta_h.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    assert b.comprobar()["anomalias_por_tipo"] == {"rechazada_pero_aplicada": 1}, op


def test_aplicada_dos_veces(b):
    op = b.transferir(0, 1, 4)
    dt = DeltaTable(b.tabla)
    (dt.merge(pa.table({"cuenta": [0, 1], "d": [-4, 4]}), "t.cuenta = s.cuenta", "s", "t",
              commit_properties=props(op, 0)).when_matched_update({"saldo": "t.saldo + s.d"}).execute())
    assert b.comprobar()["anomalias_por_tipo"] == {"aplicada_dos_veces": 1}


def test_commit_de_nadie(b):
    dt = DeltaTable(b.tabla)
    (dt.merge(pa.table({"cuenta": [3], "d": [0]}), "t.cuenta = s.cuenta", "s", "t",
              commit_properties=props("desconocido", 0)).when_matched_update({"saldo": "t.saldo + s.d"}).execute())
    assert b.comprobar()["anomalias_por_tipo"] == {"commit_sin_operacion": 1}


def test_lectura_inconsistente(b):
    b.transferir()
    b.h.anotar("lectura", None, v=1, saldos={"0": 100, "1": 100, "2": 100, "3": 100})
    assert b.comprobar()["anomalias_por_tipo"] == {"lectura_inconsistente": 1}


def test_incierta_puede_estar_o_no(b):
    op = b.h.nuevo()
    b.anotar("invocar", op, f="transferir", a=0, b=1, x=2)  # murió antes de escribir nada
    hecha = b.h.nuevo()
    b.anotar("invocar", hecha, f="transferir", a=1, b=2, x=2)
    transferir(b.tabla, hecha, 1, 2, 2, "relativo", 0, AZAR)  # murió después del commit, antes de anotar
    r = b.comprobar()
    assert r["correcto"] and r["transferencias"]["incierto"] == 2


def test_linea_cortada_por_una_muerte(b):
    b.transferir()
    with b.ruta_h.open("a", encoding="utf-8") as f:
        f.write('{"t": 1, "proc": "x", "tipo": "invo')
    ops, _ = leer_historial([b.ruta_h])
    assert len(ops) == 1 and b.comprobar()["correcto"]


def test_huerfanos(b):
    b.transferir()
    destino = next(b.tabla.glob("cuenta=0"))
    (destino / "part-0000-huerfano.parquet").write_bytes(b"x" * 10)
    assert b.comprobar()["huerfanos"] == {"archivos": 1, "bytes": 10}


def test_conjunto(tmp_path):
    tabla, ruta = tmp_path / "conjunto", tmp_path / "h.jsonl"
    crear_conjunto(tabla)
    h = Historial(ruta, "conjunto")
    for _ in range(3):
        op = h.nuevo()
        ejecutar(h, op, lambda op=op: write_deltalake(tabla, pa.table({"op": [op]}), mode="append",
                                                      commit_properties=props(op, 0)), f="agregar")
    assert comprobar_conjunto(tabla, [ruta])["correcto"]
    write_deltalake(tabla, pa.table({"op": [op]}), mode="append", commit_properties=props(op, 0))
    h.anotar("invocar", "perdida", f="agregar")
    h.anotar("ok", "perdida")
    r = comprobar_conjunto(tabla, [ruta])
    assert r["anomalias_por_tipo"] == {"duplicada": 1, "confirmada_y_perdida": 1, "commit_repetido": 1}


def test_un_id_repetido_detiene_la_verificacion(b):
    """Pasó de verdad: Windows reutilizó un PID y dos procesos generaron los mismos ids. Debe pararse, no mezclar."""
    b.transferir()
    lineas = b.ruta_h.read_text(encoding="utf-8")
    b.ruta_h.write_text(lineas + lineas, encoding="utf-8")
    with pytest.raises(ValueError, match="repetido"):
        b.comprobar()
