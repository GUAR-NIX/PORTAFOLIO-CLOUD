🇪🇸 **Español** · 🇺🇸 [English](README.md)

# Almacén bitemporal · incremental por construcción, demostrado con pruebas por propiedades y uniones point-in-time sin fuga

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/almacen-bitemporal.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/almacen-bitemporal.yml)

Los datos reales llegan tarde, desordenados, duplicados y con correcciones de cosas ya publicadas. Este proyecto guarda
**dos tiempos** por cada hecho (cuándo fue cierto y cuándo lo supo el almacén), demuestra que el proceso incremental da
**exactamente** la misma historia que reconstruir todo, en cualquier orden de llegada, y mide cuánto le cuesta a un
modelo de machine learning una unión descuidada.

| | |
|---|---|
| **Motor** | DuckDB. Bitácora de eventos que solo crece; cada lote recalcula solo las claves `(cliente, atributo)` que tocó |
| **Demostración** | 5 propiedades se cumplen en **2.000 historias al azar** (Hypothesis) frente a una referencia aparte en Python; se detectan **8 de 8** roturas a propósito del motor |
| **Mundo simulado** | 20.000 clientes y 420.664 eventos: 12.252 duplicados, 807 anulaciones, correcciones y escrituras retroactivas; llegan 1,0 días después de su validez en la mediana y 29,4 en el p95 |
| **Coherencia** | 412 lotes diarios: **0 diferencias** con la reconstrucción completa; 400 claves revisadas con la referencia en Python: 0 distintas |
| **Fuga de información** | El mismo modelo de bajas: unión ingenua con AUC **0,98 en pruebas y 0,50 en producción**; solo tiempo válido, 0,92 → 0,58; unión bitemporal, **0,65 → 0,65** |
| **Escala** | 200.000 clientes y 4,2 millones de eventos: un lote diario tarda **0,66 s** (p95 0,93 s) frente a **18,6 s** de reconstruir todo, con el mismo resultado |
| **Alcance** | Datos sintéticos hechos para contener estos problemas y un solo portátil. El tamaño de la caída del AUC depende de la simulación |

![AUC en pruebas y en producción, y coste por actualización diaria](reports/img/resultados.es.png)

El tablero interactivo está en `reports/tablero.html`: descárgalo y ábrelo en el navegador (español e inglés).

## La idea en un ejemplo

Un estado de cuenta mensual dice 100. Semanas después, cuando el cliente ya se fue, cobranzas lo corrige a 160 para el
mismo mes. A la pregunta «¿cuánto debía el 1 de marzo?», una tabla normal responde 160. Un almacén bitemporal responde
**160 según lo que sabemos hoy y 100 según lo que se sabía el 1 de marzo**. Un modelo entrenado con 160 aprendió del
futuro: en producción solo verá 100.

## Semántica

Un evento afirma (o anula) el valor de un atributo de un cliente desde un instante válido `vd` y llega al almacén en
`llegada`. Lo que se sabe en el instante de sistema `s`:

1. los eventos con `llegada <= s`; un id repetido cuenta una vez, con su primera llegada;
2. para cada `(cliente, atributo, vd)` manda el último en llegar (empate: id mayor);
3. si es una anulación, en `vd` no se afirma nada y vuelve a regir el valor anterior;
4. cada afirmación vale desde su `vd` hasta el `vd` de la siguiente.

La historia guarda cada tramo `(vd, vh, valor)` con el intervalo de sistema `[sd, sh)` en que se supo así. Consultar
«cómo era en `t` según lo que se sabía en `T`» es filtrar `vd <= t < vh and sd <= T < sh`.

La semántica está escrita dos veces: en Python, para que se lea como la definición
([`referencia.py`](src/bitemporal/referencia.py)), y en SQL con ventanas e «islas» (gaps and islands), para que sea
rápida ([`motor.py`](src/bitemporal/motor.py)). Decisión: [ADR-0001](docs/adr/0001-recalcular-claves-afectadas.md).

## Cómo se demuestra

| Propiedad (400 historias al azar cada una) | Qué asegura |
|---|---|
| Incremental, en cualquier orden y partición en lotes, = referencia en Python | La implementación SQL cumple la definición |
| Reconstruir desde cero = lo incremental | No hay estado oculto que dependa del orden |
| Repetir un lote no cambia nada | Reintentos y reprocesos son seguros |
| Lo que el almacén dice que se sabía en `s` = mirar solo lo llegado hasta `s` | El tiempo del sistema no miente |
| En cada instante bitemporal hay un solo valor | Los intervalos no se solapan |

