# ADR-0001. Exactamente una vez sin Kafka: la posición viaja en el commit de Delta

**Estado:** aceptada (25 de noviembre de 2026)

## Contexto

Hay que replicar dos tablas de PostgreSQL en un lago y sobrevivir a la muerte del proceso en cualquier punto. PostgreSQL
entrega **al menos una vez**: tras una caída reenvía todo lo que no se le confirmó.

## Opciones

| Opción | A favor | En contra |
|---|---|---|
| Debezium + Kafka + Spark | Es lo habitual con muchas tablas y varios consumidores | Tres servicios que operar para dos tablas y un destino |
| `wal2json` | JSON fácil de leer | Extensión que hay que instalar en el servidor; muchos servicios gestionados no dejan |
| `pgoutput` y un consumidor propio | Viene en PostgreSQL, es el protocolo de la replicación nativa, binario y con esquema | Hay que decodificarlo y probarlo a fondo |

Para el «una sola vez»: guardar la posición en un archivo aparte **no sirve**, porque entre escribir los datos y escribir
el archivo siempre cabe una caída.

## Decisión

1. Decodificar `pgoutput` (versión 1 del protocolo) en Python.
2. Guardar la posición del WAL **en el mismo commit de Delta que los datos** (acción `txn` del protocolo de Delta).
3. Confirmar a PostgreSQL solo después de escribir bronce y plata.
4. Bronce es una bitácora que solo crece; plata se obtiene con `MERGE` comparando posiciones, así que repetirlo no cambia
   nada. Si el proceso muere entre ambas, al arrancar se aplica a plata lo que bronce ya tiene.
5. La copia inicial usa la instantánea **exportada por la propia ranura**: no hay hueco ni solape entre copia y flujo.
6. Ante algo no contemplado (`TRUNCATE`, un tipo desconocido, una columna TOAST sin valor) el consumidor **se detiene**.

## Consecuencias

- Sin broker: un proceso y un sistema de archivos.
- Un solo consumidor por ranura. Para varios destinos independientes o reproceso desde el intermediario, Kafka sí compensa.
- Si el consumidor se detiene mucho tiempo, PostgreSQL acumula WAL en disco: en un servidor real hay que fijar
  `max_slot_wal_keep_size` y vigilar el retraso de la ranura.
- Cada tabla se confirma por separado: durante un instante `pagina` puede ir una transacción por delante de `proyecto`.
