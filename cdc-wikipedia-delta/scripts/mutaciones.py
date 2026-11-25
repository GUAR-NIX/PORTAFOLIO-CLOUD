"""¿Sirven las pruebas? Rompe a propósito cada garantía en una copia del código y comprueba que alguna prueba falla.

Necesita las mismas variables que las pruebas de integración (CDC_PRUEBAS=1, PGHOST...).
    python scripts/mutaciones.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DESTINO, CONSUMIDOR = "src/cdc/destino.py", "src/cdc/consumidor.py"
T0 = "        t0 = time.perf_counter()\n"

# (garantía que se rompe, archivo, texto original, texto roto)
MUTACIONES = [
    ("(sin cambios: control)", DESTINO, "", ""),
    ("bronce no descarta lo repetido", DESTINO, 'v is None or f["_lsn"] > v]', "True]"),
    ("plata no se pone al día", DESTINO, "if vb is None or vb == vp:", "if True:"),
    ("se confirma a PostgreSQL antes de escribir", CONSUMIDOR, T0,
     T0 + "        cur.send_feedback(flush_lsn=lsn, reply=False, force=True)\n"),
    ("dentro de una transacción se ignora el orden", DESTINO, '("_seq", "ascending")', '("_seq", "descending")'),
    ("plata ignora los borrados", DESTINO, "s._op = 'D' AND (s._lsn > t._lsn", "s._op = 'Z' AND (s._lsn > t._lsn"),
    ("renombrar no borra la clave vieja", CONSUMIDOR, "if nueva != cambio.clave_anterior:", "if False:"),
    ("se da por buena una copia inicial a medias", CONSUMIDOR, "if existe and marca.exists():", "if existe:"),
    ("la copia inicial no usa la instantánea de la ranura", CONSUMIDOR,
     "            cur.execute(f\"SET TRANSACTION SNAPSHOT '{instantanea}'\")\n", "            time.sleep(1)\n"),
]


def probar(archivo: str, antes: str, despues: str) -> list[str]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copia = Path(tmp)
        for x in ("src", "sql", "tests"):
            shutil.copytree(RAIZ / x, copia / x, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(RAIZ / "pyproject.toml", copia)
        f = copia / archivo
        codigo = f.read_text(encoding="utf-8")
        if antes:
            assert codigo.count(antes) == 1, f"el texto a romper ya no es único en {archivo}: {antes!r}"
            f.write_text(codigo.replace(antes, despues), encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--tb=no", "-q"], cwd=copia,
                           env=os.environ, capture_output=True, text=True, encoding="utf-8")
        if r.returncode not in (0, 1) or "skipped" in r.stdout:
            raise RuntimeError(r.stdout[-1500:])
        return sorted(x.split("::")[1].split(" ")[0] for x in r.stdout.splitlines() if x.startswith("FAILED"))


def main() -> None:
    if os.getenv("CDC_PRUEBAS") != "1":
        sys.exit("define CDC_PRUEBAS=1 y las variables PG* de una base desechable")
    res = []
    for nombre, archivo, antes, despues in MUTACIONES:
        fallan = probar(archivo, antes, despues)
        res.append({"rotura": nombre, "pruebas_que_fallan": fallan})
        print(f"{len(fallan):2d} pruebas fallan | {nombre}", flush=True)
    bien = not res[0]["pruebas_que_fallan"] and all(x["pruebas_que_fallan"] for x in res[1:])
    salida = {"control_sin_fallos": not res[0]["pruebas_que_fallan"], "roturas": len(res) - 1,
              "detectadas": sum(bool(x["pruebas_que_fallan"]) for x in res[1:]), "detalle": res}
    (RAIZ / "reports").mkdir(exist_ok=True)
    (RAIZ / "reports/mutaciones.json").write_text(json.dumps(salida, indent=2, ensure_ascii=False) + "\n",
                                                  encoding="utf-8", newline="\n")
    sys.exit(0 if bien else 1)


if __name__ == "__main__":
    main()
