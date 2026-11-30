"""Implementación de referencia: lenta, sin SQL y escrita para que se lea como la definición.

Un evento afirma (o anula) el valor de un atributo de un cliente a partir de un instante de tiempo válido `vd`, y llega
al almacén en el instante de sistema `llegada`.

Lo que se sabe en el instante de sistema s:
    1. los eventos con llegada <= s; un mismo id repetido cuenta una vez, con su primera llegada
    2. para cada (cliente, atributo, vd) manda el evento que llegó último (empate: el id mayor)
    3. si ese evento es una anulación, en vd no se afirma nada
    4. la línea de tiempo válido: cada afirmación vale desde su vd hasta el vd de la siguiente

La historia bitemporal guarda cada tramo (vd, vh, valor) con el intervalo de sistema [sd, sh) en que se supo así.
"""

from __future__ import annotations

from collections import defaultdict

from bitemporal import INF

Fila = tuple[int, str, str | None, int, int, int, int]   # cliente, atributo, valor, vd, vh, sd, sh


def deduplicar(eventos: list[dict]) -> list[dict]:
    primero: dict[str, dict] = {}
    for e in eventos:
        if e["id"] not in primero or e["llegada"] < primero[e["id"]]["llegada"]:
            primero[e["id"]] = e
    return list(primero.values())


def linea_de_tiempo(eventos: list[dict], s: int) -> list[tuple[int, int, str | None]]:
    """Tramos (vd, vh, valor) de un (cliente, atributo) tal como se sabían en el instante de sistema s."""
    ganador: dict[int, dict] = {}
    for e in eventos:
        if e["llegada"] <= s:
            g = ganador.get(e["vd"])
            if g is None or (e["llegada"], e["id"]) > (g["llegada"], g["id"]):
                ganador[e["vd"]] = e
    afirmados = sorted((vd, e["valor"]) for vd, e in ganador.items() if e["tipo"] == "afirma")
    return [(vd, afirmados[i + 1][0] if i + 1 < len(afirmados) else INF, valor)
            for i, (vd, valor) in enumerate(afirmados)]


def historia(eventos: list[dict]) -> set[Fila]:
    por_clave: dict[tuple[int, str], list[dict]] = defaultdict(list)
    for e in deduplicar(eventos):
        por_clave[(e["cliente"], e["atributo"])].append(e)
    filas: set[Fila] = set()
    for (cliente, atributo), evs in por_clave.items():
        tiempos = sorted({e["llegada"] for e in evs})
        abiertos: dict[tuple[int, int, str | None], int] = {}       # tramo -> desde qué instante de sistema
        for s in tiempos:
            ahora = set(linea_de_tiempo(evs, s))
            for tramo in list(abiertos):
                if tramo not in ahora:
                    filas.add((cliente, atributo, tramo[2], tramo[0], tramo[1], abiertos.pop(tramo), s))
            for tramo in ahora:
                abiertos.setdefault(tramo, s)
        for tramo, sd in abiertos.items():
            filas.add((cliente, atributo, tramo[2], tramo[0], tramo[1], sd, INF))
    return filas


def valor_en(filas: set[Fila], cliente: int, atributo: str, valido: int, sistema: int) -> str | None:
    """Consulta «como era en `valido`, según lo que se sabía en `sistema`»."""
    for c, a, valor, vd, vh, sd, sh in filas:
        if c == cliente and a == atributo and vd <= valido < vh and sd <= sistema < sh:
            return valor
    return None
