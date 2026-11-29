"""Pruebas por propiedades (Hypothesis): miles de historias al azar, cada una con su peor caso reducido si falla.

Propiedades:
    1. Lo incremental, en cualquier orden y partición en lotes, es idéntico a la referencia en Python.
    2. Repetir un lote no cambia nada (idempotencia).
    3. Lo que el almacén dice que se sabía en el instante s es lo que sale de mirar solo los eventos llegados hasta s.
    4. En cada instante bitemporal hay como mucho un valor, y los intervalos no se solapan.
"""

from __future__ import annotations

import os

import pyarrow as pa
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from bitemporal import INF, referencia
from bitemporal.motor import ESQUEMA_EVENTOS, Almacen

# Perfiles: HYPOTHESIS_PROFILE=ci (rápido) o completo (por defecto, 400 historias por propiedad).
settings.register_profile("completo", max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("ci", max_examples=120, deadline=None, suppress_health_check=[HealthCheck.too_slow])
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "completo"))
AJUSTES = settings()


@st.composite
def historias(draw):
    """Pocos clientes, atributos y tiempos para provocar empates, duplicados, anulaciones y desorden."""
    n = draw(st.integers(1, 25))
    eventos = []
    for i in range(n):
        e = {"id": f"e{i}", "cliente": draw(st.integers(1, 3)), "atributo": draw(st.sampled_from(["a", "b"])),
             "valor": draw(st.sampled_from(["x", "y", "z", None])), "vd": draw(st.integers(0, 6)),
             "llegada": draw(st.integers(0, 8)), "tipo": draw(st.sampled_from(["afirma"] * 4 + ["anula"]))}
        eventos.append(e)
        if draw(st.integers(0, 5)) == 0:                         # duplicado entregado otra vez, más tarde
            eventos.append({**e, "llegada": e["llegada"] + draw(st.integers(0, 3))})
    orden = draw(st.permutations(range(len(eventos))))
    cortes = sorted(draw(st.sets(st.integers(1, max(1, len(eventos) - 1)), max_size=6)))
    return eventos, [eventos[i] for i in orden], cortes


def lotes(eventos, cortes):
    bordes = [0, *cortes, len(eventos)]
    return [pa.Table.from_pylist(eventos[a:b], schema=ESQUEMA_EVENTOS) for a, b in zip(bordes, bordes[1:], strict=False)
            if b > a]


@AJUSTES
@given(historias())
def test_incremental_igual_a_la_referencia_en_cualquier_orden(h):
    eventos, desordenados, cortes = h
    alm = Almacen()
    for lote in lotes(desordenados, cortes):
        alm.cargar(lote)
    assert alm.filas() == referencia.historia(eventos)


@AJUSTES
@given(historias())
def test_reconstruir_desde_cero_da_lo_mismo(h):
    eventos, desordenados, cortes = h
    alm = Almacen()
    for lote in lotes(desordenados, cortes):
        alm.cargar(lote)
    incremental = alm.filas()
    alm.reconstruir()
    assert alm.filas() == incremental


@AJUSTES
@given(historias())
def test_repetir_un_lote_no_cambia_nada(h):
    _, desordenados, cortes = h
    alm = Almacen()
    partes = lotes(desordenados, cortes)
    for lote in partes:
        alm.cargar(lote)
    antes = alm.filas()
    alm.cargar(partes[0])
    assert alm.filas() == antes


@AJUSTES
@given(historias(), st.integers(0, 12), st.integers(0, 8))
def test_lo_que_se_sabia_en_cada_instante(h, sistema, valido):
    eventos, desordenados, cortes = h
    alm = Almacen()
    for lote in lotes(desordenados, cortes):
        alm.cargar(lote)
    conocidos = [e for e in referencia.deduplicar(eventos) if e["llegada"] <= sistema]
    for cliente in (1, 2, 3):
        for atributo in ("a", "b"):
            evs = [e for e in conocidos if (e["cliente"], e["atributo"]) == (cliente, atributo)]
            esperado = next((v for vd, vh, v in referencia.linea_de_tiempo(evs, sistema) if vd <= valido < vh), None)
            assert alm.valor_en(cliente, atributo, valido, sistema) == esperado


@AJUSTES
@given(historias())
def test_intervalos_bien_formados_y_sin_solapes(h):
    eventos, desordenados, cortes = h
    alm = Almacen()
    for lote in lotes(desordenados, cortes):
        alm.cargar(lote)
    filas = sorted(alm.filas(), key=lambda f: (f[0], f[1], f[5], f[3]))
    for *_, vd, vh, sd, sh in filas:
        assert vd < vh and sd < sh and (vh == INF or vh <= 6) and sd <= 11
    for i, f in enumerate(filas):
        for g in filas[i + 1:]:
            if f[:2] == g[:2]:
                solapa_valido = f[3] < g[4] and g[3] < f[4]
                solapa_sistema = f[5] < g[6] and g[5] < f[6]
                assert not (solapa_valido and solapa_sistema), (f, g)
