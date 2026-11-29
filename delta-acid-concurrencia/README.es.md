🇪🇸 **Español** · 🇺🇸 [English](README.md)

# ACID de Delta Lake bajo fuego · escritores concurrentes, procesos que mueren y un verificador versión por versión

[![CI](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/delta-acid-concurrencia.yml/badge.svg)](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/actions/workflows/delta-acid-concurrencia.yml)

¿Una tabla de lakehouse cumple lo que promete cuando muchos procesos escriben a la vez, la compactación corre en
paralelo y los procesos mueren a mitad de un commit? Este proyecto lo comprueba con **Delta Lake (delta-rs 1.7.0)** y un
arnés de pruebas en la línea de Jepsen: cada operación queda anotada, su identificador viaja en los metadatos del commit y
un verificador **reconstruye cada versión de la tabla desde el registro de transacciones** y exige que sea exactamente la
anterior más su operación.

| | |
|---|---|
| **Campañas** | 3 de 5 minutos: 6 escritores del banco, 2 de altas, 1 lector y 2 compactadores; **un proceso matado cada ~2 s (434 muertes)** |
| **Verificado** | **21.466 versiones** una a una, 20.871 transacciones confirmadas, 6.939 lecturas y 361 compactaciones en paralelo con los escritores |
| **Resultado** | **0 anomalías**: ninguna actualización perdida, nada aplicado dos veces, ningún rechazo que sí se aplicó, ninguna lectura incoherente |
| **Resultados inciertos** | 258 transferencias cuyo proceso murió a mitad: 171 quedaron aplicadas y 87 no; nunca a medias ni dos veces |
| **Control positivo** | Leer y luego sobrescribir sin control de conflictos: el verificador encontró **938 actualizaciones perdidas** en 60 s |
| **Sesgo de escritura** | Delta rompe una regla entre filas en **199 de 200** rondas, como PostgreSQL REPEATABLE READ (200/200). Materializando el conflicto: **0 de 200**, como PostgreSQL SERIALIZABLE |
| **Pruebas** | 17, con una por cada tipo de anomalía y procesos reales que se matan al azar |
| **Alcance** | Un portátil (Ryzen 9 9955HX, Windows 11), sistema de archivos local y otra carga pesada usando la CPU a la vez. No es S3 |

![Rendimiento y rechazos según el número de escritores](reports/img/contencion.es.png)

El tablero interactivo está en `reports/tablero.html`: descárgalo y ábrelo en el navegador (español e inglés).

## Cómo funciona

```mermaid
flowchart LR
  subgraph procesos [Procesos concurrentes]
    E[6 escritores: transferencias] --> B[(Delta: banco)]
    A[2 escritores: altas] --> C[(Delta: conjunto)]
    K[2 compactadores] --> B
    K --> C
    L[lector] --> B
  end
  M[asesino: mata uno cada ~2 s] -.-> procesos
  procesos -->|historial JSONL| H[historias]
  B -->|_delta_log| V{verificador}
  C -->|_delta_log| V
  H --> V
```

| Archivo | Qué hace |
|---|---|
| [`cargas.py`](src/acid/cargas.py) | Los procesos: transferencias, altas, lecturas y compactación; anotan `invocar` y luego `ok`, `fallo` o `incierto` |
| [`campana.py`](src/acid/campana.py) | Lanza los procesos, mata uno al azar y lo relanza, y verifica al final |
| [`comprobar.py`](src/acid/comprobar.py) | Reconstruye cada versión desde el registro y la compara con la historia |
| [`sesgo.py`](src/acid/sesgo.py) | Rondas sincronizadas de sesgo de escritura en Delta y PostgreSQL |
| [`experimentos.py`](scripts/experimentos.py) | La batería completa que produce `reports/` |

## Qué comprueba el verificador

Cada transferencia mueve una cantidad entre dos cuentas. Delta ordena los commits en versiones. Si el historial es
equivalente a ejecutar las transferencias en serie en ese orden, cada versión tiene que ser **exactamente** la anterior
más su transferencia. Mirar solo el total del banco no basta: dos errores pueden compensarse.

| Anomalía | Qué significa |
|---|---|
| `actualizacion_perdida` | Una versión no es la anterior más su transferencia: alguien escribió sobre datos viejos |
| `aplicada_dos_veces` | Dos versiones llevan la misma operación |
| `confirmada_y_perdida` | Delta dijo que sí y la operación no está |
| `rechazada_pero_aplicada` | Delta dijo que no y la operación sí está |
| `lectura_inconsistente` | Un lector vio algo distinto de la versión que dice haber leído |
| `compactacion_cambio_datos` | Compactar cambió el contenido |

Solo un conflicto declarado por Delta cuenta como «fallo». Todo lo demás (un proceso muerto, un error de E/S) es
«incierto»: puede estar aplicado o no, pero como mucho una vez. Además, 60 versiones por campaña se leen también con el
lector de delta-rs para contrastar los dos caminos. Decisión completa: [ADR-0001](docs/adr/0001-verificar-cada-version.md).

