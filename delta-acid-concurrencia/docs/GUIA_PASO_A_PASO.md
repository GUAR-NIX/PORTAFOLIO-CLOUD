# Guía paso a paso

Hace falta Python 3.11 o posterior. PostgreSQL es opcional: solo para comparar el sesgo de escritura.

## 1. Entorno

```bash
cd delta-acid-concurrencia
python -m venv .venv
.venv/Scripts/activate        # Linux o macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
```

## 2. Pruebas (unos 2 minutos)

```bash
pytest
```

Incluyen campañas cortas con procesos que se matan. La comparación con PostgreSQL se salta si no defines `PGHOST`,
`PGUSER`, `PGPASSWORD` y `PGDATABASE` de una base **desechable** (crea y borra el esquema `sesgo`). Con Docker:

```bash
docker run -d --name acid-pg -p 5432:5432 -e POSTGRES_USER=acid -e POSTGRES_PASSWORD=solo-local -e POSTGRES_DB=prueba postgres:18
```

## 3. Una campaña suelta

```bash
cd src
python -m acid.campana --nombre prueba --datos ../data --segundos 60 --escritores 6 --matar-cada 2
```

| Opción | Qué cambia |
|---|---|
| `--modo relativo` | Delta calcula el saldo nuevo (`saldo + d`) dentro del MERGE |
| `--modo absoluto` | La aplicación lee, calcula y escribe el valor final sobre la misma instantánea |
| `--modo lectura_vieja` | Control positivo: sobrescribe con una lectura vieja; **debe** fallar la verificación |
| `--sin-particiones` | Toda la tabla en un archivo: más conflictos |
| `--matar-cada N` | Mata un proceso al azar cada ~N segundos y lo vuelve a lanzar |

El resultado queda en `data/prueba/resultado.json`; el código de salida es 0 si no hubo anomalías.

## 4. La batería completa (unos 30 minutos)

```bash
python scripts/experimentos.py --minutos 5
python scripts/informe.py
```

Escribe `reports/*.json`, las figuras y `reports/tablero.html` (ábrelo en el navegador, sin servidor).

## 5. Sesgo de escritura

```bash
cd src
python -m acid.sesgo --variante delta delta_materializado --rondas 200
```

## Qué significa cada anomalía

| Anomalía | Qué pasó |
|---|---|
| `actualizacion_perdida` | Una versión no es la anterior más su transferencia: alguien escribió sobre datos viejos |
| `total_alterado` | Un commit cambió la suma de todas las cuentas |
| `confirmada_y_perdida` | Delta dijo que sí y la operación no está en ninguna versión |
| `rechazada_pero_aplicada` | Delta dijo que no y la operación sí está |
| `aplicada_dos_veces` | Dos versiones llevan la misma operación |
| `commit_sin_operacion` | Hay una versión que nadie pidió |
| `lectura_inconsistente` | Un lector vio algo distinto de la versión que dice haber leído |
| `compactacion_cambio_datos` | Compactar cambió el contenido |
