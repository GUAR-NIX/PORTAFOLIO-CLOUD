"""De extremo a extremo contra un PostgreSQL real con `wal_level = logical` y procesos que se matan.

Solo con CDC_PRUEBAS=1 y una base local desechable (en CI, un contenedor):
    CDC_PRUEBAS=1 PGHOST=localhost PGUSER=cdc PGPASSWORD=... PGDATABASE=prueba pytest tests/test_integracion.py
"""

from __future__ import annotations

import os
import random
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.getenv("CDC_PRUEBAS") != "1", reason="necesita CDC_PRUEBAS=1 y PostgreSQL")
RAIZ = Path(__file__).resolve().parents[1]


class Banco:
    def __init__(self, tmp: Path):
        import psycopg2

        if os.environ.get("PGHOST") not in {"localhost", "127.0.0.1"}:
            pytest.fail("solo en una base local desechable")
        self.pg, self.tmp, self.proc, self.azar = psycopg2, tmp, None, random.Random(7)
        self.env = {**os.environ, "PYTHONPATH": str(RAIZ / "src"), "PYTHONUTF8": "1"}
        for _ in range(50):
            try:
                self.sql("select pg_drop_replication_slot(slot_name) from pg_replication_slots")
                break
            except psycopg2.errors.ObjectInUse:
                time.sleep(0.2)
        self.sql("drop schema if exists wiki, control cascade", "drop publication if exists cdc",
                 (RAIZ / "sql/01_esquema.sql").read_text(encoding="utf-8"))

    def sql(self, *consultas):
        with self.pg.connect("") as c, c.cursor() as cur:
            for q in consultas:
                cur.execute(q)
            r = cur.fetchall() if cur.description else None
        c.close()
        return r

    def operar(self, n: int, con_menor: bool = False) -> None:
        """Operaciones al azar (semilla fija): altas, ediciones, borrados y renombres, en transacciones de 1 a 5."""
        from cdc.fuente import aplicar

        with self.pg.connect("") as c:
            hechas = 0
            while hechas < n:
                with c.cursor() as cur:
                    for _ in range(self.azar.randint(1, 5)):
                        t = f"P{self.azar.randint(0, 120)}"
                        op = {"wiki": self.azar.choice(["es", "en"]), "titulo": t, "espacio": 0, "bot": False,
                              "ts": datetime.now(UTC)}
                        x = self.azar.random()
                        if x < 0.75:
                            op |= {"accion": "editar", "revision": hechas, "bytes": self.azar.randint(0, 9999),
                                   "delta": 1, "nueva": False, "menor": self.azar.random() < 0.5}
                        elif x < 0.88:
                            op |= {"accion": "borrar"}
                        else:
                            op |= {"accion": "renombrar", "destino": f"R{self.azar.randint(0, 60)}"}
                        aplicar(cur, op, con_menor)
                        hechas += 1
                    if self.azar.random() < 0.1:
                        c.rollback()                    # una transacción deshecha no debe llegar al lago
                    else:
                        c.commit()
        c.close()

    def lanzar(self, *extra: str) -> None:
        log = (self.tmp / "consumidor.log").open("ab")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "cdc.consumidor", "--destino", str(self.tmp / "lago"), "--metricas",
             str(self.tmp / "m.jsonl"), "--intervalo", "0.3", *extra], cwd=RAIZ, env=self.env, stdout=log, stderr=log,
            stdin=subprocess.DEVNULL)

    def matar(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()

    def al_dia(self) -> None:
        # Una ranura recién creada ya va "al día": primero tiene que existir la copia inicial.
        for _ in range(150):
            if (self.tmp / "lago/instantanea.json").exists():
                break
            time.sleep(0.2)
        meta = self.sql("select pg_current_wal_lsn()::text")[0][0]
        for _ in range(150):
            r = self.sql("select pg_logical_emit_message(true, 'cdc', 'x')",
                         f"select confirmed_flush_lsn >= '{meta}'::pg_lsn from pg_replication_slots")
            if r and r[0][0]:
                return
            assert self.proc.poll() is None, (self.tmp / "consumidor.log").read_text(encoding="utf-8")[-2000:]
            time.sleep(0.2)
        raise AssertionError("no se puso al día")

    def verificar(self) -> dict:
        from cdc.verificar import verificar

        r = verificar(self.tmp / "lago", self.tmp / "m.jsonl")
        assert r["tablas"]["pagina"]["cambios_en_bronce"] > 50, "la prueba no llegó a replicar nada"
        return r


@pytest.fixture
def b(tmp_path):
    banco = Banco(tmp_path)
    yield banco
    banco.matar()


def test_replica_identica_con_instantanea_borrados_y_renombres(b):
    b.operar(150)
    b.lanzar()
    b.operar(3000)      # escrituras a la vez que se hace la copia inicial
    b.al_dia()
    b.operar(400)
    b.al_dia()
    r = b.verificar()
    assert r["correcto"], r
    ops = r["tablas"]["pagina"]["por_operacion"]
    assert all(ops[o]["bronce"] > 0 for o in "IUD")
    assert r["instantanea"]["pagina"] > 0


def test_muertes_subitas_repetidas(b):
    b.operar(50)
    b.lanzar()
    b.al_dia()
    b.matar()
    for _ in range(4):
        b.lanzar()
        b.operar(200)
        time.sleep(b.azar.uniform(0.6, 1.6))
        b.matar()
        b.operar(60)
    b.lanzar()
    b.al_dia()
    r = b.verificar()
    assert r["correcto"], r


@pytest.mark.parametrize("punto", ["tras_bronce", "tras_plata"])
def test_muerte_en_el_peor_momento(b, punto):
    b.operar(60)
    b.lanzar()
    b.operar(100)
    b.al_dia()
    b.matar()
    b.operar(150)
    b.lanzar("--fallo", punto, "--fallo-hecho", str(b.tmp / "hecho"))
    assert b.proc.wait(timeout=30) == 137
    b.operar(80)
    b.lanzar()
    b.al_dia()
    r = b.verificar()
    assert r["correcto"], r
    if punto == "tras_plata":
        assert r["reenviados_y_descartados"] > 0, "PostgreSQL debió reenviar lo que no se confirmó"


def test_columna_nueva_en_caliente(b):
    b.lanzar()
    b.al_dia()
    b.operar(120)
    b.sql("alter table wiki.pagina add column es_menor boolean")
    b.operar(200, con_menor=True)
    b.al_dia()
    r = b.verificar()
    assert r["correcto"], r


def test_instantanea_interrumpida_se_rehace(b):
    b.operar(100)
    b.lanzar()
    b.al_dia()
    b.matar()
    (b.tmp / "lago/instantanea.json").unlink()      # como si hubiera muerto antes de terminar la copia inicial
    b.operar(100)
    b.lanzar()
    b.al_dia()
    b.operar(200)
    b.al_dia()
    r = b.verificar()
    assert r["correcto"], r


def test_el_verificador_detecta_un_lago_alterado(b):
    """Control: si alguien toca el lago, la verificación tiene que fallar."""
    from deltalake import DeltaTable

    b.lanzar()
    b.al_dia()
    b.operar(120)
    b.al_dia()
    b.matar()
    assert b.verificar()["correcto"]
    DeltaTable(b.tmp / "lago/plata/proyecto").update(updates={"ediciones": "ediciones + 1"}, predicate="wiki = 'es'")
    r = b.verificar()
    assert not r["correcto"] and r["tablas"]["proyecto"]["diferencias_plata_vs_postgres"] == 2
