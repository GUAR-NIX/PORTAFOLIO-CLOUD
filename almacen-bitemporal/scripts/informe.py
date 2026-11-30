"""Figuras (PNG) y tablero HTML autónomo a partir de reports/*.json.

    python scripts/informe.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
REP = RAIZ / "reports"
AZUL, NARANJA, TINTA, TINTA2, REJILLA, FONDO = "#2a78d6", "#eb6834", "#0b0b0b", "#52514e", "#e1e0d9", "#fcfcfb"
T = {
    "es": {"f1": "AUC: en pruebas y en producción", "off": "En pruebas", "prod": "En producción",
           "azar": "azar", "f2": "Segundos por actualización diaria", "inc": "Lote incremental (mediana)",
           "todo": "Reconstruir todo (mediana)", "x": "Clientes",
           "est": {"ingenua": "Unión ingenua", "solo_tiempo_valido": "Solo tiempo válido", "bitemporal": "Bitemporal"}},
    "en": {"f1": "AUC: offline and in production", "off": "Offline", "prod": "In production",
           "azar": "chance", "f2": "Seconds per daily update", "inc": "Incremental batch (median)",
           "todo": "Full rebuild (median)", "x": "Customers",
           "est": {"ingenua": "Naive join", "solo_tiempo_valido": "Valid time only", "bitemporal": "Bitemporal"}},
}


def estilo(ax) -> None:
    ax.set_facecolor(FONDO)
    ax.grid(axis="y", color=REJILLA, lw=0.7)
    ax.set_axisbelow(True)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(REJILLA)
    ax.tick_params(length=0)


def figura(fuga: dict, escala: list[dict], idioma: str) -> None:
    t = T[idioma]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9.5, "text.color": TINTA,
                         "axes.labelcolor": TINTA2, "xtick.color": TINTA2, "ytick.color": TINTA2})
    fig, (a, b) = plt.subplots(1, 2, figsize=(10.5, 4), facecolor=FONDO, gridspec_kw={"wspace": 0.3})
    est = fuga["modelos"]["estrategias"]
    xs = range(len(est))
    for i, (clave, color, nombre) in enumerate((("auc_fuera_de_linea", AZUL, t["off"]),
                                                ("auc_en_produccion", NARANJA, t["prod"]))):
        vals = [v[clave] for v in est.values()]
        barras = a.bar([x + (i - 0.5) * 0.36 for x in xs], vals, 0.34, color=color, label=nombre, edgecolor=FONDO,
                       linewidth=2)
        for r, v in zip(barras, vals, strict=True):
            a.annotate(f"{v:.2f}", (r.get_x() + r.get_width() / 2, v), xytext=(0, 3), textcoords="offset points",
                       ha="center", fontsize=8.5, color=TINTA)
    a.axhline(0.5, color=TINTA2, lw=0.9, ls=(0, (2, 3)))
    a.annotate(t["azar"], (-0.45, 0.5), xytext=(2, 3), textcoords="offset points", fontsize=8, color=TINTA2,
               ha="left")
    a.set_xticks(list(xs), [t["est"][k] for k in est])
    a.set_ylim(0, 1.08)
    a.set_title(t["f1"], loc="left", fontsize=10.5, fontweight="bold")
    a.legend(frameon=False, loc="upper right", fontsize=9)
    estilo(a)
    n = [e["clientes"] for e in escala]
    for clave, color, nombre in ((lambda e: e["segundos_por_lote"]["p50"], AZUL, t["inc"]),
                                 (lambda e: e["segundos_reconstruccion_completa"]["mediana"], NARANJA, t["todo"])):
        ys = [clave(e) for e in escala]
        b.plot(n, ys, color=color, lw=2, marker="o", ms=5, mec=FONDO, mew=1.5, label=nombre)
        b.annotate(f"{ys[-1]:.2f} s", (n[-1], ys[-1]), xytext=(6, 0), textcoords="offset points", va="center",
                   fontsize=8.5, color=TINTA)
    b.set_xscale("log")
    b.set_yscale("log")
    b.set_xticks(n, [f"{x:,}".replace(",", "." if idioma == "es" else ",") for x in n])
    b.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    b.set_yticks([0.1, 0.3, 1, 3, 10, 30])
    b.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    b.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    b.set_xlabel(t["x"])
    b.set_title(t["f2"], loc="left", fontsize=10.5, fontweight="bold")
    b.legend(frameon=False, loc="upper left", fontsize=9)
    estilo(b)
    fig.savefig(REP / f"img/resultados.{idioma}.png", dpi=150, bbox_inches="tight", facecolor=FONDO)
    plt.close(fig)


def main() -> None:
    (REP / "img").mkdir(exist_ok=True)
    datos = {n: json.loads((REP / f"{n}.json").read_text(encoding="utf-8"))
             for n in ("fuga", "escala", "mutaciones", "entorno")}
    for idioma in T:
        figura(datos["fuga"], datos["escala"], idioma)
    js = json.dumps(datos, ensure_ascii=False).replace("</", "<\\/")
    html = (RAIZ / "scripts/tablero.plantilla.html").read_text(encoding="utf-8").replace("/*DATOS*/null", js)
    (REP / "tablero.html").write_text(html, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
