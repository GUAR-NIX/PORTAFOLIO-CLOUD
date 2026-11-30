# ADR-0001. Recalcular las claves afectadas desde la bitácora, no parchear la historia

**Estado:** aceptada (29 de noviembre de 2026)

## Contexto

Los eventos llegan tarde, desordenados, duplicados y con correcciones de cosas ya publicadas. Un mismo lote puede
volver a procesarse (reintentos, reprocesos) y los lotes pueden llegar en otro orden (varias fuentes, rellenos). La
historia bitemporal tiene que quedar **igual** pase lo que pase.

## Opciones

| Opción | A favor | En contra |
|---|---|---|
| Parchear: cerrar e insertar filas de la historia con cada evento | Lo más rápido por evento | El resultado depende del orden; un evento tardío obliga a reescribir el pasado a mano; difícil de probar |
| Reconstruir todo en cada lote | Simple y siempre correcto | El coste crece con todo el almacén, no con lo que cambió |
| **Bitácora de eventos crudos + recalcular solo las claves que tocó el lote** | Correcto por construcción, idempotente, independiente del orden; el coste crece con lo que cambió | Una clave con muchísimos eventos es cara de recalcular (coste cuadrático en sus eventos) |

## Decisión

1. Los eventos crudos se guardan tal como llegan, solo se añaden.
2. Cada lote borra y vuelve a calcular la historia de sus claves `(cliente, atributo)`, con **todos** los eventos de esas
   claves, dentro de una transacción.
3. La semántica se escribe dos veces: en Python, para que se lea como una definición (`referencia.py`), y en SQL, para
   que sea rápida (`motor.py`). Las pruebas por propiedades comparan las dos con miles de historias al azar.
4. Las pruebas se validan rompiendo el motor a propósito (`scripts/mutaciones.py`).

## Consecuencias

- Repetir un lote o cambiar el orden no cambia el resultado: está probado, no supuesto.
- Las claves con muchísimos eventos (un contador que cambia a diario durante años) necesitarían compactar su bitácora o
  un recálculo por ventanas. Aquí no pasa: la clave más cargada tiene decenas de eventos.
- La historia es una tabla derivada: se puede borrar y reconstruir desde la bitácora en cualquier momento.
