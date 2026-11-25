# Guía paso a paso

Hace falta Python 3.11 o posterior y **PostgreSQL 16 o posterior** instalado (solo sus programas: no se toca ningún
servidor que ya tengas). El experimento crea su propio PostgreSQL en `data/pg`, en el puerto 55497, y lo apaga al final.

## 1. Preparar el entorno

```bash
cd cdc-wikipedia-delta
python -m venv .venv
.venv/Scripts/activate        # Linux o macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
```

## 2. Pruebas sin base de datos

```bash
pytest
```

Las de integración se saltan solas.

## 3. Pruebas de integración

Con Docker:

```bash
docker run -d --name cdc-pg -p 5432:5432 -e POSTGRES_USER=cdc -e POSTGRES_PASSWORD=solo-local -e POSTGRES_DB=prueba postgres:18 -c wal_level=logical
```

Define `CDC_PRUEBAS=1`, `PGHOST=localhost`, `PGUSER=cdc`, `PGPASSWORD=solo-local`, `PGDATABASE=prueba` y ejecuta:

```bash
pytest tests/test_integracion.py
```

**Usa solo una base desechable:** las pruebas borran los esquemas `wiki` y `control` y las ranuras de replicación.

## 4. Captura en vivo

Windows:

```powershell
python scripts/experimento.py --pg-bin "C:\Program Files\PostgreSQL\18\bin" --minutos 10
```

Linux: `--pg-bin /usr/lib/postgresql/18/bin`. Borra y recrea `data/`. Al terminar imprime la verificación y `CORRECTO` o
`FALLÓ` (código de salida 0 o 1). Cada captura da cifras distintas: los datos son los de ese momento.

## 5. Informe y tablero

```bash
python scripts/informe.py
```

Abre `reports/tablero.html` en el navegador: no necesita internet ni servidor.

## 6. Consultar el lago

```python
import duckdb
from deltalake import DeltaTable

pagina = DeltaTable("data/lago/plata/pagina").to_pyarrow_dataset()
print(duckdb.sql("select wiki, count(*) from pagina group by 1 order by 2 desc limit 5"))

ayer = DeltaTable("data/lago/plata/pagina")
ayer.load_as_version(50)      # viaje en el tiempo: la tabla como estaba en la versión 50
```

## Qué mirar si algo falla

| Síntoma | Causa y arreglo |
|---|---|
| `PostgreSQL no arrancó` | El puerto 55497 está ocupado, o `--pg-bin` no apunta a la carpeta `bin` |
| `ranura ocupada` | Otro consumidor sigue vivo: solo puede haber uno por ranura |
| `TRUNCATE en el origen` | Es intencionado: borra la carpeta del lago y deja que rehaga la copia inicial |
| El verificador da diferencias | No debería: guarda `data/` y mira `consumidor.log` |
