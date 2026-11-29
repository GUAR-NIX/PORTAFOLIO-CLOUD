# Guía paso a paso

Hace falta Python 3.11 o posterior. No hace falta ninguna base de datos ni Docker: el almacén es DuckDB embebido.

## 1. Entorno

```bash
cd almacen-bitemporal
python -m venv .venv
.venv/Scripts/activate        # Linux o macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
```

## 2. Pruebas

```bash
pytest                                   # 400 historias al azar por propiedad (~6 min)
HYPOTHESIS_PROFILE=ci pytest             # 120 por propiedad, como en CI
```

En Windows (PowerShell): `$env:HYPOTHESIS_PROFILE='ci'; pytest`. Si una propiedad falla, Hypothesis muestra la historia
más pequeña que la rompe.

## 3. Usar el almacén

```python
import pyarrow as pa
from bitemporal.motor import ESQUEMA_EVENTOS, Almacen

alm = Almacen()                          # o Almacen("almacen.duckdb") para guardarlo en disco
alm.cargar(pa.Table.from_pylist([
    {"id": "1", "cliente": 7, "atributo": "deuda", "valor": "100", "vd": 0, "llegada": 5, "tipo": "afirma"},
    {"id": "2", "cliente": 7, "atributo": "deuda", "valor": "130", "vd": 0, "llegada": 40, "tipo": "afirma"},
], schema=ESQUEMA_EVENTOS))
alm.valor_en(7, "deuda", valido=10, sistema=20)   # '100': lo que se sabía en el instante 20
alm.valor_en(7, "deuda", valido=10, sistema=50)   # '130': tras la corrección
```

## 4. La batería completa (~20 minutos)

```bash
python scripts/experimentos.py           # reports/fuga.json, escala.json, entorno.json
python scripts/mutaciones.py             # reports/mutaciones.json (~10 minutos)
python scripts/informe.py                # figuras y reports/tablero.html
```

## Glosario

| Término | Significado |
|---|---|
| Tiempo válido (`vd`, `vh`) | Cuándo fue cierto algo en el mundo |
| Tiempo del sistema (`sd`, `sh`) | Cuándo lo supo el almacén |
| Corrección | Un evento nuevo para el mismo instante válido: reemplaza al anterior desde que llega |
| Anulación | Retira una afirmación; el valor anterior vuelve a regir |
| Escritura retroactiva | Válida en el pasado, conocida hoy (por ejemplo, «moroso desde hace 20 días») |
| Unión point-in-time | Unir cada ejemplo con lo que se sabía en su fecha de corte, ni más ni menos |
