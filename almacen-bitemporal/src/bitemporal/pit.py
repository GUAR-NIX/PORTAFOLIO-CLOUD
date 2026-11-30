"""Conjuntos de entrenamiento «point-in-time» y cuánto engaña una unión que mira el futuro.

Cada ejemplo es (cliente, fecha de corte). La etiqueta: ¿se da de baja en los 30 días siguientes? Las variables
salen del almacén bitemporal de tres maneras:
    ingenua            el valor más reciente de todo, como una tabla «actual» unida sin cuidado
    solo_tiempo_valido el valor vigente en la fecha de corte, pero según lo que se sabe HOY (incluye correcciones y
                       escrituras retroactivas que llegaron después del corte)
    bitemporal         el valor vigente en la fecha de corte según lo que se sabía EN la fecha de corte
En producción el modelo solo puede ver lo tercero. Un modelo entrenado y evaluado con otra cosa parece mejor de lo
que es.
"""

from __future__ import annotations

import numpy as np
import pyarrow as pa
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from bitemporal import INF
from bitemporal.generador import DIA
from bitemporal.motor import Almacen

ESTRATEGIAS = ("ingenua", "solo_tiempo_valido", "bitemporal")
HORIZONTE = 30 * DIA
PLANES, ESTADOS = ["basico", "estandar", "premium"], ["activo", "moroso", "baja"]


def ejemplos(verdad: pa.Table, cortes: list[int]) -> pa.Table:
    alta, baja = np.asarray(verdad["alta"]), np.asarray(verdad["baja"])
    filas = {"cliente": [], "corte": [], "etiqueta": [], "antiguedad": []}
    for corte in cortes:
        vivos = np.flatnonzero((alta <= corte) & ((baja < 0) | (baja > corte)))
        filas["cliente"].extend(vivos.tolist())
        filas["corte"].extend([corte] * len(vivos))
        filas["etiqueta"].extend(((baja[vivos] > corte) & (baja[vivos] <= corte + HORIZONTE)).astype(int).tolist())
        filas["antiguedad"].extend(((corte - alta[vivos]) / DIA).tolist())
    return pa.table(filas)


def variables(alm: Almacen, ej: pa.Table, estrategia: str) -> pa.Table:
    """Une cada ejemplo con la historia bitemporal en el instante (válido, sistema) que dicta la estrategia."""
    valido = "e.corte" if estrategia != "ingenua" else str(INF - 1)
    sistema = "e.corte" if estrategia == "bitemporal" else str(INF - 1)
    alm.con.register("ej", ej)
    t = alm.con.sql(f"""
        select e.cliente, e.corte, e.etiqueta, e.antiguedad,
               max(h.valor) filter (where h.atributo = 'plan') as plan,
               max(h.valor) filter (where h.atributo = 'estado') as estado,
               coalesce(max(h.valor) filter (where h.atributo = 'quejas'), '0')::int as quejas,
               coalesce(max(h.valor) filter (where h.atributo = 'deuda'), '0')::double as deuda
        from ej e left join historia h
          on h.cliente = e.cliente and h.vd <= {valido} and {valido} < h.vh and h.sd <= {sistema} and {sistema} < h.sh
        group by all order by e.corte, e.cliente""").to_arrow_table()
    alm.con.unregister("ej")
    return t


def matriz(t: pa.Table) -> np.ndarray:
    plan, estado = t["plan"].to_pylist(), t["estado"].to_pylist()
    return np.column_stack([
        np.asarray(t["antiguedad"]), np.asarray(t["quejas"]), np.asarray(t["deuda"]),
        *[[p == x for p in plan] for x in PLANES], *[[e == x for e in estado] for x in ESTADOS],
    ]).astype(float)


def evaluar(alm: Almacen, verdad: pa.Table, cortes_entreno: list[int], cortes_prueba: list[int]) -> dict:
    ej_e, ej_p = ejemplos(verdad, cortes_entreno), ejemplos(verdad, cortes_prueba)
    prod = variables(alm, ej_p, "bitemporal")
    y_e, y_p = np.asarray(ej_e["etiqueta"]), np.asarray(ej_p["etiqueta"])
    r = {"ejemplos_entreno": len(y_e), "ejemplos_prueba": len(y_p), "tasa_de_baja_prueba": round(float(y_p.mean()), 4),
         "estrategias": {}}
    for est in ESTRATEGIAS:
        tr, te = variables(alm, ej_e, est), variables(alm, ej_p, est)
        m = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, random_state=0).fit(matriz(tr), y_e)
        p_off, p_prod = m.predict_proba(matriz(te))[:, 1], m.predict_proba(matriz(prod))[:, 1]
        top = max(1, len(y_p) // 20)
        visto = te["estado"].to_pylist()
        r["estrategias"][est] = {
            "auc_fuera_de_linea": round(float(roc_auc_score(y_p, p_off)), 4),
            "auc_en_produccion": round(float(roc_auc_score(y_p, p_prod)), 4),
            "precision_top5_fuera_de_linea": round(float(y_p[np.argsort(-p_off)[:top]].mean()), 4),
            "precision_top5_en_produccion": round(float(y_p[np.argsort(-p_prod)[:top]].mean()), 4),
            "ejemplos_que_ven_moroso_o_baja": round(sum(e in ("moroso", "baja") for e in visto) / len(visto), 4),
        }
    return r
