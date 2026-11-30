"""Suma de control de un resultado, independiente del motor y del orden de las filas.

Cada valor se normaliza a texto: los números (DECIMAL, DOUBLE, enteros) se redondean a 2 decimales, porque
DuckDB devuelve AVG como DOUBLE y DataFusion como DECIMAL con más escala; las fechas van en ISO; NULL es "∅".
Las filas se ordenan antes de calcular el SHA-256, así un empate en ORDER BY no cambia la suma.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from decimal import Decimal

import pyarrow as pa


def normalizar(valor: object) -> str:
    if valor is None:
        return "∅"
    if isinstance(valor, bool):
        return str(valor)
    if isinstance(valor, (int, float, Decimal)):
        texto = f"{round(float(valor), 2):.2f}"
        return "0.00" if texto == "-0.00" else texto
    if isinstance(valor, (dt.date, dt.datetime)):
        return valor.isoformat()
    return str(valor)


def filas_normalizadas(tabla: pa.Table) -> list[str]:
    columnas = [c.to_pylist() for c in tabla.columns]
    return sorted("|".join(normalizar(col[i]) for col in columnas) for i in range(tabla.num_rows))


def suma_control(tabla: pa.Table) -> str:
    h = hashlib.sha256()
    h.update(f"{tabla.num_columns}x{tabla.num_rows}\n".encode())
    for fila in filas_normalizadas(tabla):
        h.update(fila.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:16]
