"""Predicción y explicación con el modelo de informalidad; la usan la API (Fase 8) y la app (Fase 9).

No depende de FastAPI ni de Streamlit: solo del artefacto guardado por scripts/entrenar_informalidad.py.
La copia publicada del modelo no se versiona en Git: está en el GitHub Release `artifacts-v1` y se descarga
(verificando su SHA-256) la primera vez que hace falta, por ejemplo al arrancar la app en Streamlit Cloud.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
RUTAS_CANDIDATAS = [
    RAIZ / "models" / "informalidad_lgbm.joblib",        # el que genera el entrenamiento local
    RAIZ / "app" / "modelo" / "informalidad_lgbm.joblib",  # copia publicada (se descarga del Release)
]
URL_COPIA_PUBLICADA = ("https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/releases/download/artifacts-v1/"
                       "observatorio-laboral-ec__app__modelo__informalidad_lgbm.joblib")
SHA256_COPIA_PUBLICADA = "e2385d89aaca1c3371c5d812062fbc03f0febb065e640d32a26793b9e500413e"


class ValoresNoValidos(ValueError):
    """Alguna categoría no existe en el modelo; `errores` lleva lo recibido y los valores válidos."""

    def __init__(self, errores: dict):
        super().__init__(f"Valores no válidos: {', '.join(errores)}")
        self.errores = errores


def ruta_modelo() -> Path:
    if os.environ.get("MODELO_RUTA"):
        return Path(os.environ["MODELO_RUTA"])
    for r in RUTAS_CANDIDATAS:
        if r.exists():
            return r
    return RUTAS_CANDIDATAS[0]


def descargar_copia_publicada(destino: Path = RUTAS_CANDIDATAS[1]) -> Path:
    """Descarga la copia publicada del modelo desde el GitHub Release y comprueba su SHA-256."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, temporal = tempfile.mkstemp(dir=destino.parent, prefix=".descarga-")
    try:
        resumen = hashlib.sha256()
        cabeceras = {"User-Agent": "observatorio-laboral-ec"}
        peticion = urllib.request.Request(URL_COPIA_PUBLICADA, headers=cabeceras)
        with os.fdopen(fd, "wb") as salida, urllib.request.urlopen(peticion, timeout=60) as respuesta:
            for bloque in iter(lambda: respuesta.read(1 << 20), b""):
                resumen.update(bloque)
                salida.write(bloque)
        if resumen.hexdigest() != SHA256_COPIA_PUBLICADA:
            raise ValueError("La copia descargada del modelo no coincide con su SHA-256")
        os.replace(temporal, destino)
    finally:
        Path(temporal).unlink(missing_ok=True)
    return destino


@lru_cache(maxsize=4)
def cargar(ruta: str) -> dict:
    p = Path(ruta)
    if not p.exists():
        raise FileNotFoundError(f"No existe el modelo en {p}. Entrénalo con scripts/entrenar_informalidad.py")
    return joblib.load(p)


def artefacto() -> dict:
    ruta = ruta_modelo()
    if not ruta.exists() and not os.environ.get("MODELO_RUTA"):
        ruta = descargar_copia_publicada()
    return cargar(str(ruta))


def opciones(a: dict) -> dict[str, list[str]]:
    return {c: [str(v) for v in a["categorias"][c] if str(v) != "Sin dato"] for c in a["categoricas"]}


def a_dataframe(perfil: dict, a: dict) -> pd.DataFrame:
    errores = {}
    for c in a["categoricas"]:
        validas = [str(v) for v in a["categorias"][c]]
        if perfil.get(c) not in validas:
            errores[c] = {"recibido": perfil.get(c), "validos": [v for v in validas if v != "Sin dato"]}
    if errores:
        raise ValoresNoValidos(errores)
    fila = pd.DataFrame([{v: perfil[v] for v in a["variables"]}])
    for c in a["categoricas"]:
        fila[c] = pd.Categorical(fila[c], categories=a["categorias"][c])
    fila["edad"] = fila["edad"].astype("float64")
    return fila


def predecir(perfil: dict, a: dict | None = None) -> tuple[float, pd.Series]:
    """Probabilidad de informalidad y contribución SHAP (log-odds) de cada variable."""
    a = artefacto() if a is None else a
    X = a_dataframe(perfil, a)
    modelo = a["modelo"]
    prob = float(modelo.predict_proba(X)[0, 1])
    contrib = np.asarray(modelo.booster_.predict(X, pred_contrib=True))[0, :-1]  # el último es el sesgo
    return prob, pd.Series(contrib, index=a["variables"], dtype=float)
