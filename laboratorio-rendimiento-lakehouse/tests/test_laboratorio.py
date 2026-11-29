"""Pruebas rápidas con TPC-H SF 0.01 (unos segundos): datos, variantes, motores, sumas de control y resumen."""

import datetime as dt
import json
from decimal import Decimal

import pyarrow as pa
import pytest
from deltalake import DeltaTable

from conftest import SF
from lab_lakehouse import TABLAS
from lab_lakehouse.generar import consultas, generar
from lab_lakehouse.medir import medir
from lab_lakehouse.motores import metricas_explain
from lab_lakehouse.resumen import resumir
from lab_lakehouse.sumas import normalizar, suma_control
from lab_lakehouse.variantes import VARIANTES, escribir, ruta_variante


def test_dbgen_genera_las_8_tablas(datos):
    info = generar(SF, datos)
    assert set(info["filas"]) == set(TABLAS)
    assert info["filas"]["lineitem"] > 50_000
    assert info["filas"]["nation"] == 25 and info["filas"]["region"] == 5


def test_las_22_consultas_estan_versionadas():
    qs = consultas()
    assert sorted(qs) == list(range(1, 23))
    assert all(q.lstrip().upper().startswith(("SELECT", "WITH")) for q in qs.values())


def test_suma_de_control_ignora_orden_y_tipo_numerico():
    a = pa.table({"x": [Decimal("1.005"), Decimal("2.50")], "d": [dt.date(1995, 1, 1), None]})
    b = pa.table({"x": [2.5, 1.0049999999], "d": [None, dt.date(1995, 1, 1)]})
    assert suma_control(a) == suma_control(b)
    assert suma_control(a) != suma_control(pa.table({"x": [2.5, 1.02], "d": [None, dt.date(1995, 1, 1)]}))
    assert normalizar(-0.001) == "0.00"


@pytest.mark.parametrize("nombre", ["pq_base", "pq_particionado", "delta_base", "delta_zorder"])
def test_variante_conserva_todas_las_filas(datos, nombre):
    info = escribir(SF, VARIANTES[nombre], datos)
    assert info["archivos_total"] >= len(TABLAS)
    carpeta = ruta_variante(SF, nombre, datos)
    if VARIANTES[nombre].formato == "delta":
        dt_ = DeltaTable(str(carpeta / "lineitem"))
        vivos = {p.replace("\\", "/").split("/lineitem/")[-1] for p in dt_.file_uris()}
        en_disco = {p.relative_to(carpeta / "lineitem").as_posix() for p in (carpeta / "lineitem").rglob("*.parquet")}
        assert vivos == en_disco, "tras vacuum, los archivos en disco son exactamente los del snapshot"
    if VARIANTES[nombre].particion:
        assert len(list((carpeta / "lineitem").glob("l_shipmode=*"))) == 7


def test_motores_y_variantes_devuelven_lo_mismo(datos):
    for nombre in ("pq_base", "pq_particionado", "delta_base"):
        escribir(SF, VARIANTES[nombre], datos)
    combos = [("pq_base", "duckdb", "parquet"), ("pq_base", "datafusion", "parquet"),
              ("pq_particionado", "duckdb", "parquet"), ("pq_particionado", "datafusion", "parquet"),
              ("delta_base", "duckdb", "delta"), ("delta_base", "datafusion", "delta"),
              ("delta_base", "datafusion", "archivos")]
    solo = [1, 6, 12, 18]
    sumas = [medir(SF, v, m, modo, reps=1, datos=datos, solo=solo)["sumas"] for v, m, modo in combos]
    assert all(s == sumas[0] for s in sumas), sumas


def test_medir_registra_tiempos_bytes_y_perfil(datos):
    escribir(SF, VARIANTES["pq_base"], datos)
    r = medir(SF, "pq_base", "duckdb", "parquet", reps=2, datos=datos, solo=[6])
    tiempos = [e for e in r["ejecuciones"] if e["q"]]
    assert len(tiempos) == 2 and all(e["suma_ok"] and e["s"] > 0 for e in tiempos)
    assert r["perfil"][6]["bytes_leidos"] > 0
    assert r["perfil"][6]["grupos_candidatos"] >= r["perfil"][6]["grupos_leidos"] >= 1


def test_parser_de_explain_analyze():
    plan = ("DataSourceExec: file_groups=..., metrics=[output_rows=60.17 K, files_ranges_pruned_statistics=32 total "
            "→ 32 matched, row_groups_pruned_statistics=10 total → 3 matched, bytes_scanned=365.7 K, files_opened=32]\n"
            "  DeltaScanExec, metrics=[count_files_scanned=2]")
    m = metricas_explain(plan)
    assert m["bytes_leidos"] == 365_700 and m["rangos_abiertos"] == 32
    assert (m["grupos_candidatos"], m["grupos_leidos"], m["archivos_delta"]) == (10, 3, 2)


def test_resumen_detecta_discrepancias(tmp_path, datos):
    escribir(SF, VARIANTES["pq_base"], datos)
    carpeta = tmp_path / "mediciones" / f"sf{SF:g}"
    carpeta.mkdir(parents=True)
    for motor in ("duckdb", "datafusion"):
        r = medir(SF, "pq_base", motor, "parquet", reps=3, datos=datos, solo=[1, 6])
        if motor == "datafusion":
            r["sumas"]["6"] = "alterada"
        (carpeta / f"{motor}__pq_base__parquet.json").write_text(json.dumps(r), encoding="utf-8")
    res = resumir(SF, reportes=tmp_path, datos=datos)
    assert res["consultas_excluidas"] == [6] and res["consultas_comparadas"] == [1]
    c = res["combinaciones"]["duckdb|pq_base|parquet|"]
    assert c["total_ic95_s"][0] <= c["total_s"] <= c["total_ic95_s"][1] + 1e-9
