"""¿Sirven las pruebas por propiedades? Rompe a propósito cada regla del motor y comprueba que Hypothesis lo detecta.

    python scripts/mutaciones.py            # escribe reports/mutaciones.json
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
MOTOR = "src/bitemporal/motor.py"

# (regla que se rompe, texto original, texto roto)
MUTACIONES = [
    ("(sin cambios: control)", "", ""),
    ("un duplicado tardío cuenta con su última llegada", "min(llegada) as llegada", "max(llegada) as llegada"),
    ("en un empate de llegada gana el id menor", "order by e.llegada desc, e.id desc",
     "order by e.llegada desc, e.id asc"),
    ("gana el evento más antiguo", "order by e.llegada desc, e.id desc", "order by e.llegada asc, e.id desc"),
    ("las anulaciones se ignoran", "from ganador where tipo = 'afirma'", "from ganador where true"),
    ("un tramo que reaparece se junta con el anterior", "group by cliente, atributo, valor, vd, vh, g",
     "group by cliente, atributo, valor, vd, vh"),
    ("se ve un evento antes de que llegue", "and e.llegada <= sr.s", "and e.llegada <= sr.s + 1"),
    ("un lote no borra la historia vieja de sus claves", 'self.sql("delete from historia where',
     'pass  # self.sql("delete from historia where'),
    ("el lote recalcula solo con sus propios eventos", "from eventos semi join claves using (cliente, atributo)",
     "from lote semi join claves using (cliente, atributo)"),
]


def probar(antes: str, despues: str) -> list[str]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copia = Path(tmp)
        for x in ("src", "tests"):
            shutil.copytree(RAIZ / x, copia / x, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(RAIZ / "pyproject.toml", copia)
        f = copia / MOTOR
        codigo = f.read_text(encoding="utf-8")
        if antes:
            assert codigo.count(antes) == 1, f"el texto a romper ya no es único: {antes!r}"
            if "from lote" in despues:       # el lote sigue registrado: se reemplaza su desregistro
                codigo = codigo.replace('            c.unregister("lote")\n', "")
            f.write_text(codigo.replace(antes, despues), encoding="utf-8")
        env = {**os.environ, "HYPOTHESIS_PROFILE": "ci", "PYTHONUTF8": "1"}
        r = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--tb=no", "-q",
                            "tests/test_propiedades.py"], cwd=copia, env=env, capture_output=True, text=True,
                           encoding="utf-8")
        return sorted(x.split("::")[1].split(" ")[0] for x in r.stdout.splitlines() if x.startswith("FAILED"))


def main() -> None:
    res = []
    for nombre, antes, despues in MUTACIONES:
        fallan = probar(antes, despues)
        res.append({"rotura": nombre, "propiedades_que_fallan": fallan})
        print(f"{len(fallan)} de 5 fallan | {nombre}", flush=True)
    salida = {"control_sin_fallos": not res[0]["propiedades_que_fallan"], "roturas": len(res) - 1,
              "detectadas": sum(bool(x["propiedades_que_fallan"]) for x in res[1:]), "detalle": res}
    (RAIZ / "reports").mkdir(exist_ok=True)
    (RAIZ / "reports/mutaciones.json").write_text(json.dumps(salida, indent=2, ensure_ascii=False) + "\n",
                                                  encoding="utf-8", newline="\n")
    sys.exit(0 if salida["control_sin_fallos"] and salida["detectadas"] == salida["roturas"] else 1)


if __name__ == "__main__":
    main()
