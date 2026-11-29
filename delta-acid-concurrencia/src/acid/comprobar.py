"""Verificador: reconstruye cada versión de la tabla y la compara con la historia de operaciones.

Para el banco, cada versión debe ser exactamente la anterior más la transferencia que dice su commit (orden serial de
Delta). Así se detecta una actualización perdida aunque el total cuadre. Además:
    - una operación confirmada (ok) tiene que estar aplicada una vez; una fallida, ninguna; una incierta, como mucho una
    - la compactación no puede cambiar datos
    - cada lectura tiene que coincidir con la versión que dice haber leído

    python -m acid.comprobar --datos data/campana
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

import pyarrow.parquet as pq
from deltalake import DeltaTable

from acid.cargas import saldos

MAX_ANOMALIAS = 25
MUESTRA = 60          # versiones que además se leen con delta-rs para contrastar los dos lectores


def leer_historial(rutas: list[Path]) -> tuple[dict[str, dict], list[dict]]:
    ops: dict[str, dict] = {}
    otros: list[dict] = []
    for ruta in rutas:
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            if not linea.strip():
                continue
            try:
                e = json.loads(linea)
            except json.JSONDecodeError:            # última línea a medio escribir de un proceso muerto
                continue
            if e["tipo"] == "invocar":
                if e["op"] in ops:                     # el arnés nunca debe repetir un id
                    raise ValueError(f"identificador de operación repetido: {e['op']}")
                ops[e["op"]] = {**e, "res": "incierto", "t_fin": None}
            elif e["tipo"] in ("ok", "fallo", "incierto"):
                ops[e["op"]].update({k: v for k, v in e.items() if k not in ("t", "proc", "op")},
                                    res=e["tipo"], t_fin=e["t"])
            else:
                otros.append(e)
    return ops, otros


def leer_log(tabla: Path) -> list[dict]:
    """commitInfo y archivos añadidos o quitados en cada versión, leídos directamente del registro de transacciones."""
    versiones = []
    for f in sorted((tabla / "_delta_log").glob("*.json")):
        info, agregados, quitados = {}, [], []
        for linea in f.read_text(encoding="utf-8").splitlines():
            acc = json.loads(linea)
            if "commitInfo" in acc:
                info = acc["commitInfo"]
            elif "add" in acc:
                if acc["add"].get("deletionVector"):
                    raise NotImplementedError("vectores de borrado: el verificador no los reconstruye")
                agregados.append((unquote(acc["add"]["path"]), acc["add"].get("partitionValues") or {}))
            elif "remove" in acc:
                quitados.append(unquote(acc["remove"]["path"]))
        assert int(f.stem) == len(versiones), f"falta la versión {len(versiones)}"
        m = info.get("operationMetrics") or {}
        versiones.append({"v": int(f.stem), "operacion": info.get("operation"), "op": info.get("op"),
                          "v_leida": info.get("readVersion"), "reintentos": m.get("num_retries", 0),
                          "agregados": agregados, "quitados": quitados})
    return versiones


def reconstruir(tabla: Path, versiones: list[dict], anomalia) -> list[dict[int, int]]:
    """Estado de cada versión aplicando el registro a mano (archivos que entran y salen), sin el lector de delta-rs."""
    activos: dict[str, list[tuple[int, int]]] = {}
    estados = []
    for c in versiones:
        for p in c["quitados"]:
            if activos.pop(p, None) is None:
                anomalia("quita_archivo_inexistente", v=c["v"], archivo=p)
        for p, particion in c["agregados"]:
            t = pq.read_table(tabla / p)
            cuentas = (t["cuenta"].to_pylist() if "cuenta" in t.column_names
                       else [int(particion["cuenta"])] * t.num_rows)
            activos[p] = list(zip(cuentas, t["saldo"].to_pylist(), strict=True))
        estado: dict[int, int] = {}
        for filas in activos.values():
            for cuenta, saldo in filas:
                if cuenta in estado:
                    anomalia("cuenta_repetida", v=c["v"], cuenta=cuenta)
                estado[cuenta] = saldo
        estados.append(estado)
    return estados


def huerfanos(tabla: Path, versiones: list[dict]) -> dict:
    """Archivos de datos que ninguna versión llegó a referenciar: basura de commits que no terminaron."""
    referidos = {p for v in versiones for p, _ in v["agregados"]}
    en_disco = [p for p in tabla.rglob("*.parquet") if "_delta_log" not in p.parts]
    sueltos = [p for p in en_disco if p.relative_to(tabla).as_posix() not in referidos]
    return {"archivos": len(sueltos), "bytes": sum(p.stat().st_size for p in sueltos)}


def resumen_ops(ops: dict[str, dict], f: str) -> dict:
    sel = [o for o in ops.values() if o["f"] == f]
    res = Counter(o["res"] for o in sel)
    dur = sorted(o["t_fin"] - o["t"] for o in sel if o["res"] == "ok")
    lat = {"p50": round(statistics.median(dur), 3), "p95": round(dur[int(0.95 * (len(dur) - 1))], 3),
           "max": round(dur[-1], 3)} if dur else None
    inciertos = Counter(o.get("error", "proceso terminado sin respuesta").split(":")[0] for o in sel
                        if o["res"] == "incierto")
    return {"operaciones": len(sel), "ok": res["ok"], "fallo": res["fallo"], "incierto": res["incierto"],
            "causas_inciertas": dict(inciertos),
            "tasa_de_rechazo": round(res["fallo"] / max(1, res["ok"] + res["fallo"]), 4),
            "latencia_ok_s": lat}


def comprobar_banco(tabla: Path, historiales: list[Path]) -> dict:
    ops, otros = leer_historial(historiales)
    versiones = leer_log(tabla)
    anomalias: list[dict] = []
    tipos: Counter = Counter()

    def anomalia(tipo: str, **d) -> None:
        tipos[tipo] += 1
        if len(anomalias) < MAX_ANOMALIAS:
            anomalias.append({"tipo": tipo, **d})

    estados = reconstruir(tabla, versiones, anomalia)
    # Segundo lector: delta-rs con viaje en el tiempo, en una muestra de versiones y en la última.
    muestra = sorted({*range(0, len(versiones), max(1, len(versiones) // MUESTRA)), len(versiones) - 1})
    for v in muestra:
        dt = DeltaTable(tabla)
        dt.load_as_version(v)
        if saldos(dt) != estados[v]:
            anomalia("lectores_discrepan", v=v)
    total = sum(estados[0].values())
    aplicadas: Counter = Counter()
    for c in versiones[1:]:
        v, op, antes, ahora = c["v"], c["op"], estados[c["v"] - 1], estados[c["v"]]
        if sum(ahora.values()) != sum(antes.values()):        # solo el commit que lo altera, no los siguientes
            anomalia("total_alterado", v=v, op=op, diferencia=sum(ahora.values()) - sum(antes.values()))
        o = ops.get(op)
        if c["operacion"] == "OPTIMIZE":
            if ahora != antes:
                anomalia("compactacion_cambio_datos", v=v)
            continue
        if o is None or o["f"] != "transferir":
            anomalia("commit_sin_operacion", v=v, op=op)
            continue
        aplicadas[op] += 1
        esperado = dict(antes)
        esperado[o["a"]] -= o["x"]
        esperado[o["b"]] += o["x"]
        if ahora != esperado:
            anomalia("actualizacion_perdida", v=v, op=op, cuentas=[o["a"], o["b"]],
                     esperado=[esperado[o["a"]], esperado[o["b"]]], visto=[ahora[o["a"]], ahora[o["b"]]])
    for op, o in ops.items():
        if o["f"] != "transferir":
            continue
        n = aplicadas[op]
        if n > 1:
            anomalia("aplicada_dos_veces", op=op, veces=n)
        if o["res"] == "ok" and n == 0:
            anomalia("confirmada_y_perdida", op=op)
        if o["res"] == "fallo" and n:
            anomalia("rechazada_pero_aplicada", op=op)
    lecturas = [e for e in otros if e["tipo"] == "lectura"]
    for e in lecturas:
        visto = {int(k): x for k, x in e["saldos"].items()}
        if e["v"] >= len(estados) or visto != estados[e["v"]]:
            anomalia("lectura_inconsistente", v=e["v"])
    errores_lectura = Counter(e["error"].split(":")[0] for e in otros if e["tipo"] == "lectura_error")
    reint = Counter(c["reintentos"] for c in versiones[1:] if c["operacion"] != "OPTIMIZE")
    return {
        "versiones": len(versiones) - 1,
        "total_inicial": total,
        "total_final": sum(estados[-1].values()),
        "transferencias": resumen_ops(ops, "transferir"),
        "compactaciones": {**resumen_ops(ops, "compactar"),
                           "commits": sum(c["operacion"] == "OPTIMIZE" for c in versiones)},
        "commits_con_reintento": sum(n for k, n in reint.items() if k),
        "reintentos_por_commit": {str(k): n for k, n in sorted(reint.items())},
        "versiones_contrastadas_con_delta_rs": len(muestra),
        "lecturas": {"comprobadas": len(lecturas), "errores": sum(errores_lectura.values()),
                     "causas_de_error": dict(errores_lectura)},
        "huerfanos": huerfanos(tabla, versiones),
        "anomalias_por_tipo": dict(tipos),
        "anomalias": anomalias,
        "correcto": not tipos,
    }


def comprobar_conjunto(tabla: Path, historiales: list[Path]) -> dict:
    ops, _ = leer_historial(historiales)
    versiones = leer_log(tabla)
    filas = Counter(DeltaTable(tabla).to_pyarrow_table(engine="datafusion")["op"].to_pylist())
    tipos: Counter = Counter()
    for op, o in ops.items():
        if o["f"] != "agregar":
            continue
        n = filas[op]
        tipos["duplicada"] += n > 1
        tipos["confirmada_y_perdida"] += o["res"] == "ok" and n == 0
        tipos["rechazada_pero_aplicada"] += o["res"] == "fallo" and n > 0
    tipos["fila_sin_operacion"] = sum(1 for op in filas if op not in ops)
    tipos["commit_repetido"] = sum(n - 1 for n in Counter(c["op"] for c in versiones).values() if n > 1)
    compactaciones = sum(c["operacion"] == "OPTIMIZE" for c in versiones)
    tipos = Counter({k: v for k, v in tipos.items() if v})
    inc = [o for o in ops.values() if o["res"] == "incierto"]
    return {"versiones": len(versiones) - 1, "agregados": resumen_ops(ops, "agregar"),
            "compactaciones": {**resumen_ops(ops, "compactar"), "commits": compactaciones},
            "inciertos_que_si_quedaron": sum(filas[o["op"]] for o in inc),
            "huerfanos": huerfanos(tabla, versiones), "anomalias_por_tipo": dict(tipos), "correcto": not tipos}


def main() -> None:
    p = argparse.ArgumentParser(description="Verifica una campaña")
    p.add_argument("--datos", type=Path, required=True)
    a = p.parse_args()
    r = {"banco": comprobar_banco(a.datos / "banco", sorted(a.datos.glob("h_banco*.jsonl"))),
         "conjunto": comprobar_conjunto(a.datos / "conjunto", sorted(a.datos.glob("h_conjunto*.jsonl")))}
    print(json.dumps(r, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
