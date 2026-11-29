"""Procesos reales en paralelo: campañas cortas con muertes, el control positivo y el sesgo de escritura."""

from __future__ import annotations

import os

import pytest

from acid import sesgo
from acid.campana import Campana, argumentos


def campana(tmp_path, *extra: str) -> dict:
    c = Campana(argumentos(["--nombre", "c", "--datos", str(tmp_path), *extra]))
    try:
        return c.ejecutar()
    finally:
        c.cerrar()


@pytest.mark.parametrize("modo", ["relativo", "absoluto"])
def test_muertes_al_azar_sin_anomalias(tmp_path, modo):
    r = campana(tmp_path, "--modo", modo, "--segundos", "15", "--escritores", "4", "--matar-cada", "1.5")
    assert r["correcto"], (r["banco"]["anomalias"], r["conjunto"])
    assert r["procesos_matados"] >= 4 and r["banco"]["transferencias"]["ok"] > 50
    assert r["banco"]["lecturas"]["comprobadas"] > 20


def test_control_positivo_el_verificador_encuentra_el_error(tmp_path):
    r = campana(tmp_path, "--modo", "lectura_vieja", "--segundos", "10", "--escritores", "4", "--agregadores", "0")
    assert not r["correcto"] and r["banco"]["anomalias_por_tipo"].get("actualizacion_perdida", 0) > 0


def test_sesgo_en_delta_y_como_evitarlo(tmp_path):
    assert sesgo.ejecutar("delta", 8, tmp_path)["regla_rota"] > 0
    r = sesgo.ejecutar("delta_materializado", 8, tmp_path)
    assert r["regla_rota"] == 0 and r["rechazo"] > 0


@pytest.mark.skipif(not os.getenv("PGHOST"), reason="necesita un PostgreSQL desechable (PGHOST...)")
def test_sesgo_en_postgresql():
    assert sesgo.ejecutar("pg_repeatable_read", 8)["regla_rota"] > 0
    assert sesgo.ejecutar("pg_serializable", 8)["regla_rota"] == 0
