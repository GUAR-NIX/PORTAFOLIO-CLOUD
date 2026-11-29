"""Mundo simulado de una empresa de suscripciones, con los problemas de los datos reales.

Cada cliente tiene un riesgo oculto que decide si se da de baja. Lo que llega al almacén:
    plan      al alta y en cambios ocasionales; no dice nada del riesgo
    quejas    contador que sube con cada queja; se queja más quien tiene más riesgo y en el último mes antes de irse.
              Llega a las pocas horas: es una señal legítima
    deuda     un estado de cuenta al mes con un valor provisional que llega 1 a 3 días tarde. Semanas después llega a
              veces una corrección (misma fecha de validez). Tras una baja, cobranzas revisa la cuenta y corrige casi
              siempre, al alza: la corrección lleva información del futuro
    estado    «activo» al alta. Tras la baja, cobranzas marca la cuenta «morosa» con validez desde 20 días antes y luego
              «baja». Es una escritura retroactiva: válida en el pasado, conocida en el futuro
Además: duplicados reenviados más tarde, anulaciones de estados de cuenta y llegadas en cualquier orden.
Tiempos en minutos desde el inicio.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pyarrow as pa

from bitemporal.motor import ESQUEMA_EVENTOS

DIA = 1440


@dataclass
class Parametros:
    clientes: int = 20_000
    dias: int = 365
    semilla: int = 7
    duplicados: float = 0.03
    anulaciones: float = 0.005


def generar(p: Parametros) -> tuple[pa.Table, pa.Table]:
    """Devuelve (eventos, verdad): la verdad tiene alta, baja (o -1) y riesgo de cada cliente, solo para evaluar."""
    rng = np.random.default_rng(p.semilla)
    n, fin = p.clientes, p.dias * DIA
    alta = rng.integers(0, 60 * DIA, n)
    riesgo = rng.beta(2, 5, n)
    # Riesgo diario de baja creciente con el riesgo oculto; muchos no se van dentro del horizonte.
    tasa = 0.0004 * np.exp(5 * riesgo)
    baja = alta + (rng.exponential(1 / tasa) * DIA).astype(np.int64)
    baja = np.where(baja < fin, baja, -1)

    cols: dict[str, list] = {k: [] for k in ESQUEMA_EVENTOS.names}
    contador = 0

    def evento(cliente, atributo, valor, vd, llegada, tipo="afirma"):
        nonlocal contador
        contador += 1
        for k, v in zip(ESQUEMA_EVENTOS.names, (f"e{contador}", cliente, atributo, valor, int(vd), int(llegada), tipo),
                        strict=True):
            cols[k].append(v)

    def horas(media):
        return int(rng.exponential(media) * 60)

    for c in range(n):
        a, b, r = int(alta[c]), int(baja[c]), float(riesgo[c])
        vivo_hasta = b if b >= 0 else fin
        evento(c, "plan", str(rng.choice(["basico", "estandar", "premium"])), a, a + horas(2))
        evento(c, "estado", "activo", a, a + horas(1))
        t = a + int(rng.exponential(120) * DIA)
        while t < vivo_hasta:
            evento(c, "plan", str(rng.choice(["basico", "estandar", "premium"])), t, t + horas(2))
            t += int(rng.exponential(120) * DIA)
        # Quejas: proceso de Poisson con tasa que sube con el riesgo y en los 30 días previos a la baja.
        quejas, t = 0, a
        while True:
            cerca = b >= 0 and t > b - 30 * DIA
            t += int(rng.exponential(1 / (0.01 + 0.05 * r + (0.15 if cerca else 0))) * DIA)
            if t >= vivo_hasta:
                break
            quejas += 1
            evento(c, "quejas", str(quejas), t, t + horas(3))
        # Estados de cuenta mensuales: provisional pronto, corrección tardía (casi segura y al alza tras una baja).
        deuda_real = 0.0
        for m in range(a + 30 * DIA, vivo_hasta, 30 * DIA):
            deuda_real = max(0.0, deuda_real * 0.6 + rng.gamma(2, 20 + 80 * r))
            provisional = round(deuda_real * rng.uniform(0.8, 1.2), 2)
            llegada = m + int(rng.uniform(1, 3) * DIA)
            evento(c, "deuda", f"{provisional:.2f}", m, llegada)
            if rng.random() < p.anulaciones:
                evento(c, "deuda", None, m, llegada + int(rng.uniform(1, 10) * DIA), "anula")
            elif b >= 0 and m > b - 90 * DIA and rng.random() < 0.85:
                evento(c, "deuda", f"{deuda_real * rng.uniform(1.3, 1.8):.2f}", m, b + int(rng.uniform(5, 40) * DIA))
            elif rng.random() < 0.10:
                evento(c, "deuda", f"{deuda_real:.2f}", m, llegada + int(rng.lognormal(2.5, 0.6) * DIA))
        if b >= 0:
            evento(c, "estado", "moroso", b - 20 * DIA, b + int(rng.uniform(3, 15) * DIA))
            evento(c, "estado", "baja", b, b + int(rng.uniform(1, 5) * DIA))

    eventos = pa.table(cols, schema=ESQUEMA_EVENTOS)
    # Duplicados: el mismo evento reenviado entre 1 hora y 3 días después.
    k = int(p.duplicados * eventos.num_rows)
    idx = rng.choice(eventos.num_rows, k, replace=False)
    dup = eventos.take(idx)
    dup = dup.set_column(5, "llegada", pa.array(np.asarray(dup["llegada"]) + rng.integers(60, 3 * DIA, k)))
    eventos = pa.concat_tables([eventos, dup])
    verdad = pa.table({"cliente": np.arange(n), "alta": alta, "baja": baja, "riesgo": riesgo})
    return eventos, verdad