**¿Y si el verificador no detecta nada porque está mal hecho?** Por eso hay controles positivos: una prueba por cada
anomalía con una historia rota a propósito, y una campaña que comete el error clásico (leer, esperar y sobrescribir sin
control de conflictos). Ahí encontró 938 actualizaciones perdidas.

## Resultados

| Campaña (5 min, muertes cada ~2 s) | Confirmadas | Rechazadas | Inciertas | Versiones | Anomalías |
|---|---|---|---|---|---|
| Transferencia relativa (`saldo + d`), 8 particiones | 4.096 | 2.457 | 82 | 4.147 | **0** |
| Leer y escribir el valor final, 8 particiones | 4.578 | 2.428 | 85 | 4.642 | **0** |
| Transferencia relativa, un solo archivo | 4.302 | 7.003 | 91 | 4.358 | **0** |
| Control: sobrescribir con una lectura vieja (60 s, sin muertes) | 1.617 | 880 | 0 | 1.617 | **1.818** (esperado) |

Además, la tabla de altas (solo añade filas) recibió 7.895 altas confirmadas y 361 compactaciones en paralelo, sin
ninguna fila perdida ni duplicada. Las altas nunca chocan entre sí: 0 rechazos.

### Sesgo de escritura

Regla: la suma de dos cuentas no puede quedar negativa. Empiezan con 50 y 50; dos procesos leen a la vez y cada uno
retira 60 de **su** cuenta.

| Variante | Rondas que rompen la regla |
|---|---|
| Delta, MERGE solo sobre la propia cuenta | **199 de 200** (1 ronda con un error de E/S de Windows) |
| Delta, el MERGE reescribe también la otra cuenta (+0) | **0 de 200** (199 rechazos) |
| PostgreSQL REPEATABLE READ | **200 de 200** |
| PostgreSQL SERIALIZABLE | **0 de 200** |

Delta solo detecta conflictos con lo que **la propia operación** lee y escribe. Una lectura hecha por la aplicación no
cuenta. Es aislamiento por instantánea, no serializable: para reglas entre filas hay que materializar el conflicto.

## Hallazgos

1. **El aislamiento de Delta aguantó** todas las muertes provocadas, y su detección de conflictos es conservadora. Con un
   solo archivo, ningún reintento llegó a confirmarse: se rechazó el 62 % de los intentos.
2. **El rendimiento no crece con los escritores.** Con 8 particiones, el máximo fue 28,5 transferencias/s con 8
   escritores. Con un archivo, 21,3/s con 4, y cayó a 9,5/s con 16 (93 % rechazado).
3. **Los commits rechazados o interrumpidos dejan Parquet huérfanos:** 16.817 archivos (11 MB) en las tablas del banco.
   Un `VACUUM` de prueba con la retención por defecto (7 días) no borró ninguno; con retención cero también borraría
   archivos que el viaje en el tiempo todavía necesita.
4. **En Windows,** 10 operaciones terminaron con un error genérico de archivos (`os error 5`, dos escritores disputando el
   mismo archivo del registro). Ninguna quedó aplicada, pero el cliente no puede saberlo sin comprobar.
5. **El arnés tenía un fallo y el verificador lo cazó.** En la primera batería salieron anomalías en las tres campañas con
   muertes. Todas venían de procesos con el mismo PID: Windows reutiliza los PID, y un proceso relanzado repitió los
   identificadores de uno muerto. Ahora llevan una parte aleatoria, y un identificador repetido detiene la verificación
   (hay una prueba). Repetida la batería: 0 anomalías.

## Límites

- Sistema de archivos local en Windows. En S3 el commit depende de escrituras condicionales o de un bloqueo externo:
  habría que repetirlo allí.
- Un solo motor (delta-rs desde Python). Spark u otros clientes de Delta tienen su propio código de commit.
- El verificador cubre un modelo sencillo (saldo por cuenta y orden total de versiones). No es Elle ni detecta todas las
  anomalías posibles.
- El rendimiento se midió con otra carga pesada usando la CPU a la vez: sirve para comparar variantes entre sí, no como
  capacidad.
- 15 minutos de campañas con fallos. Más tiempo o más tipos de fallo (disco lleno, reloj) podrían encontrar otras cosas.

## Cómo reproducir

```bash
pip install -r requirements-dev.txt
pytest                                   # ~2 min; la comparación con PostgreSQL pide PGHOST...
python scripts/experimentos.py --minutos 5
python scripts/informe.py
```

Detalle, opciones y qué significa cada anomalía: [guía paso a paso](docs/GUIA_PASO_A_PASO.md).

Evidencia: [campañas](reports/campanas.json) · [contención](reports/contencion.json) · [sesgo](reports/sesgo.json) ·
[entorno](reports/entorno.json).

## Licencia

Código bajo licencia [MIT](LICENSE). Los datos son sintéticos.
