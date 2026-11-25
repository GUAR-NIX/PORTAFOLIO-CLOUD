"""Decodificador del protocolo lógico `pgoutput` (versión 1) de PostgreSQL, sin dependencias.

Referencia: documentación de PostgreSQL, «Logical Replication Message Formats». Es el mismo protocolo que usan las
suscripciones nativas y Debezium. Función pura: recibe bytes y devuelve objetos, así que se prueba sin base de datos.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

EPOCA_PG = datetime(2000, 1, 1, tzinfo=UTC)


class ErrorProtocolo(ValueError):
    """Mensaje que no se puede interpretar. Se detiene: nunca se inventa un cambio."""


class _SinCambio:
    """Valor TOAST no enviado porque no cambió."""

    def __repr__(self) -> str:
        return "SIN_CAMBIO"


SIN_CAMBIO = _SinCambio()


@dataclass(frozen=True)
class Columna:
    nombre: str
    oid: int
    es_clave: bool


@dataclass(frozen=True)
class Relacion:
    oid: int
    esquema: str
    tabla: str
    columnas: tuple[Columna, ...]

    @property
    def clave(self) -> tuple[str, ...]:
        return tuple(c.nombre for c in self.columnas if c.es_clave)


@dataclass(frozen=True)
class Inicio:
    lsn_final: int
    commit_ts: datetime
    xid: int


@dataclass(frozen=True)
class Fin:
    lsn_commit: int
    lsn_fin: int
    commit_ts: datetime


@dataclass(frozen=True)
class Cambio:
    op: str                                   # I, U, D
    relacion: Relacion
    nuevo: dict | None
    clave_anterior: dict | None = None        # en U con cambio de clave y en D


@dataclass(frozen=True)
class Truncado:
    oids: tuple[int, ...]


@dataclass(frozen=True)
class Ignorado:
    tipo: str


class _Lector:
    def __init__(self, datos: bytes):
        self.d, self.i = datos, 0

    def _toma(self, n: int) -> bytes:
        if self.i + n > len(self.d):
            raise ErrorProtocolo(f"mensaje truncado: faltan {self.i + n - len(self.d)} bytes")
        b = self.d[self.i:self.i + n]
        self.i += n
        return b

    def u8(self) -> int:
        return self._toma(1)[0]

    def letra(self) -> str:
        return chr(self.u8())

    def i16(self) -> int:
        return struct.unpack(">h", self._toma(2))[0]

    def i32(self) -> int:
        return struct.unpack(">i", self._toma(4))[0]

    def u32(self) -> int:
        return struct.unpack(">I", self._toma(4))[0]

    def i64(self) -> int:
        return struct.unpack(">q", self._toma(8))[0]

    def u64(self) -> int:
        return struct.unpack(">Q", self._toma(8))[0]

    def texto(self) -> str:
        fin = self.d.find(b"\0", self.i)
        if fin < 0:
            raise ErrorProtocolo("cadena sin terminar")
        s = self.d[self.i:fin].decode()
        self.i = fin + 1
        return s

    def fecha(self) -> datetime:
        return EPOCA_PG + timedelta(microseconds=self.i64())


def _fecha(t: str) -> datetime:
    # '2026-11-25 16:19:56.696+00' · PostgreSQL abrevia el desfase a horas; fromisoformat lo acepta desde 3.11.
    return datetime.fromisoformat(t).astimezone(UTC)


CONVERSORES = {
    16: lambda t: t == "t",        # boolean
    20: int, 21: int, 23: int,     # bigint, smallint, integer
    25: str, 1043: str, 1042: str,  # text, varchar, char
    700: float, 701: float,        # real, double precision
    1184: _fecha,                  # timestamptz
}


@dataclass
class Decodificador:
    """Mantiene el catálogo de relaciones: PostgreSQL reenvía `Relation` si la tabla cambia de forma."""

    relaciones: dict[int, Relacion] = field(default_factory=dict)

    def _tupla(self, lec: _Lector, rel: Relacion, solo_clave: bool = False) -> dict:
        n = lec.i16()
        if n != len(rel.columnas):
            raise ErrorProtocolo(f"{rel.tabla}: {n} columnas recibidas y {len(rel.columnas)} conocidas")
        fila: dict = {}
        for c in rel.columnas:
            tipo = lec.letra()
            if tipo == "n":
                valor = None
            elif tipo == "u":
                valor = SIN_CAMBIO
            elif tipo == "t":
                bruto = lec._toma(lec.i32()).decode()
                conversor = CONVERSORES.get(c.oid)
                if conversor is None:
                    raise ErrorProtocolo(f"{rel.tabla}.{c.nombre}: tipo {c.oid} no admitido")
                valor = conversor(bruto)
            else:
                raise ErrorProtocolo(f"formato de columna desconocido: {tipo!r}")
            if not solo_clave or c.es_clave:
                fila[c.nombre] = valor
        return fila

    def _relacion(self, oid: int) -> Relacion:
        try:
            return self.relaciones[oid]
        except KeyError:
            raise ErrorProtocolo(f"cambio de una relación desconocida: {oid}") from None

    def decodificar(self, datos: bytes):
        lec = _Lector(datos)
        tipo = lec.letra()
        if tipo == "B":
            return Inicio(lec.u64(), lec.fecha(), lec.u32())
        if tipo == "C":
            lec.u8()
            return Fin(lec.u64(), lec.u64(), lec.fecha())
        if tipo == "R":
            oid, esquema, tabla = lec.u32(), lec.texto(), lec.texto()
            lec.u8()
            cols = []
            for _ in range(lec.i16()):
                clave = bool(lec.u8() & 1)
                nombre, toid = lec.texto(), lec.u32()
                lec.i32()
                cols.append(Columna(nombre, toid, clave))
            rel = Relacion(oid, esquema, tabla, tuple(cols))
            self.relaciones[oid] = rel
            return rel
        if tipo == "I":
            rel = self._relacion(lec.u32())
            if lec.letra() != "N":
                raise ErrorProtocolo("INSERT sin tupla nueva")
            return Cambio("I", rel, self._tupla(lec, rel))
        if tipo == "U":
            rel = self._relacion(lec.u32())
            marca, anterior = lec.letra(), None
            if marca in "KO":
                anterior = self._tupla(lec, rel, solo_clave=True)
                marca = lec.letra()
            if marca != "N":
                raise ErrorProtocolo("UPDATE sin tupla nueva")
            nuevo = self._tupla(lec, rel)
            if any(v is SIN_CAMBIO for v in nuevo.values()):
                raise ErrorProtocolo(f"{rel.tabla}: valor TOAST sin enviar (usa REPLICA IDENTITY FULL)")
            return Cambio("U", rel, nuevo, anterior)
        if tipo == "D":
            rel = self._relacion(lec.u32())
            if lec.letra() not in "KO":
                raise ErrorProtocolo("DELETE sin clave")
            return Cambio("D", rel, None, self._tupla(lec, rel, solo_clave=True))
        if tipo == "T":
            n = lec.i32()
            lec.u8()
            return Truncado(tuple(lec.u32() for _ in range(n)))
        if tipo in "OYM":
            return Ignorado(tipo)
        raise ErrorProtocolo(f"tipo de mensaje desconocido: {tipo!r}")
