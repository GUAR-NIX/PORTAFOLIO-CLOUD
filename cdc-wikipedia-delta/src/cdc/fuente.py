"""Fuente en vivo: cambios recientes de todos los proyectos de Wikimedia → PostgreSQL.

EventStreams es público y no pide clave. Cada evento se aplica en su propia transacción junto con la marca de
reanudación. Si el proceso o la conexión caen, se retoma con `Last-Event-ID`: la fuente reenvía desde ese instante
(al menos una vez) y lo ya aplicado se descarta por su posición en la partición.

No se guarda quién edita (usuario o IP) ni los comentarios. El título de una página de usuario puede contener su nombre.

    python -m cdc.fuente --parar data/parar_fuente
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import psycopg2
import requests

log = logging.getLogger("fuente")
URL = "https://stream.wikimedia.org/v2/stream/recentchange"
CABECERAS = {"User-Agent": "cdc-wikipedia-delta/1.0 (educational demo)", "Accept": "text/event-stream"}

PAGINA = """
insert into wiki.pagina as p
    (wiki, titulo, espacio, revision, bytes, ediciones, ediciones_bot, nueva, actualizado{extra_c})
values (%(wiki)s, %(titulo)s, %(espacio)s, %(revision)s, %(bytes)s, 1, %(bot)s::int, %(nueva)s, %(ts)s{extra_v})
on conflict (wiki, titulo) do update set
    espacio = excluded.espacio, revision = excluded.revision, bytes = excluded.bytes,
    ediciones = p.ediciones + 1, ediciones_bot = p.ediciones_bot + excluded.ediciones_bot,
    actualizado = excluded.actualizado{extra_u}
"""
PROYECTO = """
insert into wiki.proyecto as p (wiki, ediciones, paginas_nuevas, borrados, renombres, bytes_netos, actualizado)
values (%(wiki)s, %(e)s, %(n)s, %(b)s, %(r)s, %(d)s, %(ts)s)
on conflict (wiki) do update set
    ediciones = p.ediciones + excluded.ediciones, paginas_nuevas = p.paginas_nuevas + excluded.paginas_nuevas,
    borrados = p.borrados + excluded.borrados, renombres = p.renombres + excluded.renombres,
    bytes_netos = p.bytes_netos + excluded.bytes_netos, actualizado = excluded.actualizado
