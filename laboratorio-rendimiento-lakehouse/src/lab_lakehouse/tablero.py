"""Tablero HTML autónomo (un solo archivo, sin red) a partir de reports/resultados.json y las figuras.

    python -m lab_lakehouse.tablero
"""

from __future__ import annotations

import argparse
import base64
import html
import json
from pathlib import Path

from lab_lakehouse import REPORTES

FIGURAS = [("efectos_tiempo_total.png", "Efecto de cada decisión en el tiempo total"),
           ("motores_por_consulta.png", "Tiempo por consulta en la referencia"),
           ("cociente_por_consulta_duckdb.png", "DuckDB: cociente por consulta"),
           ("cociente_por_consulta_datafusion.png", "DataFusion: cociente por consulta"),
           ("bytes_leidos_q06.png", "Q6: bytes leídos por variante"),
           ("bytes_leidos_q14.png", "Q14: bytes leídos por variante"),
           ("bytes_leidos_q12.png", "Q12: bytes leídos por variante"),
           ("almacenamiento.png", "Tamaño en disco y tiempo de escritura")]

CSS = """
:root{--fondo:#fcfcfb;--tarjeta:#ffffff;--tinta:#0b0b0b;--tinta2:#52514e;--rejilla:#e1e0d9;--azul:#2a78d6;--naranja:#eb6834}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--fondo:#121211;--tarjeta:#1c1c1a;--tinta:#f1f0ea;
--tinta2:#b5b3ab;--rejilla:#34332f;--azul:#3987e5;--naranja:#d95926}}
:root[data-theme=dark]{--fondo:#121211;--tarjeta:#1c1c1a;--tinta:#f1f0ea;--tinta2:#b5b3ab;--rejilla:#34332f;
--azul:#3987e5;--naranja:#d95926}
*{box-sizing:border-box}body{margin:0;background:var(--fondo);color:var(--tinta);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1180px;margin:0 auto;padding:24px 16px 64px}h1{font-size:1.6rem;margin:0 0 4px}
h2{font-size:1.15rem;margin:32px 0 8px}p.sub{color:var(--tinta2);margin:0 0 16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.tile{background:var(--tarjeta);border:1px solid var(--rejilla);border-radius:10px;padding:12px 14px}
.tile b{display:block;font-size:1.35rem}.tile span{color:var(--tinta2);font-size:.85rem}
.tabla{overflow-x:auto;background:var(--tarjeta);border:1px solid var(--rejilla);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:.85rem;font-variant-numeric:tabular-nums}
th,td{padding:6px 8px;border-bottom:1px solid var(--rejilla);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}th{color:var(--tinta2);font-weight:600;position:sticky;top:0;
background:var(--tarjeta)}
.barra{display:inline-block;height:8px;border-radius:0 4px 4px 0;vertical-align:middle;margin-left:6px}
.duckdb{background:var(--azul)}.datafusion{background:var(--naranja)}
.leyenda span{display:inline-flex;align-items:center;gap:6px;margin-right:16px;color:var(--tinta2)}
.leyenda i{width:12px;height:12px;border-radius:3px;display:inline-block}
figure{margin:0 0 16px;background:#fcfcfb;border:1px solid var(--rejilla);border-radius:10px;padding:8px}
figure img{width:100%;height:auto;display:block}figcaption{color:#52514e;font-size:.85rem;padding:4px}
select,button{font:inherit;padding:4px 8px;border-radius:6px;border:1px solid var(--rejilla);background:var(--tarjeta);
color:var(--tinta)}.controles{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}
.nota{color:var(--tinta2);font-size:.85rem}
"""

JS = """
const R = JSON.parse(document.getElementById('datos').textContent);
const sel = document.getElementById('combo');
const claves = Object.keys(R.combinaciones);
for (const k of claves) { const o = document.createElement('option'); o.value = k; o.textContent = k.replace(/\\|$/, '')
  .replaceAll('|', ' · '); sel.appendChild(o); }
sel.value = R.referencia;
const mb = b => (b / 1048576).toFixed(1);
function pintar() {
  const c = R.combinaciones[sel.value], ref = R.combinaciones[R.referencia];
  const max = Math.max(...R.consultas.map(q => c.consultas[q].mediana_s));
  let h = '<table><thead><tr><th>Consulta</th><th>Mediana (s)</th><th>Mín–máx (s)</th><th>vs referencia</th>' +
    '<th>MB pedidos al SO</th><th>MB según motor</th><th>Grupos de filas leídos / candidatos</th></tr></thead><tbody>';
  for (const q of R.consultas) {
    const x = c.consultas[q], r = ref.consultas[q], p = x.perfil || {};
    const ancho = Math.max(2, 120 * x.mediana_s / max);
    h += `<tr><td>Q${q}</td><td>${x.mediana_s.toFixed(3)}` +
      `<span class="barra ${c.motor}" style="width:${ancho}px"></span></td>` +
      `<td>${x.min_s.toFixed(3)}–${x.max_s.toFixed(3)}</td><td>${(x.mediana_s / r.mediana_s).toFixed(2)}x</td>` +
      `<td>${mb(x.bytes_so_mediana)}</td><td>${p.bytes_leidos != null ? mb(p.bytes_leidos) : '—'}</td>` +
      `<td>${p.grupos_candidatos != null ? p.grupos_leidos + ' / ' + p.grupos_candidatos : '—'}</td></tr>`;
  }
  h += `</tbody></table>`;
  document.getElementById('detalle').innerHTML = h;
  document.getElementById('resumen-combo').textContent = `Total ${c.total_s.toFixed(2)} s (IC95 ${c.total_ic95_s[0]
    .toFixed(2)}–${c.total_ic95_s[1].toFixed(2)}), ${c.reps} repeticiones, CPU ajena mediana ${(100 *
    c.carga_ajena_mediana).toFixed(0)} %, última repetición / primera ${c.tendencia_ultima_vs_primera.toFixed(2)}, ` +
    `motor ${c.motor} ${c.version_motor}.`;
}
sel.addEventListener('change', pintar); pintar();
document.getElementById('tema').addEventListener('click', () => { const d = document.documentElement;
  const oscuro = d.dataset.theme ? d.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  d.dataset.theme = oscuro ? 'light' : 'dark'; });
"""


