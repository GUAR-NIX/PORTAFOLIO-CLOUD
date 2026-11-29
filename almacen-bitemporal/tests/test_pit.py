"""El generador produce los problemas prometidos y la unión bitemporal no deja pasar nada del futuro."""

from __future__ import annotations

import pyarrow.compute as pc
import pytest

from bitemporal import pit
from bitemporal.generador import DIA, Parametros, generar
from bitemporal.motor import Almacen


@pytest.fixture(scope="module")
def mundo():
    ev, verdad = generar(Parametros(clientes=1500, semilla=3))
    alm = Almacen()
    alm.cargar(ev)
    return ev, verdad, alm


def test_el_generador_es_reproducible():
    a, _ = generar(Parametros(clientes=50, semilla=9))
    b, _ = generar(Parametros(clientes=50, semilla=9))
    assert a.equals(b)


def test_el_mundo_trae_los_problemas_de_los_datos_reales(mundo):
    _, _, alm = mundo
    assert alm.sql("select count(*) - count(distinct id) from eventos")[0][0] > 0                  # duplicados
    assert alm.sql("select count(*) from eventos where tipo = 'anula'")[0][0] > 0                    # anulaciones
    assert alm.sql("select count(*) from eventos where atributo = 'estado' and valor = 'moroso' "
                   "and llegada - vd > 20 * 1440")[0][0] > 0                                         # retroactivos
    assert alm.sql("select count(*) from (select cliente, atributo, vd from eventos where tipo = 'afirma' "
                   "group by all having count(distinct id) > 1)")[0][0] > 0                          # correcciones


def test_la_union_bitemporal_no_ve_el_futuro(mundo):
    """Almacén completo «según lo que se sabía en el corte» = almacén que solo recibió lo llegado hasta el corte."""
    ev, verdad, alm = mundo
    for dia in (120, 200):
        corte = dia * DIA
        ej = pit.ejemplos(verdad, [corte])
        completo = pit.variables(alm, ej, "bitemporal")
        pasado = Almacen()
        pasado.cargar(ev.filter(pc.less_equal(ev["llegada"], corte)))
        solo_pasado = pit.variables(pasado, ej, "solo_tiempo_valido")   # sistema = «hoy», pero hoy es el corte
        assert completo.equals(solo_pasado)


def test_las_uniones_ingenuas_si_ven_el_futuro(mundo):
    _, verdad, alm = mundo
    ej = pit.ejemplos(verdad, [d * DIA for d in (150, 200, 250)])
    vistos = {e: pit.variables(alm, ej, e)["estado"].to_pylist() for e in pit.ESTRATEGIAS}
    assert "baja" in vistos["ingenua"] and "moroso" in vistos["solo_tiempo_valido"]
    assert set(vistos["bitemporal"]) <= {"activo", None}
