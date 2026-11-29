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
TEXTOS = {
    "es": {"t1": "Transferencias confirmadas por segundo", "t2": "Commits rechazados por conflicto",
           "x": "Escritores concurrentes", "part": "8 particiones", "unico": "Un solo archivo"},
    "en": {"t1": "Committed transfers per second", "t2": "Commits rejected by a conflict",
           "x": "Concurrent writers", "part": "8 partitions", "unico": "Single file"},
}


def leer(nombre: str):
    return json.loads((REP / nombre).read_text(encoding="utf-8"))


def figura(barrido: list[dict], idioma: str) -> None:
    t = TEXTOS[idioma]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9.5, "text.color": TINTA,
                         "axes.labelcolor": TINTA2, "xtick.color": TINTA2, "ytick.color": TINTA2})
    fig, ejes = plt.subplots(1, 2, figsize=(10, 3.9), facecolor=FONDO, gridspec_kw={"wspace": 0.28})
    for clave, titulo, ax, fmt in (("confirmadas_por_segundo", t["t1"], ejes[0], "{:.0f}"),
                                   ("tasa_de_rechazo", t["t2"], ejes[1], "{:.0%}")):
        for part, color, nombre in ((True, AZUL, t["part"]), (False, NARANJA, t["unico"])):
            pts = sorted((r["escritores"], r[clave]) for r in barrido if r["particionado"] == part)
            xs, ys = zip(*pts, strict=True)
            ax.plot(xs, ys, color=color, lw=2, marker="o", ms=5, mec=FONDO, mew=1.5, label=nombre)
            ax.annotate(fmt.format(ys[-1]), (xs[-1], ys[-1]), xytext=(6, 0), textcoords="offset points",
                        va="center", fontsize=8.5, color=TINTA)
        ax.set_title(titulo, loc="left", fontsize=10.5, fontweight="bold")
        ax.set_xscale("log", base=2)
        ax.set_xticks(sorted({r["escritores"] for r in barrido}))
        ax.get_xaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
        ax.set_xlabel(t["x"])
        ax.set_ylim(0, None)
        ax.set_facecolor(FONDO)
        ax.grid(axis="y", color=REJILLA, lw=0.7)
        ax.set_axisbelow(True)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color(REJILLA)
        ax.tick_params(length=0)
    ejes[1].yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ejes[0].legend(frameon=False, loc="upper left", fontsize=9)
    fig.savefig(REP / f"img/contencion.{idioma}.png", dpi=150, bbox_inches="tight", facecolor=FONDO)
    plt.close(fig)


def main() -> None:
    (REP / "img").mkdir(exist_ok=True)
    datos = {n: leer(f"{n}.json") for n in ("campanas", "contencion", "sesgo", "entorno")}
    for c in datos["campanas"].values():                      # el tablero no necesita la configuración completa
        c["config"] = {k: c["config"][k] for k in ("modo", "escritores", "agregadores", "sin_particiones",
                                                   "matar_cada", "segundos", "reintentos")}
    for idioma in TEXTOS:
        figura(datos["contencion"], idioma)
    js = json.dumps(datos, ensure_ascii=False).replace("</", "<\\/")
    html = (RAIZ / "scripts/tablero.plantilla.html").read_text(encoding="utf-8").replace("/*DATOS*/null", js)
    (REP / "tablero.html").write_text(html, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