Hypothesis genera historias pequeñas a propósito (3 clientes, 2 atributos, tiempos de 0 a 8) para forzar empates,
duplicados, anulaciones y desorden; si una falla, muestra la historia mínima que la rompe.

**¿Y si las pruebas no detectan nada porque están mal hechas?** [`mutaciones.py`](scripts/mutaciones.py) rompe el motor
de 8 maneras: duplicados mal contados, empates al revés, anulaciones ignoradas, tramos mal unidos, ver un evento antes de
que llegue y lotes que no borran o que recalculan con información parcial. Las 8 hacen fallar entre 2 y 4 propiedades;
sin cambios, ninguna falla ([resultado](reports/mutaciones.json)).

Además, una prueba compara las variables del almacén completo «según lo que se sabía en el corte» con las de un almacén
que **solo recibió lo llegado hasta el corte**: tienen que ser idénticas.

## El experimento de fuga

El mundo simulado esconde un riesgo por cliente que decide si se va. Las señales legítimas (quejas, deuda provisional)
son débiles. Las ilegítimas son las de siempre: correcciones de deuda que llegan después de la baja y una marca «moroso»
escrita con validez retroactiva de 20 días.

Ejemplos (cliente, fecha de corte) cada 14 días; etiqueta: baja en los 30 días siguientes. Entrenamiento con cortes de
los días 90 a 240 (169.592 ejemplos), prueba de los días 272 a 328 (60.602; 4,5 % de bajas). El modelo es el mismo
(gradient boosting) y solo cambia cómo se unen las variables. «En producción» significa evaluar con las variables tal
como se sabían en cada corte.

| Unión | AUC en pruebas | AUC en producción | Precisión del 5 % más riesgoso, en pruebas → en producción |
|---|---|---|---|
| Ingenua: el valor más reciente | 0,976 | **0,500** | 50,4 % → 5,0 % |
| Solo tiempo válido: el valor del corte, sabido hoy | 0,922 | 0,584 | 65,7 % → 9,1 % |
| **Bitemporal: lo que se sabía en el corte** | **0,652** | **0,652** | **13,7 % → 13,7 %** (3 veces la tasa base) |

La unión ingenua parece un modelo excelente y en producción es azar. La segunda es la más traicionera: usa la fecha
correcta y aun así filtra el futuro por las correcciones. Solo la bitemporal promete en pruebas lo que cumple después.

## Escala

Carga histórica de golpe y luego 30 lotes diarios en plena actividad (días 300 a 329), comparados con reconstruir todo.

| Clientes | Eventos | Lote diario p50 | p95 | Reconstruir todo | Diferencias |
|---|---|---|---|---|---|
| 10.000 | 208.440 | 0,16 s | 0,27 s | 1,28 s | 0 |
| 50.000 | 1.051.865 | 0,26 s | 0,56 s | 4,96 s | 0 |
| 200.000 | 4.201.495 | 0,66 s | 0,93 s | 18,55 s | 0 |

## Límites

- **Datos sintéticos.** El mundo está hecho para contener estos problemas; la caída exacta del AUC depende de él. La
  lección (validar con lo que se sabía) no.
- **Coste por clave cuadrático en sus eventos.** Con decenas de eventos por clave no importa; con miles (un contador
  diario durante años) habría que compactar la bitácora o recalcular por ventanas.
- **Un solo proceso y un portátil** (Ryzen 9 9955HX), con otra carga pesada usando la CPU en parte del tiempo: los
  tiempos sirven para comparar los dos caminos, no como capacidad.
- La población de cada corte (clientes vivos) sale de la verdad simulada, igual para las tres uniones.

## Cómo reproducir

```bash
pip install -r requirements-dev.txt
pytest                                   # ~6 min; HYPOTHESIS_PROFILE=ci para la versión corta
python scripts/experimentos.py           # ~5 min
python scripts/mutaciones.py             # ~10 min
python scripts/informe.py
```

Detalle y ejemplo de uso: [guía paso a paso](docs/GUIA_PASO_A_PASO.md). Evidencia: [fuga](reports/fuga.json) ·
[escala](reports/escala.json) · [roturas](reports/mutaciones.json) · [entorno](reports/entorno.json).

## Licencia

Código bajo licencia [MIT](LICENSE). Los datos son sintéticos.
