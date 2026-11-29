"""Motor incremental en DuckDB.

Los eventos crudos se guardan tal cual llegan (solo se añaden). Cada lote recalcula la historia bitemporal **solo de las
claves (cliente, atributo) que tocó**, a partir de todos sus eventos. Por eso el resultado no depende del orden ni del
tamaño de los lotes, repetir un lote no cambia nada, y el coste crece con lo que cambió, no con el tamaño del almacén.
"""

from __future__ import annotations

import duckdb
import pyarrow as pa

from bitemporal import INF

ESQUEMA_EVENTOS = pa.schema([
    ("id", pa.string()), ("cliente", pa.int64()), ("atributo", pa.string()), ("valor", pa.string()),
    ("vd", pa.int64()), ("llegada", pa.int64()), ("tipo", pa.string()),
])

DDL = """
create table if not exists eventos (id varchar, cliente bigint, atributo varchar, valor varchar, vd bigint,
                                    llegada bigint, tipo varchar);
create table if not exists historia (cliente bigint, atributo varchar, valor varchar, vd bigint, vh bigint,
                                     sd bigint, sh bigint);
"""

# Historia bitemporal de las claves de la tabla temporal `claves`. Es la misma definición que referencia.py, en SQL:
# deduplicar, ganador por (clave, vd) en cada instante de sistema, línea de tiempo con lead() y, al final, «islas»
# (gaps and islands) para juntar los instantes de sistema consecutivos en que un tramo no cambió.
RECALCULAR = f"""
with e as (
    select id, arg_min(cliente, llegada) as cliente, arg_min(atributo, llegada) as atributo,
           arg_min(valor, llegada) as valor, arg_min(vd, llegada) as vd, min(llegada) as llegada,
           arg_min(tipo, llegada) as tipo
    from eventos semi join claves using (cliente, atributo)
    group by id
),
s as (select distinct cliente, atributo, llegada as s from e),
sr as (select *, row_number() over (partition by cliente, atributo order by s) as r from s),
ganador as (
    select sr.cliente, sr.atributo, sr.s, sr.r, e.vd, e.valor, e.tipo
    from sr join e on e.cliente = sr.cliente and e.atributo = sr.atributo and e.llegada <= sr.s
    qualify row_number() over (partition by sr.cliente, sr.atributo, sr.s, e.vd order by e.llegada desc, e.id desc) = 1
),
tramos as (
    select cliente, atributo, r, vd, valor,
           coalesce(lead(vd) over (partition by cliente, atributo, r order by vd), {INF}) as vh
    from ganador where tipo = 'afirma'
),
islas as (
    select *, r - row_number() over (partition by cliente, atributo, vd, vh, valor order by r) as g from tramos
),
filas as (
    select cliente, atributo, valor, vd, vh, min(r) as r0, max(r) as r1 from islas
    group by cliente, atributo, valor, vd, vh, g
)
select f.cliente, f.atributo, f.valor, f.vd, f.vh, a.s as sd, coalesce(b.s, {INF}) as sh
from filas f
join sr a on a.cliente = f.cliente and a.atributo = f.atributo and a.r = f.r0
left join sr b on b.cliente = f.cliente and b.atributo = f.atributo and b.r = f.r1 + 1
"""


class Almacen:
    def __init__(self, ruta: str = ":memory:", hilos: int | None = None):
        self.con = duckdb.connect(ruta)
        if hilos:
            self.sql(f"set threads = {hilos}")
        self.sql(DDL)

    def sql(self, q: str, params: list | None = None) -> list[tuple]:
        """Ejecuta y consume todo el resultado (DuckDB 2 no admite otra operación con un resultado a medias)."""
        return self.con.execute(q, params).fetchall() if params else self.con.execute(q).fetchall()

    def cargar(self, lote: pa.Table) -> int:
        """Añade un lote de eventos y recalcula las claves afectadas, todo en una transacción. Devuelve cuántas."""
        lote = lote.select(ESQUEMA_EVENTOS.names).cast(ESQUEMA_EVENTOS)
        c = self.con
        self.sql("begin")
        try:
            c.register("lote", lote)
            self.sql("insert into eventos select * from lote")
            self.sql("create or replace temp table claves as select distinct cliente, atributo from lote")
            c.unregister("lote")
            n = self.sql("select count(*) from claves")[0][0]
            self.sql("delete from historia where (cliente, atributo) in (select (cliente, atributo) from claves)")
            self.sql(f"insert into historia {RECALCULAR}")
            self.sql("commit")
        except BaseException:
            self.sql("rollback")
            raise
        return n

    def reconstruir(self) -> None:
        """Rehace toda la historia desde los eventos crudos: la referencia en SQL para comparar con lo incremental."""
        self.sql("create or replace temp table claves as select distinct cliente, atributo from eventos")
        self.sql(f"create or replace table historia as {RECALCULAR}")

    def filas(self) -> set[tuple]:
        return set(self.sql("select cliente, atributo, valor, vd, vh, sd, sh from historia"))

    def valor_en(self, cliente: int, atributo: str, valido: int, sistema: int):
        r = self.sql("select valor from historia where cliente = ? and atributo = ? and vd <= ? and ? < vh "
                     "and sd <= ? and ? < sh", [cliente, atributo, valido, valido, sistema, sistema])
        assert len(r) <= 1, "dos valores para el mismo instante bitemporal"
        return r[0][0] if r else None