def _fila_efecto(e: dict) -> str:
    lo, hi = e["cociente_ic95"]
    claras = sum(1 for c in e["por_consulta"].values() if c["claro"] and c["cociente"] < 1)
    peores = sum(1 for c in e["por_consulta"].values() if c["claro"] and c["cociente"] > 1)
    return (f"<tr><td>{html.escape(e['efecto'])}</td><td>{'DuckDB' if e['motor'] == 'duckdb' else 'DataFusion'}</td>"
            f"<td>{e['cociente_total']:.2f}x</td><td>{lo:.2f}–{hi:.2f}</td><td>{claras}</td><td>{peores}</td></tr>")


def construir(r: dict, figuras: Path) -> str:
    m = r["maquina"]
    ref = {mot: r["combinaciones"].get(f"{mot}|pq_base|parquet|") for mot in ("duckdb", "datafusion")}
    tiles = [(f"SF{r['sf']:g}", f"TPC-H · {r['almacenamiento'].get('pq_base', {}).get('bytes_total', 0) / 1024**3:.1f}"
              " GB en Parquet zstd"),
             (f"{len(r['combinaciones'])}", "combinaciones variante × motor × modo"),
             (f"{len(r['consultas_comparadas'])}/22", "consultas con suma de control idéntica en todas")]
    for mot, c in ref.items():
        if c:
            nombre = "DuckDB" if mot == "duckdb" else "DataFusion"
            tiles.append((f"{c['total_s']:.1f} s", f"consultas comparadas en pq_base con {nombre}"))
    deriva = "; ".join(f"{k}: {v['cociente_control']:.2f}x (IC95 {v['ic95'][0]:.2f}–{v['ic95'][1]:.2f})"
                       for k, v in r["deriva"].items())
    figs = []
    for archivo, titulo in FIGURAS:
        ruta = figuras / archivo
        if ruta.exists():
            b64 = base64.b64encode(ruta.read_bytes()).decode()
            figs.append(f'<figure><img alt="{html.escape(titulo)}" src="data:image/png;base64,{b64}">'
                        f"<figcaption>{html.escape(titulo)}</figcaption></figure>")
    datos = {k: r[k] for k in ("referencia", "consultas", "combinaciones")}
    for c in datos["combinaciones"].values():
        c.pop("total_por_rep_s", None)
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Laboratorio de rendimiento lakehouse</title>
<style>{CSS}</style></head><body><main>
<div class="controles" style="justify-content:space-between"><div>
<h1>Laboratorio de rendimiento de formatos de lakehouse</h1>
<p class="sub">TPC-H SF{r['sf']:g} generado con DuckDB · Parquet y Delta Lake · DuckDB y DataFusion ·
{html.escape(m['procesador'])}, {m['hilos']} hilos, {m['memoria_gb']} GB · caché del SO caliente</p></div>
<button id="tema" type="button">Tema</button></div>
<div class="tiles">{''.join(f'<div class="tile"><b>{v}</b><span>{html.escape(t)}</span></div>' for v, t in tiles)}</div>
<h2>Efectos (tiempo total = suma de medianas de las consultas comparadas)</h2>
<p class="nota">Cociente &lt; 1 = la variante es más rápida que su base. IC95 por bootstrap de las repeticiones.
«Mejoran / empeoran» = consultas cuya diferencia es clara (los rangos mín–máx no se solapan). Control de deriva
(pq_base medido al principio y al final): {html.escape(deriva)}.</p>
<div class="tabla"><table><thead><tr><th>Efecto</th><th>Motor</th><th>Cociente</th><th>IC95</th><th>Mejoran</th>
<th>Empeoran</th></tr></thead><tbody>{''.join(_fila_efecto(e) for e in r['efectos'])}</tbody></table></div>
<h2>Detalle por consulta</h2>
<div class="controles"><label for="combo">Combinación</label><select id="combo"></select></div>
<p class="nota leyenda"><span><i class="duckdb"></i>DuckDB</span><span><i class="datafusion"></i>DataFusion</span>
<span id="resumen-combo"></span></p>
<div class="tabla" id="detalle"></div>
<h2>Figuras</h2>{''.join(figs)}
<p class="nota">Generado por <code>python -m lab_lakehouse.tablero</code> a partir de reports/resultados.json.</p>
</main><script type="application/json" id="datos">{json.dumps(datos, ensure_ascii=False).replace('</', '<\\/')}</script>
<script>{JS}</script></body></html>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--resultados", type=Path, default=REPORTES / "resultados.json")
    ap.add_argument("--figuras", type=Path, default=REPORTES / "figures")
    ap.add_argument("--salida", type=Path, default=REPORTES / "tablero.html")
    args = ap.parse_args()
    r = json.loads(args.resultados.read_text(encoding="utf-8"))
    args.salida.write_text(construir(r, args.figuras), encoding="utf-8")
    print(args.salida)


if __name__ == "__main__":
    main()
