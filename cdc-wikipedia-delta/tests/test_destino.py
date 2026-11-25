"""El destino Delta: idempotencia, orden, borrados, cambios de clave y caídas en el peor momento."""

from __future__ import annotations

from datetime import UTC, datetime

import pyarrow as pa
import pytest

from cdc.consumidor import filas_de, lsn_a_entero
from cdc.destino import Destino, esquema, leer, ultimo_por_clave
from cdc.pgoutput import Cambio, Columna, Relacion

REL = Relacion(1, "wiki", "pagina", (Columna("wiki", 25, True), Columna("titulo", 25, True), Columna("n", 23, False)))
T = datetime(2026, 11, 25, tzinfo=UTC)


def f(op, titulo, n, lsn, seq=0):
    return {"wiki": "es", "titulo": titulo, "n": n, "_lsn": lsn, "_seq": seq, "_xid": 1, "_op": op, "_commit_ts": T,
            "_lote": "x"}


def plata(d):
    return {r["titulo"]: r["n"] for r in leer(d.abrir("plata", "pagina")).to_pylist()}


def bronce(d):
    return leer(d.abrir("bronce", "pagina")).num_rows


@pytest.fixture
def d(tmp_path):
    return Destino(tmp_path / "lago")


def test_lsn():
    assert lsn_a_entero("1/10") == (1 << 32) + 16


def test_repetir_el_mismo_lote_no_cambia_nada(d):
    lote = [f("I", "A", 1, 10), f("U", "A", 2, 11), f("I", "B", 5, 12)]
    assert d.escribir({"pagina": (REL, lote)}, 12) == {"pagina": 3}
    assert d.escribir({"pagina": (REL, lote)}, 12) == {"pagina": 0}
    assert plata(d) == {"A": 2, "B": 5} and bronce(d) == 3


def test_lote_solapado_solo_escribe_lo_nuevo(d):
    d.escribir({"pagina": (REL, [f("I", "A", 1, 10)])}, 10)
    assert d.escribir({"pagina": (REL, [f("I", "A", 1, 10), f("U", "A", 9, 20)])}, 20) == {"pagina": 1}
    assert plata(d) == {"A": 9} and bronce(d) == 2


def test_borrado_y_reaparicion(d):
    d.escribir({"pagina": (REL, [f("I", "A", 1, 10), f("D", "A", None, 11), f("I", "A", 7, 12)])}, 12)
    assert plata(d) == {"A": 7}
    d.escribir({"pagina": (REL, [f("D", "A", None, 13)])}, 13)
    assert plata(d) == {}
    d.escribir({"pagina": (REL, [f("D", "A", None, 14)])}, 14)      # borrar lo que no existe no inventa filas
    assert plata(d) == {} and bronce(d) == 5


def test_renombrar_es_borrar_y_dar_de_alta_en_orden(d):
    d.escribir({"pagina": (REL, [f("I", "Viejo", 3, 10)])}, 10)
    c = Cambio("U", REL, {"wiki": "es", "titulo": "Nuevo", "n": 3}, {"wiki": "es", "titulo": "Viejo"})
    base = {"_lsn": 11, "_xid": 1, "_commit_ts": T, "_lote": "y"}
    filas = filas_de(c, base, 0)
    assert [(x["_op"], x["_seq"], x["titulo"]) for x in filas] == [("D", 0, "Viejo"), ("K", 1, "Nuevo")]
    d.escribir({"pagina": (REL, filas)}, 11)
    assert plata(d) == {"Nuevo": 3}


def test_dentro_de_una_transaccion_manda_la_secuencia():
    t = pa.Table.from_pylist([f("U", "A", 2, 10, 5), f("U", "A", 1, 10, 4), f("I", "B", 3, 10, 0)], schema=esquema(REL))
    assert {r["titulo"]: r["n"] for r in ultimo_por_clave(t, REL.clave).to_pylist()} == {"A": 2, "B": 3}


class Muerte(BaseException):
    pass


@pytest.mark.parametrize("punto", ["tras_bronce", "tras_plata"])
def test_morir_en_el_peor_momento_y_recibir_todo_otra_vez(tmp_path, punto):
    d = Destino(tmp_path / "lago")
    d.escribir({"pagina": (REL, [f("I", "A", 1, 10)])}, 10)

    def morir(p):
        if p == punto:
            raise Muerte

    lote = [f("U", "A", 2, 11), f("I", "B", 4, 12), f("D", "A", None, 13)]
    with pytest.raises(Muerte):
        Destino(tmp_path / "lago", morir).escribir({"pagina": (REL, lote)}, 13)
    # Otro proceso arranca, pone plata al día y PostgreSQL le reenvía el lote entero.
    d2 = Destino(tmp_path / "lago")
    d2.poner_al_dia_plata(REL)
    assert d2.escribir({"pagina": (REL, [*lote, f("I", "C", 9, 14)])}, 14) == {"pagina": 1}
    assert plata(d2) == {"B": 4, "C": 9} and bronce(d2) == 5


def test_columna_nueva_en_caliente(d):
    d.escribir({"pagina": (REL, [f("I", "A", 1, 10)])}, 10)
    rel2 = Relacion(1, "wiki", "pagina", (*REL.columnas, Columna("es_menor", 16, False)))
    d.escribir({"pagina": (rel2, [{**f("U", "A", 2, 11), "es_menor": True}])}, 11)
    filas = leer(d.abrir("plata", "pagina")).to_pylist()
    assert filas[0]["es_menor"] is True and filas[0]["n"] == 2
    d.escribir({"pagina": (REL, [f("I", "B", 1, 12)])}, 12)         # un lote con la forma antigua sigue sirviendo
    assert plata(d) == {"A": 2, "B": 1}


def test_viajar_en_el_tiempo(d):
    d.escribir({"pagina": (REL, [f("I", "A", 1, 10)])}, 10)
    v = d.abrir("plata", "pagina").version()
    d.escribir({"pagina": (REL, [f("U", "A", 99, 11)])}, 11)
    dt = d.abrir("plata", "pagina")
    dt.load_as_version(v)
    assert leer(dt).to_pylist()[0]["n"] == 1


def test_compactar_no_cambia_el_contenido(d):
    for i in range(8):
        d.escribir({"pagina": (REL, [f("U" if i else "I", "A", i, 10 + i)])}, 10 + i)
    antes = d.abrir("bronce", "pagina").file_uris()
    d.compactar()
    assert len(d.abrir("bronce", "pagina").file_uris()) < len(antes)
    assert plata(d) == {"A": 7} and bronce(d) == 8
    assert d.version("bronce", "pagina") == 17                       # la marca sobrevive a la compactación
