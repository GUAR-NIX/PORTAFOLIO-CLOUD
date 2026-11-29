# ADR-0001. Verificar cada versión contra la historia, no solo el resultado final

**Estado:** aceptada (29 de noviembre de 2026)

## Contexto

Queremos saber si Delta Lake (delta-rs) mantiene sus garantías con muchos escritores a la vez, compactación en paralelo y
procesos que mueren a mitad de un commit. Comprobar solo que «el total del banco sigue en 8.000» no basta: dos
actualizaciones perdidas pueden compensarse y el total cuadrar igual.

## Decisión

1. **Cada operación lleva un identificador** que viaja en los metadatos de su commit (`commitInfo`). Así cada versión de la
   tabla dice qué operación la produjo, sin depender de relojes.
2. **Cada proceso anota la historia** antes y después de cada operación: `ok`, `fallo` (Delta rechazó el commit) o
   `incierto` (cualquier otra cosa, incluida la muerte del proceso). Solo un conflicto declarado cuenta como fallo.
3. **El verificador reconstruye todas las versiones** con viaje en el tiempo y exige que cada una sea exactamente la
   anterior más la transferencia de su commit. Esto prueba que el historial de Delta es equivalente a una ejecución en
   serie en el orden de sus versiones.
4. **Controles positivos:** el verificador se prueba con historias rotas a propósito (una por anomalía) y con una campaña
   que comete el error típico de leer y sobrescribir sin control de conflictos. Si ahí no encuentra nada, el verificador
   no sirve.
5. **El sesgo de escritura se mide aparte**, en rondas sincronizadas, contra PostgreSQL REPEATABLE READ y SERIALIZABLE como
   referencia conocida.

## Consecuencias

- El método se inspira en herramientas como Jepsen y Elle, pero solo cubre un modelo sencillo (registro por cuenta y
  orden total de versiones). No detecta todas las anomalías posibles.
- Leer miles de versiones cuesta minutos; por eso las campañas duran 5 minutos y no horas.
- Todo corre en un sistema de archivos local. En S3 u otros almacenes, el commit depende de escrituras condicionales o de un
  bloqueo externo, y habría que repetir las pruebas allí.