"""


def eventos_sse(lineas: Iterable[bytes]) -> Iterator[tuple[str, dict]]:
    """Analiza un flujo Server-Sent Events. Devuelve (id de reanudación, datos)."""
    ident, datos = "", []
    for linea in lineas:
        if not linea:
            if datos:
                yield ident, json.loads(b"\n".join(datos))
            ident, datos = "", []
        elif linea.startswith(b"id:"):
            ident = linea[3:].strip().decode()
        elif linea.startswith(b"data:"):
            datos.append(linea[5:].lstrip())


def interpretar(ev: dict) -> dict | None:
    """Traduce un evento a una operación, o None si no cambia una página."""
    meta = ev.get("meta", {})
    if meta.get("domain") == "canary" or not ev.get("wiki"):
        return None
    op = {"wiki": ev["wiki"], "titulo": ev.get("title") or "", "espacio": ev.get("namespace") or 0,
          "ts": datetime.fromtimestamp(ev.get("timestamp") or 0, UTC), "bot": bool(ev.get("bot"))}
    if not op["titulo"] or "\0" in op["titulo"]:
        return None
    tipo = ev.get("type")
    if tipo in ("edit", "new"):
        largo, rev = ev.get("length") or {}, ev.get("revision") or {}
        return {**op, "accion": "editar", "revision": rev.get("new"), "bytes": largo.get("new"),
                "delta": (largo.get("new") or 0) - (largo.get("old") or 0), "nueva": tipo == "new",
                "menor": bool(ev.get("minor"))}
    if tipo == "log" and ev.get("log_type") == "delete" and ev.get("log_action") == "delete":
        return {**op, "accion": "borrar"}
    if tipo == "log" and ev.get("log_type") == "move":
        params = ev.get("log_params")
        destino = params.get("target") if isinstance(params, dict) else None
        if destino and destino != op["titulo"]:
            return {**op, "accion": "renombrar", "destino": destino}
    return None


def aplicar(cur, op: dict, con_menor: bool) -> None:
    """Aplica la operación. `con_menor`: la columna es_menor ya existe (evolución de esquema en caliente)."""
    cont = {"wiki": op["wiki"], "ts": op["ts"], "e": 0, "n": 0, "b": 0, "r": 0, "d": 0}
    if op["accion"] == "editar":
        extra = {"extra_c": ", es_menor", "extra_v": ", %(menor)s", "extra_u": ", es_menor = excluded.es_menor"}
        cur.execute(PAGINA.format(**(extra if con_menor else dict.fromkeys(extra, ""))), op)
        cont.update(e=1, n=int(op["nueva"]), d=op["delta"])
    elif op["accion"] == "borrar":
        cur.execute("delete from wiki.pagina where wiki = %(wiki)s and titulo = %(titulo)s", op)
        cont.update(b=1)
    else:
        # Si ya hay una página con el título de destino, la sustituye la que se mueve.
        cur.execute("delete from wiki.pagina d where wiki = %(wiki)s and titulo = %(destino)s and exists "
                    "(select 1 from wiki.pagina o where o.wiki = d.wiki and o.titulo = %(titulo)s)", op)
        cur.execute("update wiki.pagina set titulo = %(destino)s, actualizado = %(ts)s "
                    "where wiki = %(wiki)s and titulo = %(titulo)s", op)
        cont.update(r=1)
    cur.execute(PROYECTO, cont)


def _tiene_menor(cur) -> bool:
    cur.execute("select 1 from information_schema.columns where table_schema = 'wiki' and table_name = 'pagina' "
                "and column_name = 'es_menor'")
    return cur.fetchone() is not None


def ejecutar(parar=lambda: False, url: str = URL) -> None:
    with psycopg2.connect("") as con:
        with con.cursor() as cur:
            cur.execute("select ultimo_evento from control.marca")
            fila = cur.fetchone()
            cur.execute("select tema, particion, posicion from control.posicion")
            posiciones = {(t, p): o for t, p, o in cur.fetchall()}
        con.commit()
        cab = dict(CABECERAS)
        if fila:
            cab["Last-Event-ID"] = fila[0]
        n, repetidos, con_menor, revisado = 0, 0, False, 0.0
        with requests.get(url, stream=True, timeout=(15, 45), headers=cab) as r:
            r.raise_for_status()
            log.info("conectado%s", " (reanudado)" if fila else "")
            for ident, ev in eventos_sse(r.iter_lines(chunk_size=1024)):
                if parar():
                    return
                op = interpretar(ev)
                if op is None or not ident:
                    continue
                meta = ev["meta"]
                lugar, posicion = (meta["topic"], meta["partition"]), meta["offset"]
                if posicion <= posiciones.get(lugar, -1):
                    repetidos += 1
                    continue
                with con.cursor() as cur:
                    if time.monotonic() - revisado > 5:
                        con_menor, revisado = _tiene_menor(cur), time.monotonic()
                    aplicar(cur, op, con_menor)
                    cur.execute("insert into control.marca as m (id, ultimo_evento, eventos) values (1, %s, 1) "
                                "on conflict (id) do update set ultimo_evento = excluded.ultimo_evento, "
                                "eventos = m.eventos + 1", (ident,))
                    cur.execute("insert into control.posicion values (%s, %s, %s) on conflict (tema, particion) "
                                "do update set posicion = excluded.posicion", (*lugar, posicion))
                con.commit()
                posiciones[lugar] = posicion
                n += 1
                if n in (1, 100) or n % 2000 == 0:
                    log.info("%d eventos aplicados en esta conexión, %d repetidos descartados", n, repetidos)


def main() -> None:
    p = argparse.ArgumentParser(description="Escribe en PostgreSQL los cambios en vivo de Wikimedia")
    p.add_argument("--parar", type=Path, help="termina cuando exista este archivo")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    parar = (lambda: a.parar.exists()) if a.parar else (lambda: False)
    while not parar():
        try:
            ejecutar(parar)
        except (requests.RequestException, psycopg2.OperationalError, psycopg2.InterfaceError,
                psycopg2.DatabaseError) as e:
            log.warning("reconexión en 2 s: %s", type(e).__name__)
            time.sleep(2)


if __name__ == "__main__":
    main()
