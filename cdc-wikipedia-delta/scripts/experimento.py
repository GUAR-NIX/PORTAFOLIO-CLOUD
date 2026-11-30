"""Captura en vivo con fallos provocados: crea un PostgreSQL desechable, lanza los procesos, los rompe y verifica.

    python scripts/experimento.py --pg-bin "C:/Program Files/PostgreSQL/18/bin" --minutos 60

Fallos (en minutos relativos a la duración): muertes súbitas del consumidor, muerte justo después de escribir bronce,
muerte justo después de escribir plata (antes de confirmar a PostgreSQL), muerte de la fuente, caída de PostgreSQL con
`pg_ctl stop -m immediate`, una columna nueva en caliente y una pausa larga del consumidor.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg2

RAIZ = Path(__file__).resolve().parents[1]
DATOS = RAIZ / "data"
PUERTO = "55497"

# (fracción de la duración, acción)
GUION = [
    (0.10, "matar_consumidor"), (0.18, "fallo_tras_bronce"), (0.26, "matar_fuente"), (0.34, "columna_nueva"),
    (0.42, "fallo_tras_plata"), (0.50, "caida_postgres"), (0.60, "matar_consumidor"), (0.68, "pausa_consumidor"),
    (0.82, "matar_consumidor"), (0.90, "matar_consumidor"),
]


class Experimento:
    def __init__(self, pg_bin: Path, minutos: float):
        self.pg_bin, self.seg = pg_bin, minutos * 60
        self.env = {**os.environ, "PGHOST": "127.0.0.1", "PGPORT": PUERTO, "PGUSER": "cdc", "PGDATABASE": "wiki",
                    "PGPASSWORD": "solo-local", "PGCONNECT_TIMEOUT": "5", "PYTHONPATH": str(RAIZ / "src"),
                    "PYTHONUTF8": "1"}
        os.environ.update({k: v for k, v in self.env.items() if k.startswith("PG")})
        self.fuente = self.consumidor = None
        self.incidentes: list[dict] = []
        self.t0 = time.monotonic()

    # ---------------------------------------------------------------- PostgreSQL desechable
    def pg(self, *args: str, **kw) -> None:
        exe = self.pg_bin / (args[0] + (".exe" if os.name == "nt" else ""))
        subprocess.run([str(exe), *args[1:]], check=True, env=self.env, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, **kw)

    def arrancar_pg(self) -> None:
        exe = self.pg_bin / ("pg_ctl.exe" if os.name == "nt" else "pg_ctl")
        opciones = f"-p {PUERTO} -c listen_addresses=127.0.0.1 -c wal_level=logical -c synchronous_commit=on"
        # Sin esperar a los hijos: pg_ctl deja al servidor corriendo.
        orden = [str(exe), "-D", str(DATOS / "pg"), "-o", opciones, "-l", str(DATOS / "pg.log"), "-w", "start"]
        subprocess.Popen(orden, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL)
        for _ in range(120):
            try:
                psycopg2.connect("dbname=postgres").close()
                return
            except psycopg2.OperationalError:
                time.sleep(0.5)
        raise RuntimeError("PostgreSQL no arrancó")

    def crear(self) -> None:
        if DATOS.exists():
            shutil.rmtree(DATOS)
        DATOS.mkdir()
        self.pg("initdb", "-D", str(DATOS / "pg"), "-U", "cdc", "-A", "trust", "-E", "UTF8", "--locale=C")
        self.arrancar_pg()
        con = psycopg2.connect("dbname=postgres")
        con.autocommit = True
        con.cursor().execute("create database wiki")
        con.close()
        with psycopg2.connect("") as c, c.cursor() as cur:
            cur.execute((RAIZ / "sql/01_esquema.sql").read_text(encoding="utf-8"))

    # ---------------------------------------------------------------- procesos
    def _proc(self, modulo: str, *args: str) -> subprocess.Popen:
        reg = (DATOS / f"{modulo}.log").open("ab")
        return subprocess.Popen([sys.executable, "-m", f"cdc.{modulo}", *args], cwd=RAIZ, env=self.env, stdout=reg,
                                stderr=reg, stdin=subprocess.DEVNULL)

    def lanzar_fuente(self) -> None:
        self.fuente = self._proc("fuente", "--parar", str(DATOS / "parar_fuente"))

    def lanzar_consumidor(self, fallo: str | None = None) -> None:
        extra = ["--fallo", fallo, "--fallo-hecho", str(DATOS / f"hecho_{fallo}")] if fallo else []
        self.consumidor = self._proc("consumidor", "--destino", str(DATOS / "lago"), "--metricas",
                                     str(DATOS / "metricas.jsonl"), "--parar", str(DATOS / "parar_consumidor"), *extra)

    def anotar(self, que: str, **datos) -> None:
        ev = {"t": round(time.monotonic() - self.t0, 1), "hora": datetime.now(UTC).isoformat(timespec="milliseconds"),
              "evento": que, **datos}
        self.incidentes.append(ev)
        print(ev, flush=True)

    # ---------------------------------------------------------------- fallos
    def matar_consumidor(self) -> None:
        self.consumidor.kill()
        self.consumidor.wait()
        self.anotar("matar_consumidor")
        time.sleep(3)
        self.lanzar_consumidor()

    def _fallo(self, punto: str) -> None:
        self.consumidor.kill()
        self.consumidor.wait()
        self.lanzar_consumidor(punto)
        codigo = self.consumidor.wait(timeout=120)
        self.anotar(f"fallo_{punto}", codigo=codigo)
        self.lanzar_consumidor()

    def fallo_tras_bronce(self) -> None:
        self._fallo("tras_bronce")

    def fallo_tras_plata(self) -> None:
        self._fallo("tras_plata")

    def matar_fuente(self) -> None:
        self.fuente.kill()
        self.fuente.wait()
        self.anotar("matar_fuente")
        time.sleep(10)
        self.lanzar_fuente()

    def columna_nueva(self) -> None:
        with psycopg2.connect("") as c, c.cursor() as cur:
            cur.execute("alter table wiki.pagina add column es_menor boolean")
        self.anotar("columna_nueva", columna="es_menor")

    def caida_postgres(self) -> None:
        self.pg("pg_ctl", "-D", str(DATOS / "pg"), "stop", "-m", "immediate")
        self.anotar("caida_postgres")
        time.sleep(15)
        self.arrancar_pg()
        self.anotar("postgres_arriba")

    def pausa_consumidor(self) -> None:
        self.consumidor.kill()
        self.consumidor.wait()
        espera = max(20.0, 0.06 * self.seg)
        self.anotar("pausa_consumidor", segundos=round(espera))
        fin = time.monotonic() + espera
        while time.monotonic() < fin:
            self.muestra()
            time.sleep(5)
        self.lanzar_consumidor()
        self.anotar("fin_pausa")

    # ---------------------------------------------------------------- mediciones
    def muestra(self) -> None:
        try:
            with psycopg2.connect("") as c, c.cursor() as cur:
                cur.execute("""select coalesce(pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn), 0)::bigint,
                                      (select coalesce(max(eventos), 0) from control.marca),
                                      (select count(*) from wiki.pagina)
                               from pg_replication_slots where slot_name = 'cdc_delta'""")
                f = cur.fetchone() or (0, 0, 0)
            m = {"t": round(time.monotonic() - self.t0, 1), "retraso_bytes": f[0], "eventos": f[1], "paginas": f[2]}
        except psycopg2.Error:
            m = {"t": round(time.monotonic() - self.t0, 1), "caido": True}
        with (DATOS / "muestras.jsonl").open("a", encoding="utf-8") as a:
            a.write(json.dumps(m) + "\n")

    def vigilar(self, con_fuente: bool = True) -> None:
        for nombre, proc, lanzar in (("fuente", self.fuente, self.lanzar_fuente),
                                     ("consumidor", self.consumidor, self.lanzar_consumidor)):
            if proc.poll() is not None and (con_fuente or nombre != "fuente"):
                self.anotar("salida_inesperada", proceso=nombre, codigo=proc.returncode)
                lanzar()

    def ejecutar(self) -> dict:
        self.crear()
        self.t0 = time.monotonic()
        self.anotar("inicio", postgres=psycopg2.connect("").server_version)
        self.lanzar_fuente()
        time.sleep(min(90, 0.05 * self.seg))          # datos previos para que la instantánea inicial tenga trabajo
        self.lanzar_consumidor()
        self.anotar("consumidor_conectado")
        guion = list(GUION)
        while time.monotonic() - self.t0 < self.seg:
            if guion and time.monotonic() - self.t0 >= guion[0][0] * self.seg:
                getattr(self, guion.pop(0)[1])()
            self.vigilar()
            self.muestra()
            time.sleep(5)
        (DATOS / "parar_fuente").touch()
        self.fuente.wait(timeout=90)
        self.anotar("fuente_detenida")
        self.esperar_al_dia()
        (DATOS / "parar_consumidor").touch()
        self.consumidor.wait(timeout=60)
        self.anotar("fin")
        (DATOS / "incidentes.json").write_text(json.dumps(self.incidentes, indent=1), encoding="utf-8")
        sys.path.insert(0, str(RAIZ / "src"))
        from cdc.verificar import verificar

        r = verificar(DATOS / "lago", DATOS / "metricas.jsonl")
        r["minutos"] = round(self.seg / 60, 1)
        return r

    def esperar_al_dia(self) -> None:
        with psycopg2.connect("") as c, c.cursor() as cur:
            cur.execute("select pg_current_wal_lsn()")
            meta = cur.fetchone()[0]
        for _ in range(120):
            with psycopg2.connect("") as c, c.cursor() as cur:
                cur.execute("select pg_logical_emit_message(true, 'cdc', 'latido')")   # avanza el WAL visible
                cur.execute("select confirmed_flush_lsn >= %s::pg_lsn from pg_replication_slots "
                            "where slot_name = 'cdc_delta'", (meta,))
                if cur.fetchone()[0]:
                    return
            self.vigilar(con_fuente=False)
            time.sleep(1)
        raise RuntimeError("el consumidor no se puso al día")

    def cerrar(self) -> None:
        for p in (self.fuente, self.consumidor):
            if p and p.poll() is None:
                p.kill()
        with contextlib.suppress(subprocess.CalledProcessError, FileNotFoundError):
            self.pg("pg_ctl", "-D", str(DATOS / "pg"), "stop", "-m", "fast")


def main() -> None:
    p = argparse.ArgumentParser(description="Captura en vivo con fallos provocados")
    p.add_argument("--pg-bin", type=Path, required=True)
    p.add_argument("--minutos", type=float, default=60)
    p.add_argument("--dejar-arriba", action="store_true", help="no apaga PostgreSQL al terminar")
    a = p.parse_args()
    e = Experimento(a.pg_bin, a.minutos)
    try:
        r = e.ejecutar()
        (DATOS / "verificacion.json").write_text(json.dumps(r, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(r, indent=2, ensure_ascii=False))
        print("CORRECTO" if r["correcto"] else "FALLÓ")
        sys.exit(0 if r["correcto"] else 1)
    finally:
        if not a.dejar_arriba:
            e.cerrar()


if __name__ == "__main__":
    main()
