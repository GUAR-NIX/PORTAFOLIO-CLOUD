"""El decodificador, probado con mensajes construidos byte a byte según la documentación de PostgreSQL."""

from __future__ import annotations

import struct
from datetime import UTC, datetime

import pytest

from cdc.pgoutput import SIN_CAMBIO, Cambio, Decodificador, ErrorProtocolo, Fin, Ignorado, Inicio, Truncado

OID = 16400


def cad(s: str) -> bytes:
    return s.encode() + b"\0"


def relacion(cols=(("wiki", 25, 1), ("titulo", 25, 1), ("bytes", 23, 0), ("nueva", 16, 0), ("ts", 1184, 0))) -> bytes:
    b = b"R" + struct.pack(">I", OID) + cad("wiki") + cad("pagina") + b"d" + struct.pack(">h", len(cols))
    for nombre, oid, clave in cols:
        b += bytes([clave]) + cad(nombre) + struct.pack(">Ii", oid, -1)
    return b


def tupla(*valores) -> bytes:
    b = struct.pack(">h", len(valores))
    for v in valores:
        if v is None:
            b += b"n"
        elif v is SIN_CAMBIO:
            b += b"u"
        else:
            b += b"t" + struct.pack(">i", len(v.encode())) + v.encode()
    return b


@pytest.fixture
def dec() -> Decodificador:
    d = Decodificador()
    d.decodificar(relacion())
    return d


FILA = ("eswiki", "Ñandú", "120", "t", "2026-11-25 16:19:56.696+00")


def test_inicio_y_fin():
    d = Decodificador()
    us = 817_230_000_000_000
    ini = d.decodificar(b"B" + struct.pack(">QqI", 0x1_0000_0010, us, 77))
    assert isinstance(ini, Inicio) and (ini.lsn_final, ini.xid) == (0x1_0000_0010, 77)
    fin = d.decodificar(b"C\0" + struct.pack(">QQq", 5, 9, 0))
    assert isinstance(fin, Fin) and fin.lsn_fin == 9
    assert fin.commit_ts == datetime(2000, 1, 1, tzinfo=UTC)


def test_relacion_guarda_clave_y_tipos(dec):
    r = dec.relaciones[OID]
    assert r.clave == ("wiki", "titulo")
    assert [c.oid for c in r.columnas] == [25, 25, 23, 16, 1184]


def test_insert_convierte_tipos_y_utf8(dec):
    c = dec.decodificar(b"I" + struct.pack(">I", OID) + b"N" + tupla(*FILA))
    assert isinstance(c, Cambio) and c.op == "I"
    assert c.nuevo == {"wiki": "eswiki", "titulo": "Ñandú", "bytes": 120, "nueva": True,
                       "ts": datetime(2026, 11, 25, 16, 19, 56, 696000, tzinfo=UTC)}


def test_update_sin_cambio_de_clave(dec):
    c = dec.decodificar(b"U" + struct.pack(">I", OID) + b"N" + tupla("eswiki", "Ñandú", None, "f", FILA[4]))
    assert c.op == "U" and c.clave_anterior is None and c.nuevo["bytes"] is None and c.nuevo["nueva"] is False


def test_update_con_cambio_de_clave(dec):
    m = b"U" + struct.pack(">I", OID) + b"K" + tupla("eswiki", "Viejo", None, None, None) + b"N" + tupla(*FILA)
    assert dec.decodificar(m).clave_anterior == {"wiki": "eswiki", "titulo": "Viejo"}


def test_delete_solo_trae_la_clave(dec):
    c = dec.decodificar(b"D" + struct.pack(">I", OID) + b"K" + tupla("eswiki", "Ñandú", None, None, None))
    assert c.op == "D" and c.nuevo is None and c.clave_anterior == {"wiki": "eswiki", "titulo": "Ñandú"}


def test_columna_nueva_reenvia_la_relacion(dec):
    cols = (("wiki", 25, 1), ("titulo", 25, 1), ("es_menor", 16, 0))
    dec.decodificar(relacion(cols))
    c = dec.decodificar(b"I" + struct.pack(">I", OID) + b"N" + tupla("eswiki", "A", "t"))
    assert c.nuevo["es_menor"] is True


def test_truncate_y_mensajes_ignorados():
    d = Decodificador()
    assert d.decodificar(b"T" + struct.pack(">iBII", 2, 0, 1, 2)) == Truncado((1, 2))
    assert isinstance(d.decodificar(b"M\0"), Ignorado)


@pytest.mark.parametrize("mensaje, texto", [
    (b"I" + struct.pack(">I", 999) + b"N" + tupla("a"), "desconocida"),
    (b"I" + struct.pack(">I", OID) + b"N" + tupla("a"), "columnas"),
    (b"I" + struct.pack(">I", OID) + b"N" + struct.pack(">h", 5) + b"t", "truncado"),
    (b"Z", "desconocido"),
    (b"U" + struct.pack(">I", OID) + b"N" + tupla("w", "t", SIN_CAMBIO, "f", FILA[4]), "TOAST"),
])
def test_ante_la_duda_se_detiene(dec, mensaje, texto):
    with pytest.raises(ErrorProtocolo, match=texto):
        dec.decodificar(mensaje)


def test_tipo_no_admitido():
    d = Decodificador()
    d.decodificar(relacion((("j", 3802, 1),)))
    with pytest.raises(ErrorProtocolo, match="3802"):
        d.decodificar(b"I" + struct.pack(">I", OID) + b"N" + tupla("{}"))
