"""Consumidor CDC: ranura de replicación lógica de PostgreSQL → Delta Lake.

Orden que garantiza exactamente una vez:
    1. leer transacciones completas de la ranura        (nunca se escribe media transacción)
    2. confirmar bronce y plata en Delta                (datos + posición, en un commit atómico por tabla)
    3. confirmar la posición a PostgreSQL               (solo entonces puede reciclar su WAL)
Si el proceso muere antes de 3, PostgreSQL reenvía y Delta descarta lo repetido. Si muere antes de 2, no se escribió.

    python -m cdc.consumidor --destino data/lago
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import select
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import psycopg2
import psycopg2.errors
from psycopg2.extras import LogicalReplicationConnection, RealDictCursor

from cdc.destino import Destino, ahora_iso
from cdc.pgoutput import Cambio, Columna, Decodificador, ErrorProtocolo, Fin, Inicio, Relacion, Truncado

log = logging.getLogger("consumidor")
RANURA, PUBLICACION = "cdc_delta", "cdc"


def lsn_a_entero(lsn: str) -> int:
    alto, bajo = lsn.split("/")
    return (int(alto, 16) << 32) + int(bajo, 16)


def filas_de(cambio: Cambio, base: dict, seq: int) -> list[dict]:
    """Un cambio de clave (renombrar) se registra como borrado de la clave vieja y alta de la nueva."""
    if cambio.op == "D":
        return [{**cambio.clave_anterior, **base, "_op": "D", "_seq": seq}]
    if cambio.op == "U" and cambio.clave_anterior is not None:
        nueva = {k: cambio.nuevo[k] for k in cambio.relacion.clave}
        if nueva != cambio.clave_anterior:
            return [
                {**cambio.clave_anterior, **base, "_op": "D", "_seq": seq},
                {**cambio.nuevo, **base, "_op": "K", "_seq": seq + 1},
            ]
    return [{**cambio.nuevo, **base, "_op": cambio.op, "_seq": seq}]


class Consumidor:
    def __init__(self, destino: Destino, metricas: Path, intervalo: float = 2.0, max_cambios: int = 4000):
        self.destino, self.metricas = destino, metricas
        self.intervalo, self.max_cambios = intervalo, max_cambios
        self.lotes = 0

    # ------------------------------------------------------------------ instantánea inicial
    def _relaciones(self, cur) -> list[Relacion]:
        cur.execute("""
            select c.oid, n.nspname, c.relname, a.attname, a.atttypid,
                   coalesce(a.attnum = any(i.indkey), false) as clave
            from pg_publication_tables p
            join pg_namespace n on n.nspname = p.schemaname
            join pg_class c on c.relname = p.tablename and c.relnamespace = n.oid
            join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
            left join pg_index i on i.indrelid = c.oid and i.indisprimary
            where p.pubname = %s order by c.oid, a.attnum""", (PUBLICACION,))
        rels: dict[int, Relacion] = {}
        for oid, esq, tabla, col, tipo, clave in cur.fetchall():
            r = rels.get(oid) or Relacion(oid, esq, tabla, ())
            rels[oid] = Relacion(oid, esq, tabla, (*r.columnas, Columna(col, tipo, clave)))
        return list(rels.values())

    def preparar(self) -> None:
        """Crea la ranura y copia el estado inicial desde la MISMA instantánea en que empieza la ranura: sin huecos."""
        with psycopg2.connect("") as con, con.cursor() as cur:
            cur.execute("select 1 from pg_replication_slots where slot_name = %s", (RANURA,))
            existe = cur.fetchone() is not None
            rels = self._relaciones(cur)
        marca = self.destino.raiz / "instantanea.json"
        if existe and marca.exists():
            for r in rels:
                n = self.destino.poner_al_dia_plata(r)
                if n:
                    log.info("plata/%s puesta al día: %d claves", r.tabla, n)
            return
        # Sin marca, una instantánea anterior quedó a medias: se empieza de cero.
        self.destino.borrar()
        rep = psycopg2.connect("", connection_factory=LogicalReplicationConnection)
        rc = rep.cursor()
        if existe:
            self._soltar_ranura(rc)
        rc.execute(f"CREATE_REPLICATION_SLOT {RANURA} LOGICAL pgoutput EXPORT_SNAPSHOT")
        _, punto, instantanea, _ = rc.fetchone()
        lsn = lsn_a_entero(punto)
        with psycopg2.connect("") as con, con.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute(f"SET TRANSACTION SNAPSHOT '{instantanea}'")
            cur.execute("select now() as t")
            base = {"_lsn": lsn, "_xid": 0, "_op": "R", "_commit_ts": cur.fetchone()["t"], "_lote": "instantanea"}
            resumen = {"lsn": lsn, "filas": {}}
            for r in rels:
                cur.execute(f'select * from "{r.esquema}"."{r.tabla}"')
                filas = [{**f, **base, "_seq": i} for i, f in enumerate(cur.fetchall())]
                self.destino.bronce(r, filas, lsn)
                self.destino.poner_al_dia_plata(r)
                resumen["filas"][r.tabla] = len(filas)
            cur.execute("select tabla, op, n from control.conteo")
            resumen["conteo"] = [dict(f) for f in cur.fetchall()]
        rep.close()
        self.destino.raiz.mkdir(parents=True, exist_ok=True)
        marca.write_text(json.dumps(resumen), encoding="utf-8")
        log.info("instantánea inicial: %s", resumen["filas"])

    @staticmethod
    def _soltar_ranura(rc) -> None:
        for _ in range(50):
            try:
                rc.execute(f"DROP_REPLICATION_SLOT {RANURA}")
                return
            except psycopg2.errors.ObjectInUse:
                time.sleep(0.2)
        raise RuntimeError("la ranura sigue en uso")

    # ------------------------------------------------------------------ flujo
    def _conectar(self):
        for _ in range(100):
            con = psycopg2.connect("", connection_factory=LogicalReplicationConnection)
            cur = con.cursor()
            try:
                cur.start_replication(
                    slot_name=RANURA, decode=False, status_interval=2,
                    options={"proto_version": "1", "publication_names": PUBLICACION})
                return con, cur
            except psycopg2.errors.ObjectInUse:      # el proceso anterior acaba de morir
                con.close()
                time.sleep(0.2)
        raise RuntimeError("no se pudo iniciar la replicación: ranura ocupada")

    def volcar(self, cur, pendientes: list[tuple[Relacion, dict]], lsn: int) -> None:
        por_tabla: dict[str, tuple[Relacion, list[dict]]] = {}
        lote = uuid.uuid4().hex[:12]
        for rel, fila in pendientes:
            _, filas = por_tabla.get(rel.tabla, (rel, []))
            fila["_lote"] = lote
            filas.append(fila)
            por_tabla[rel.tabla] = (rel, filas)       # la relación más reciente: puede traer columnas nuevas
        t0 = time.perf_counter()
        escritos = self.destino.escribir(por_tabla, lsn)
        listo = datetime.now(UTC)
        cur.send_feedback(flush_lsn=lsn, reply=False, force=True)
        with self.metricas.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "lote": lote, "lsn": lsn, "listo": ahora_iso(listo), "recibidos": len(pendientes),
                "escritos": sum(escritos.values()), "segundos": round(time.perf_counter() - t0, 4), "pid": os.getpid(),
            }) + "\n")
        self.lotes += 1
        if self.lotes % 60 == 0:
            self.destino.compactar()

    def ejecutar(self, parar=lambda: False) -> None:
        self.preparar()
        con, cur = self._conectar()
        dec, tx, pendientes, lsn_listo, desde = Decodificador(), None, [], None, None
        log.info("replicando")
        try:
            while True:
                msg = cur.read_message()
                if msg is not None:
                    m = dec.decodificar(msg.payload)
                    if isinstance(m, Inicio):
                        tx = (m, [])
                    elif isinstance(m, Cambio):
                        base = {"_lsn": 0, "_xid": tx[0].xid, "_commit_ts": tx[0].commit_ts, "_lote": ""}
                        tx[1].extend((m.relacion, f) for f in filas_de(m, base, len(tx[1])))
                    elif isinstance(m, Fin):
                        for rel, f in tx[1]:
                            f["_lsn"] = m.lsn_fin
                            pendientes.append((rel, f))
                        lsn_listo, tx = m.lsn_fin, None
                        desde = desde or time.monotonic()
                    elif isinstance(m, Truncado):
                        raise ErrorProtocolo("TRUNCATE en el origen: requiere una instantánea nueva")
                    if len(pendientes) < self.max_cambios and (
                            desde is None or time.monotonic() - desde < self.intervalo):
                        continue
                if desde is not None and (time.monotonic() - desde >= self.intervalo
                                          or len(pendientes) >= self.max_cambios):
                    if pendientes:
                        self.volcar(cur, pendientes, lsn_listo)
                    else:
                        cur.send_feedback(flush_lsn=lsn_listo, reply=False, force=True)
                    pendientes, desde = [], None
                if parar():
                    return
                if msg is None:
                    espera = self.intervalo if desde is None else max(0.0, self.intervalo - (time.monotonic() - desde))
                    select.select([con], [], [], min(espera, 0.5))
        finally:
            con.close()


def _punto_de_fallo(donde: str | None, archivo: Path | None):
    """Mata el proceso sin limpieza en un punto exacto, una sola vez (para las pruebas de caída)."""
    def fallo(punto: str) -> None:
        if punto == donde and archivo is not None and not archivo.exists():
            archivo.write_text(punto, encoding="utf-8")
            os._exit(137)
    return fallo


def main() -> None:
    p = argparse.ArgumentParser(description="Replica PostgreSQL en Delta Lake")
    p.add_argument("--destino", type=Path, required=True)
    p.add_argument("--metricas", type=Path, required=True)
    p.add_argument("--intervalo", type=float, default=2.0)
    p.add_argument("--fallo", choices=["tras_bronce", "tras_plata"])
    p.add_argument("--fallo-hecho", type=Path)
    p.add_argument("--parar", type=Path, help="termina ordenadamente cuando exista este archivo")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    a.metricas.parent.mkdir(parents=True, exist_ok=True)
    destino = Destino(a.destino, _punto_de_fallo(a.fallo, a.fallo_hecho))
    parar = (lambda: a.parar.exists()) if a.parar else (lambda: False)
    while True:
        try:
            Consumidor(destino, a.metricas, a.intervalo).ejecutar(parar)
            return
        except (psycopg2.OperationalError, psycopg2.InterfaceError, psycopg2.DatabaseError) as e:
            log.warning("conexión perdida (%s): reintento en 1 s", type(e).__name__)
            time.sleep(1)


if __name__ == "__main__":
    main()
