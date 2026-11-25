"""Destino en Delta Lake con escritura exactamente una vez.

Cada tabla guarda en su propio registro de Delta la última posición del WAL que ya escribió (transacción de
aplicación `txn`). Los datos y esa marca se confirman en el mismo commit atómico: tras una caída, lo que se vuelva a
recibir con una posición menor o igual se descarta.

    bronce/<tabla>   bitácora de cambios, solo se añade (fuente de verdad para reconstruir)
    plata/<tabla>    estado actual: una fila por clave, réplica de la tabla de PostgreSQL
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
from deltalake import CommitProperties, DeltaTable, Field, Transaction, write_deltalake

from cdc.pgoutput import Relacion

TIPOS = {
    16: pa.bool_(), 20: pa.int64(), 21: pa.int16(), 23: pa.int32(), 25: pa.string(), 1042: pa.string(),
    1043: pa.string(), 700: pa.float32(), 701: pa.float64(), 1184: pa.timestamp("us", tz="UTC"),
}
META = [
    pa.field("_lsn", pa.int64()), pa.field("_seq", pa.int32()), pa.field("_xid", pa.int64()),
    pa.field("_op", pa.string()), pa.field("_commit_ts", pa.timestamp("us", tz="UTC")), pa.field("_lote", pa.string()),
]
# Un mes de confirmaciones antiguas disponible para viajar en el tiempo; estadísticas solo de lo que se filtra.
CONFIG = {"delta.logRetentionDuration": "interval 30 days"}


def esquema(rel: Relacion) -> pa.Schema:
    return pa.schema([pa.field(c.nombre, TIPOS[c.oid]) for c in rel.columnas] + META)


def ultimo_por_clave(tabla: pa.Table, clave: tuple[str, ...]) -> pa.Table:
    """Deja solo el último cambio de cada clave (orden total: posición de la transacción y secuencia dentro de ella)."""
    t = tabla.append_column("_orden", pa.array(range(len(tabla)), pa.int64())).sort_by(
        [("_lsn", "ascending"), ("_seq", "ascending")])
    t = t.set_column(t.schema.get_field_index("_orden"), "_orden", pa.array(range(len(t)), pa.int64()))
    ultimos = t.group_by(list(clave)).aggregate([("_orden", "max")])["_orden_max"]
    return t.filter(pc.is_in(t["_orden"], value_set=ultimos.combine_chunks())).drop_columns(["_orden"])


def leer(dt: DeltaTable, filtro: str | None = None) -> pa.Table:
    """Lee una tabla Delta con el motor nativo y tipos de Arrow corrientes (sin string_view)."""
    t = dt.to_pyarrow_table(filters=filtro, engine="datafusion")
    return t.cast(pa.schema([pa.field(f.name, pa.string() if pa.types.is_string_view(f.type) else f.type)
                             for f in t.schema]))


class Destino:
    def __init__(self, raiz: Path, punto_de_fallo: Callable[[str], None] = lambda _: None):
        self.raiz = raiz
        self.fallo = punto_de_fallo

    def ruta(self, capa: str, tabla: str) -> Path:
        return self.raiz / capa / tabla

    def abrir(self, capa: str, tabla: str) -> DeltaTable | None:
        r = self.ruta(capa, tabla)
        return DeltaTable(r) if DeltaTable.is_deltatable(str(r)) else None

    def version(self, capa: str, tabla: str) -> int | None:
        """Última posición del WAL confirmada en esa tabla, o None si nunca se escribió."""
        dt = self.abrir(capa, tabla)
        return dt.transaction_version(f"cdc-{capa}-{tabla}") if dt else None

    @staticmethod
    def _props(capa: str, tabla: str, lsn: int) -> CommitProperties:
        return CommitProperties(app_transactions=[Transaction(f"cdc-{capa}-{tabla}", lsn)])

    def _evolucionar(self, dt: DeltaTable, esq: pa.Schema) -> DeltaTable:
        """Añade a la tabla Delta las columnas nuevas que aparecieron en PostgreSQL."""
        existentes = {f.name for f in dt.schema().fields}
        nuevas = [f for f in esq if f.name not in existentes]
        if nuevas:
            dt.alter.add_columns([Field.from_arrow(f) for f in nuevas])
        return dt

    def bronce(self, rel: Relacion, filas: list[dict], lsn: int) -> int:
        """Añade los cambios que todavía no están. Devuelve cuántos se escribieron."""
        v = self.version("bronce", rel.tabla)
        pendientes = [f for f in filas if v is None or f["_lsn"] > v]
        if not pendientes and v is not None:
            return 0
        esq = esquema(rel)
        dt = self.abrir("bronce", rel.tabla)
        if dt is not None:
            self._evolucionar(dt, esq)
        write_deltalake(
            self.ruta("bronce", rel.tabla), pa.Table.from_pylist(pendientes, schema=esq), mode="append",
            schema_mode="merge", commit_properties=self._props("bronce", rel.tabla, lsn),
            configuration=CONFIG if dt is None else None,
        )
        return len(pendientes)

    def plata(self, rel: Relacion, filas: pa.Table, lsn: int) -> int:
        """Aplica el último cambio de cada clave. Idempotente: compara posiciones antes de tocar una fila."""
        esq = esquema(rel)
        dt = self.abrir("plata", rel.tabla)
        if dt is None:
            write_deltalake(self.ruta("plata", rel.tabla), esq.empty_table(), configuration=CONFIG)
            dt = self.abrir("plata", rel.tabla)
        v = dt.transaction_version(f"cdc-plata-{rel.tabla}")
        if v is not None:
            filas = filas.filter(pc.field("_lsn") > v)
            if not len(filas):
                return 0
        dt = self._evolucionar(dt, filas.schema)
        cambios = ultimo_por_clave(filas, rel.clave)
        cols = {c: f"s.{c}" for c in cambios.column_names}
        (
            dt.merge(cambios, " AND ".join(f"t.{k} = s.{k}" for k in rel.clave), source_alias="s", target_alias="t",
                     commit_properties=self._props("plata", rel.tabla, lsn))
            .when_matched_delete("s._op = 'D' AND (s._lsn > t._lsn OR (s._lsn = t._lsn AND s._seq > t._seq))")
            .when_matched_update(cols, "s._lsn > t._lsn OR (s._lsn = t._lsn AND s._seq > t._seq)")
            .when_not_matched_insert(cols, "s._op <> 'D'")
            .execute()
        )
        return len(cambios)

    def poner_al_dia_plata(self, rel: Relacion) -> int:
        """Tras una caída entre bronce y plata, aplica a plata lo que bronce ya tiene."""
        vb, vp = self.version("bronce", rel.tabla), self.version("plata", rel.tabla)
        if vb is None or vb == vp:
            return 0
        filas = leer(self.abrir("bronce", rel.tabla), None if vp is None else f"_lsn > {vp}")
        return self.plata(rel, filas, vb) if len(filas) else 0

    def escribir(self, por_tabla: dict[str, tuple[Relacion, list[dict]]], lsn: int) -> dict[str, int]:
        escritos = {}
        for tabla, (rel, filas) in por_tabla.items():
            escritos[tabla] = self.bronce(rel, filas, lsn)
            self.fallo("tras_bronce")
            self.poner_al_dia_plata(rel)
        self.fallo("tras_plata")
        return escritos

    def compactar(self) -> None:
        for capa in ("bronce", "plata"):
            base = self.raiz / capa
            for r in (base.iterdir() if base.exists() else []):
                DeltaTable(r).optimize.compact()

    def borrar(self) -> None:
        if self.raiz.exists():
            shutil.rmtree(self.raiz)


def ahora_iso(t: datetime) -> str:
    return t.isoformat(timespec="microseconds")
