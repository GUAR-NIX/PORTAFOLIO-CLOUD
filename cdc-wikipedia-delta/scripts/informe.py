"""Convierte una captura (data/) en los resultados versionados (reports/): JSON, figuras y tablero HTML autónomo.

    python scripts/informe.py
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import matplotlib
from deltalake import DeltaTable

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
from cdc.destino import leer  # noqa: E402

AZUL, TINTA, TINTA2, REJILLA, FONDO = "#2a78d6", "#0b0b0b", "#52514e", "#e1e0d9", "#fcfcfb"
NOMBRES = {
    "matar_consumidor": ("Consumidor muerto", "Consumer killed"),
    "fallo_tras_bronce": ("Muerte tras escribir bronce", "Crash after bronze write"),
    "fallo_tras_plata": ("Muerte tras plata, sin confirmar", "Crash after silver, before ack"),
    "matar_fuente": ("Fuente muerta", "Source killed"),
    "columna_nueva": ("Columna nueva", "New column"),
    "caida_postgres": ("PostgreSQL caído", "PostgreSQL crash"),
    "pausa_consumidor": ("Pausa del consumidor", "Consumer paused"),
    "salida_inesperada": ("Salida inesperada", "Unexpected exit"),
}
VENTANA_ANTES, VENTANA_DESPUES = 30, 60


def lineas(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def ventanas(inc: list[dict]) -> list[tuple[datetime, datetime]]:
    """Periodos afectados por un fallo: se excluyen al medir la latencia en marcha normal (no del total)."""
    r, antes, despues = [], timedelta(seconds=VENTANA_ANTES), timedelta(seconds=VENTANA_DESPUES)
    fin_de = {"caida_postgres": "postgres_arriba", "pausa_consumidor": "fin_pausa"}
    for i, e in enumerate(inc):
        if e["evento"] in ("consumidor_conectado", *NOMBRES) and e["evento"] != "matar_fuente":
            h = datetime.fromisoformat(e["hora"])
            fin = next((datetime.fromisoformat(x["hora"]) for x in inc[i:] if x["evento"] == fin_de.get(e["evento"])),
                       h)
            r.append((h - antes, fin + despues))
    return r


def medir(datos: Path) -> dict:
    inc = json.loads((datos / "incidentes.json").read_text(encoding="utf-8"))
    ver = json.loads((datos / "verificacion.json").read_text(encoding="utf-8"))
    t0 = datetime.fromisoformat(inc[0]["hora"])
    con = duckdb.connect()
    con.execute("set timezone = 'UTC'").fetchall()
    con.register("b", leer(DeltaTable(datos / "lago/bronce/pagina")))
    con.register("pr", leer(DeltaTable(datos / "lago/plata/proyecto")))
    con.execute("create temp table m as select * from read_json_auto(?)", [str(datos / "metricas.jsonl")]).fetchall()
    con.execute("create temp table v (a timestamptz, z timestamptz)").fetchall()
    con.executemany("insert into v values (?, ?)", ventanas(inc))
    con.execute("""create temp table l as
        select b._commit_ts as c, m.listo::timestamptz as listo, b._lote as lote,
               date_diff('millisecond', b._commit_ts, m.listo::timestamptz) / 1000.0 as s,
               not exists (select 1 from v where b._commit_ts between v.a and v.z) as normal
        from b join m on m.lote = b._lote""").fetchall()
    pct = ("count(*), round(quantile_cont(s, 0.5), 2), round(quantile_cont(s, 0.95), 2), "
           "round(quantile_cont(s, 0.99), 2), round(max(s), 2)")
    campos = ("cambios", "p50", "p95", "p99", "max")
    lat = {n: dict(zip(campos, con.execute(f"select {pct} from l {w}").fetchall()[0], strict=True))
           for n, w in (("toda_la_captura", ""), ("marcha_normal", "where normal"))}
    lotes = con.execute("select listo, max(s), count(*) from l group by lote, listo order by listo").fetchall()
    dur = con.execute("select round(median(segundos), 2), round(quantile_cont(segundos, 0.95), 2), "
                      "count(*), count(distinct pid), sum(recibidos), max(recibidos) from m").fetchall()[0]
    proy = con.execute("select wiki, ediciones, paginas_nuevas, borrados, renombres from pr "
                       "order by ediciones desc limit 10").fetchall()
    tot = con.execute("select count(*), sum(ediciones), sum(paginas_nuevas), sum(borrados), sum(renombres) "
                      "from pr").fetchall()[0]
    ops = dict(con.execute("select _op, count(*) from b group by 1 order by 1").fetchall())
    tramos = con.execute("select floor(date_diff('second', ?::timestamptz, c) / 600)::int as x, count(*), "
                         "round(quantile_cont(s, 0.5), 2) from l where normal group by 1 order by 1",
                         [inc[0]["hora"]]).fetchall()
    disco = sum(x.stat().st_size for x in (datos / "lago").rglob("*") if x.is_file())
    return {
        "verificacion": ver,
        "incidentes": inc,
        "muestras": lineas(datos / "muestras.jsonl"),
        "latencia_s": lat,
        "lotes": {"n": dur[2], "procesos": dur[3], "segundos_p50": dur[0], "segundos_p95": dur[1],
                  "cambios_recibidos": int(dur[4]), "lote_mas_grande": dur[5]},
        "serie_lotes": [[round((h - t0).total_seconds(), 1), round(s, 2), n] for h, s, n in lotes],
        "proyectos": [dict(zip(("wiki", "ediciones", "nuevas", "borrados", "renombres"), p, strict=True))
                      for p in proy],
        "totales": dict(zip(("proyectos", "ediciones", "nuevas", "borrados", "renombres"), map(int, tot),
                            strict=True)),
        "filas_de_bitacora_pagina": ops,
        "p50_normal_por_10_min": [{"desde_min": x * 10, "cambios": n, "p50": v} for x, n, v in tramos],
        "lago_en_disco_mb_sin_vacuum": round(disco / 1e6, 1),
        "archivos_vigentes": {c: len(DeltaTable(datos / f"lago/{c}/pagina").file_uris()) for c in ("bronce", "plata")},
        "sistema": {"cpu_logicas": __import__("os").cpu_count(), "plataforma": sys.platform},
        "nota_latencia": f"marcha_normal excluye los cambios confirmados entre {VENTANA_ANTES} s antes y "
                         f"{VENTANA_DESPUES} s después de cada fallo o arranque del consumidor",
    }


def figura(r: dict, salida: Path, en: bool) -> None:
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": REJILLA,
                         "text.color": TINTA, "axes.labelcolor": TINTA2, "xtick.color": TINTA2,
                         "ytick.color": TINTA2})
    fig, (a, b) = plt.subplots(2, 1, figsize=(10, 6.4), sharex=True, facecolor=FONDO,
                               gridspec_kw={"height_ratios": [1.25, 1], "hspace": 0.2})
    xs = [m["t"] / 60 for m in r["muestras"]]
    ys = [m["retraso_bytes"] / 1e6 if "retraso_bytes" in m else float("nan") for m in r["muestras"]]
    a.plot(xs, ys, color=AZUL, lw=1.8)
    a.fill_between(xs, ys, color=AZUL, alpha=0.12, lw=0)
    b.scatter([x[0] / 60 for x in r["serie_lotes"]], [x[1] for x in r["serie_lotes"]], s=9, color=AZUL, lw=0)
    b.set_yscale("log")
    tope = max(y for y in ys if y == y)
    a.set_ylim(0, tope * 1.95)
    a.set_yticks([v for v in a.get_yticks() if v <= tope * 1.05])
    fallos = [e for e in r["incidentes"] if e["evento"] in NOMBRES]
    for i, e in enumerate(fallos):
        x = e["t"] / 60
        for eje in (a, b):
            eje.axvline(x, color=TINTA2, lw=0.8, ls=(0, (2, 3)), alpha=0.7)
        a.text(x, tope * (1.87 - 0.15 * (i % 5)), " " + NOMBRES[e["evento"]][int(en)], fontsize=7.5, color=TINTA2,
               va="center", bbox={"facecolor": FONDO, "edgecolor": "none", "pad": 0.6})
    a.set_title("WAL not yet confirmed to Delta (MB)" if en else "WAL sin confirmar en Delta (MB)", loc="left",
                fontsize=10, fontweight="bold")
    b.set_title("Worst commit-to-silver latency of each batch (s, log scale)" if en
                else "Peor latencia de cada lote, de commit a plata (s, escala log)", loc="left", fontsize=10,
                fontweight="bold")
    b.set_xlabel("Minutes since start" if en else "Minutos desde el inicio")
    for eje in (a, b):
        eje.set_facecolor(FONDO)
        eje.grid(axis="y", color=REJILLA, lw=0.7)
        eje.set_axisbelow(True)
        eje.spines[["top", "right", "left"]].set_visible(False)
        eje.tick_params(length=0)
    b.set_yticks([1, 3, 10, 30, 100, 300])
    b.set_ylim(1, max(x[1] for x in r["serie_lotes"]) * 1.4)
    b.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    b.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    b.set_xlim(0, max(xs) * 1.1)
    fig.savefig(salida, dpi=150, bbox_inches="tight", facecolor=FONDO)
    plt.close(fig)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--datos", type=Path, default=RAIZ / "data")
    a = p.parse_args()
    rep = RAIZ / "reports"
    (rep / "img").mkdir(parents=True, exist_ok=True)
    r = medir(a.datos)

    def guardar(nombre: str, obj) -> None:
        (rep / nombre).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    guardar("verificacion.json", r["verificacion"])
    guardar("incidentes.json", r["incidentes"])
    guardar("mediciones.json", {k: r[k] for k in ("latencia_s", "nota_latencia", "lotes", "totales", "proyectos",
                                                  "filas_de_bitacora_pagina", "p50_normal_por_10_min",
                                                  "lago_en_disco_mb_sin_vacuum", "archivos_vigentes", "sistema")})
    (rep / "muestras.jsonl").write_text("".join(json.dumps(m) + "\n" for m in r["muestras"]), encoding="utf-8",
                                        newline="\n")
    for x in ("fuente", "consumidor"):
        (rep / f"{x}.log").write_text((a.datos / f"{x}.log").read_text(encoding="utf-8"), encoding="utf-8",
                                      newline="\n")
    figura(r, rep / "img/captura.es.png", en=False)
    figura(r, rep / "img/captura.en.png", en=True)
    datos = json.dumps({**r, "nombres": NOMBRES}, ensure_ascii=False).replace("</", "<\\/")
    html = (RAIZ / "scripts/tablero.plantilla.html").read_text(encoding="utf-8").replace("/*DATOS*/null", datos)
    (rep / "tablero.html").write_text(html, encoding="utf-8", newline="\n")
    print(json.dumps({k: r[k] for k in ("latencia_s", "lotes", "totales")}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
