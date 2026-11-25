🇪🇸 **Español** · 🇺🇸 [English](README.md)

# Captura de cambios (CDC) de las ediciones de Wikipedia en vivo · replicación lógica de PostgreSQL → Delta Lake

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/cdc-wikipedia-delta.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/cdc-wikipedia-delta.yml)

Las ediciones de todos los proyectos de Wikimedia se escriben en PostgreSQL según ocurren, y un **consumidor CDC escrito
desde cero** (protocolo `pgoutput`, sin Kafka ni Debezium) lleva cada alta, cambio, borrado y cambio de clave a **Delta
Lake**: una bitácora **bronce** que solo crece y una tabla **plata** igual a la de PostgreSQL. Durante una hora de captura
en vivo se mataron a propósito los procesos y la base, y el resultado se comparó con PostgreSQL fila por fila.

| | |
|---|---|
| **Datos** | 86.287 eventos en vivo en 60 minutos (25 nov 2026), 221 proyectos, [EventStreams de Wikimedia](https://wikitech.wikimedia.org/wiki/Event_Platform/EventStreams) |
| **Replicado** | 167.793 cambios, incluidos 47 borrados y 82 cambios de clave primaria (páginas renombradas) |
| **Resultado** | **0 filas distintas** de PostgreSQL y **0 cambios duplicados**; los conteos coinciden con un testigo independiente (disparadores de la base) en cada operación |
| **Fallos** | 9 provocados (4 muertes del consumidor, 2 muertes en puntos exactos de una escritura, 1 caída de PostgreSQL, 1 muerte de la fuente y una pausa de 216 s) + 1 columna nueva en caliente. Se descartaron 916 cambios reenviados |
| **Latencia, de commit a plata** | En marcha normal: p50 2,56 s y p95 4,64 s. Toda la captura, con las caídas: p50 2,66 s y p95 59,42 s |
| **Pruebas** | 38 (31 unitarias + 7 contra un PostgreSQL real con procesos que se matan). [8 de 8 roturas a propósito](reports/mutaciones.json) son detectadas |
| **Alcance** | Un portátil (Ryzen 9 9955HX, 31 GB) y su sistema de archivos. No es un sistema en producción |

![WAL sin confirmar y latencia, con cada fallo marcado](reports/img/captura.es.png)

El tablero interactivo está en `reports/tablero.html`: descárgalo y ábrelo en el navegador (español e inglés).

## Arquitectura

```mermaid
flowchart LR
  W[Wikimedia EventStreams] -->|SSE| F[fuente.py]
  F -->|una transacción por evento| P[(PostgreSQL)]
  P -->|"ranura lógica (pgoutput)"| C[consumidor.py]
  C -->|datos + posición en un commit| B[(Delta bronce: bitácora)]
  B -->|MERGE| S[(Delta plata: estado actual)]
  C -.->|confirma solo después| P
  P -.->|disparadores: testigo| V{verificar.py}
  B --> V
  S --> V
```

| Archivo | Qué hace |
|---|---|
| [`fuente.py`](src/cdc/fuente.py) | Lee el flujo en vivo y lo aplica en PostgreSQL; se reanuda con `Last-Event-ID` |
| [`pgoutput.py`](src/cdc/pgoutput.py) | Decodificador binario del protocolo de replicación |
| [`consumidor.py`](src/cdc/consumidor.py) | Copia inicial, lectura de la ranura, lotes y confirmación |
| [`destino.py`](src/cdc/destino.py) | Escritura idempotente en bronce y plata |
| [`verificar.py`](src/cdc/verificar.py) | Compara el lago con PostgreSQL y con el testigo |
| [`experimento.py`](scripts/experimento.py) | Crea un PostgreSQL desechable, lanza todo, lo rompe y verifica |
| [`mutaciones.py`](scripts/mutaciones.py) | Rompe cada garantía y comprueba que alguna prueba lo nota |

## Cómo se logra «exactamente una vez»

1. Solo se leen transacciones completas de la ranura.
2. Los datos y su posición del WAL se escriben **en el mismo commit atómico de Delta** (acción `txn`).
3. A PostgreSQL se le confirma solo después de escribir bronce y plata.

Si el proceso muere antes del paso 3, PostgreSQL reenvía y Delta descarta por posición. Si muere entre bronce y plata, al
arrancar se aplica a plata lo que falta. La copia inicial usa la instantánea **que exporta la propia ranura**: no hay hueco
ni solape con el flujo. Decisión completa: [ADR-0001](docs/adr/0001-exactamente-una-vez-sin-kafka.md).

| Caso difícil | Cómo se trata |
|---|---|
| Renombrar una página (cambia la clave primaria) | Se registra como borrado de la clave vieja + alta de la nueva, en orden |
| Varias operaciones sobre la misma fila en una transacción | Orden total: posición de la transacción y secuencia dentro de ella |
| Borrar y volver a crear | Plata se queda con lo último; bronce conserva la historia |
| Columna nueva en caliente | PostgreSQL reenvía la forma de la tabla y Delta la añade sin parar |
| Copia inicial a medias | Sin su marca de fin se descarta y se rehace |
| `TRUNCATE`, tipo desconocido, TOAST sin valor | El consumidor se detiene: mejor parar que replicar mal |

## Cómo se verificó

- **Contra PostgreSQL:** `EXCEPT ALL` en los dos sentidos, sobre todas las columnas: plata frente a la tabla, y la tabla
  reconstruida solo con la bitácora.
- **Contra un testigo que no usa el CDC:** disparadores que cuentan cada operación dentro de la propia transacción.
- **Contra las propias pruebas:** ocho roturas deliberadas del código, con un grupo de control sin cambios
  ([resultado](reports/mutaciones.json)). Además, una prueba altera el lago y exige que el verificador lo note.

Evidencia: [verificación](reports/verificacion.json) · [mediciones](reports/mediciones.json) ·
[incidentes](reports/incidentes.json) · [registro del consumidor](reports/consumidor.log) ·
[registro de la fuente](reports/fuente.log).

## Límites

- **La latencia crece con la tabla:** p50 de 1,88 s en los primeros 10 minutos a 3,55 s en los últimos 10, porque cada
  `MERGE` reescribe el único archivo de plata. Lo siguiente sería particionar, usar vectores de borrado o lotes más largos.
- **Disco:** 2,3 GB para 73.382 filas vigentes, porque se guardaron todas las versiones (sin `VACUUM`).
- La garantía empieza **en PostgreSQL**. De Wikimedia a PostgreSQL se reanuda con `Last-Event-ID` y se descarta lo repetido,
  pero no se auditó que no falte nada frente a Wikimedia. El flujo también se cortó solo 5 veces.
- «Marcha normal» excluye los cambios confirmados desde 30 s antes hasta 60 s después de cada fallo o arranque.
- La latencia cubre 83.208 de los 83.450 cambios de `pagina`: los otros 242 son de lotes cuyo proceso murió antes de anotar.
- La tabla `pagina` contiene solo páginas editadas durante la captura; no es una copia de Wikipedia.
- No se guarda quién edita ni los comentarios. El título de una página de usuario puede contener su nombre, así que el lago
  no se publica: solo totales.
- Captura única, un portátil, PostgreSQL 18. Cada repetición dará otras cifras.

## Cómo reproducir

```bash
pip install -r requirements-dev.txt
pytest                                       # 31 pruebas; las de integración piden PostgreSQL
python scripts/experimento.py --pg-bin /usr/lib/postgresql/18/bin --minutos 10
python scripts/informe.py
```

Detalle, Windows y solución de problemas: [guía paso a paso](docs/GUIA_PASO_A_PASO.md).

## Datos y licencia

Flujo público `recentchange` de Wikimedia, sin clave. Código bajo licencia [MIT](LICENSE).
