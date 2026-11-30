"""Figuras PNG a partir de reports/resultados.json.

    python -m lab_lakehouse.figuras
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm  # noqa: E402

from lab_lakehouse import REPORTES  # noqa: E402

AZUL, NARANJA = "#2a78d6", "#eb6834"
TINTA, TINTA_2, REJILLA, FONDO = "#0b0b0b", "#52514e", "#e1e0d9", "#fcfcfb"
COLOR_MOTOR = {"duckdb": AZUL, "datafusion": NARANJA}
NOMBRE_MOTOR = {"duckdb": "DuckDB", "datafusion": "DataFusion"}
MB = 1024 * 1024


def _estilo() -> None:
    plt.rcParams.update({
        "figure.facecolor": FONDO, "axes.facecolor": FONDO, "savefig.facecolor": FONDO,
        "axes.edgecolor": REJILLA, "axes.labelcolor": TINTA_2, "xtick.color": TINTA_2, "ytick.color": TINTA_2,
        "text.color": TINTA, "axes.grid": True, "grid.color": REJILLA, "grid.linewidth": 0.8,
        "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
        "axes.titlesize": 12,
        "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False,
    })


def _guardar(fig: plt.Figure, destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destino, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return destino


def efectos(r: dict, destino: Path) -> Path:
    """Cociente del tiempo total (variante / base) por factor, con IC95 bootstrap, un color por motor."""
    nombres = list(dict.fromkeys(e["efecto"] for e in r["efectos"]))
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(nombres) + 1.4))
    alto = 0.36
    for i, motor in enumerate(("duckdb", "datafusion")):
        filas = {e["efecto"]: e for e in r["efectos"] if e["motor"] == motor}
        ys = [j + (i - 0.5) * alto for j in range(len(nombres)) if nombres[j] in filas]
        xs = [filas[n]["cociente_total"] for n in nombres if n in filas]
        lo = [filas[n]["cociente_total"] - filas[n]["cociente_ic95"][0] for n in nombres if n in filas]
        hi = [filas[n]["cociente_ic95"][1] - filas[n]["cociente_total"] for n in nombres if n in filas]
        ax.barh(ys, [x - 1 for x in xs], left=1, height=alto - 0.04, color=COLOR_MOTOR[motor],
                label=NOMBRE_MOTOR[motor], xerr=[lo, hi], error_kw={"ecolor": TINTA_2, "lw": 1, "capsize": 2})
    ax.axvline(1, color=TINTA_2, lw=1)
    ax.set_yticks(range(len(nombres)), nombres)
    ax.invert_yaxis()
    ax.set_xlabel("tiempo total / tiempo de la base  (< 1 = más rápido)")
    ax.grid(axis="y", visible=False)
    ax.set_title(f"Efecto de cada decisión de disposición física · TPC-H SF{r['sf']:g}, 22 consultas")
    ax.legend(loc="lower right")
    return _guardar(fig, destino)


def mapa_calor(r: dict, motor: str, destino: Path) -> Path:
    """log2 del cociente por consulta (filas: variantes; columnas: consultas). Azul = más rápido."""
    efs = [e for e in r["efectos"] if e["motor"] == motor]
    qs = r["consultas_comparadas"]
    datos = [[math.log2(e["por_consulta"][str(q)]["cociente"]) for q in qs] for e in efs]
    cmap = LinearSegmentedColormap.from_list("div", [AZUL, "#f1f0ea", NARANJA])
    fig, ax = plt.subplots(figsize=(11, 0.4 * len(efs) + 1.6))
    lim = max(1.0, max(abs(x) for fila in datos for x in fila))
    im = ax.imshow(datos, cmap=cmap, norm=TwoSlopeNorm(0, -lim, lim), aspect="auto")
    for i, e in enumerate(efs):
        for j, q in enumerate(qs):
            c = e["por_consulta"][str(q)]
            if c["claro"] and abs(math.log2(c["cociente"])) >= 0.25:
                ax.text(j, i, f"{c['cociente']:.2g}", ha="center", va="center", fontsize=7, color=TINTA)
    ax.set_xticks(range(len(qs)), [f"Q{q}" for q in qs])
    ax.set_yticks(range(len(efs)), [e["efecto"] for e in efs])
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    barra = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01)
    barra.set_label("log2(variante / base)")
    barra.outline.set_visible(False)
    ax.set_title(f"{NOMBRE_MOTOR[motor]}: cociente por consulta (número = diferencia ≥ 1,19x y sin solape min–máx)")
    return _guardar(fig, destino)


def motores(r: dict, destino: Path) -> Path:
    """Mediana por consulta en la referencia pq_base, los dos motores."""
    qs = r["consultas"]
    fig, ax = plt.subplots(figsize=(11, 4))
    ancho = 0.4
    for i, motor in enumerate(("duckdb", "datafusion")):
        c = r["combinaciones"].get(f"{motor}|pq_base|parquet|")
        if not c:
            continue
        ys = [c["consultas"][str(q)]["mediana_s"] for q in qs]
        ax.bar([j + (i - 0.5) * ancho for j in range(len(qs))], ys, width=ancho - 0.04, color=COLOR_MOTOR[motor],
               label=f"{NOMBRE_MOTOR[motor]} (total {c['total_s']:.1f} s)")
    ax.set_xticks(range(len(qs)), [f"Q{q}" for q in qs])
    ax.set_ylabel("mediana (s)")
    ax.grid(axis="x", visible=False)
    ax.set_title(f"Tiempo por consulta sobre pq_base · SF{r['sf']:g}, caché del SO caliente, mediana de "
                 f"{next(iter(r['combinaciones'].values()))['reps']} repeticiones")
    ax.legend()
    return _guardar(fig, destino)


def poda(r: dict, q: int, destino: Path) -> Path:
    """Bytes que el motor dice haber leído en una consulta, por variante (perfil)."""
    claves = [k for k in r["combinaciones"] if not k.endswith("|control")]
    etiquetas = list(dict.fromkeys(k.split("|", 1)[1].rstrip("|").replace("|", " · ") for k in claves))
    fig, ax = plt.subplots(figsize=(10, 4.4))
    ancho = 0.4
    for i, motor in enumerate(("duckdb", "datafusion")):
        ys = []
        for et in etiquetas:
            var, modo = et.split(" · ")
            c = r["combinaciones"].get(f"{motor}|{var}|{modo}|")
            ys.append((c["consultas"][str(q)]["perfil"].get("bytes_leidos") or 0) / MB if c else 0)
        ax.bar([j + (i - 0.5) * ancho for j in range(len(etiquetas))], ys, width=ancho - 0.04,
               color=COLOR_MOTOR[motor], label=NOMBRE_MOTOR[motor])
    ax.set_xticks(range(len(etiquetas)), etiquetas, rotation=35, ha="right")
    ax.set_ylabel("MB leídos según el motor")
    ax.grid(axis="x", visible=False)
    ax.set_title(f"Q{q}: bytes leídos por variante (poda de grupos de filas / archivos)")
    ax.legend()
    return _guardar(fig, destino)


def almacenamiento(r: dict, destino: Path) -> Path:
    nombres = list(r["almacenamiento"])
    mb = [r["almacenamiento"][n]["bytes_total"] / MB for n in nombres]
    fig, ax = plt.subplots(figsize=(10, 3.8))
    barras = ax.bar(nombres, mb, color=AZUL, width=0.6)
    for b, n in zip(barras, nombres, strict=True):
        a = r["almacenamiento"][n]
        texto = f"{a['archivos_total']} arch.\n{a['segundos_escritura']:.0f} s"
        ax.text(b.get_x() + b.get_width() / 2, b.get_height(), texto, ha="center", va="bottom", fontsize=8,
                color=TINTA_2)
    ax.set_ylabel("MB en disco (8 tablas)")
    ax.set_ylim(0, max(mb) * 1.25)
    ax.tick_params(axis="x", rotation=35)
    plt.setp(ax.get_xticklabels(), ha="right")
    ax.grid(axis="x", visible=False)
    ax.set_title(f"Tamaño en disco, nº de archivos y tiempo de escritura por variante · SF{r['sf']:g}")
    return _guardar(fig, destino)


def generar_todas(r: dict, carpeta: Path) -> list[Path]:
    _estilo()
    rutas = [efectos(r, carpeta / "efectos_tiempo_total.png"), motores(r, carpeta / "motores_por_consulta.png"),
             almacenamiento(r, carpeta / "almacenamiento.png")]
    for motor in ("duckdb", "datafusion"):
        rutas.append(mapa_calor(r, motor, carpeta / f"cociente_por_consulta_{motor}.png"))
    for q in (6, 14, 12):
        rutas.append(poda(r, q, carpeta / f"bytes_leidos_q{q:02d}.png"))
    return rutas


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--resultados", type=Path, default=REPORTES / "resultados.json")
    ap.add_argument("--carpeta", type=Path, default=REPORTES / "figures")
    args = ap.parse_args()
    r = json.loads(args.resultados.read_text(encoding="utf-8"))
    for p in generar_todas(r, args.carpeta):
        print(p)


if __name__ == "__main__":
    main()
