🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# Informality model API

Serves the [Phase 6](../reports/modelo_informalidad/README.md) model. Code: [`src/observatorio/api.py`](../src/observatorio/api.py)
· decisions: [ADR-0007](../docs/adr/ADR-0007-mlops-api-docker.md) (Spanish).

| Route | What it returns |
|---|---|
| `GET /salud` | Health and model version (`lgbm-YYYYMM`, latest month of data) |
| `GET /opciones` | Valid values for each variable |
| `POST /prediccion` | Probability of informality and the 3 factors that raise and lower it the most (SHAP) |
| `GET /docs` | Interactive documentation (Swagger) |

The field names and category values are in Spanish because they mirror the official survey (INEC's ENEMDU).

## Example
```json
POST /prediccion
{"edad": 28, "sexo": "Mujer", "estado_civil": "Soltero(a)",
 "nivel_instruccion": "Educación media/bachillerato", "area": "Urbana", "provincia": "Guayas",
 "rama": "Comercio", "ocupacion": "Trabajadores de servicios y vendedores"}
```
```json
{"probabilidad_informal": 0.4199, "tasa_nacional_referencia": 0.5422,
 "factores_que_suben": [{"variable": "provincia", "valor": "Guayas", "efecto": 0.329},
                        {"variable": "rama", "valor": "Comercio", "efecto": 0.264},
                        {"variable": "sexo", "valor": "Mujer", "efecto": 0.198}],
 "factores_que_bajan": [{"variable": "edad", "valor": "28", "efecto": -0.297},
                        {"variable": "area", "valor": "Urbana", "efecto": -0.133},
                        {"variable": "nivel_instruccion", "valor": "Educación media/bachillerato", "efecto": -0.126}],
 "version_modelo": "lgbm-202605"}
```
The same profile with higher education, working as a teaching professional in Pichincha: **12.4%**. An unknown category (for
example, `"provincia": "Narnia"`) returns **422** with the list of valid values.

## Run
```powershell
# Locally (requires the model: python scripts/entrenar_informalidad.py)
pip install -r requirements-api.txt
$env:PYTHONPATH = "src"; uvicorn observatorio.api:app --reload      # http://127.0.0.1:8000/docs

# With Docker (from observatorio-laboral-ec/)
docker build -f api/Dockerfile -t observatorio-api .
docker run -p 8000:8000 observatorio-api
```
The image is built and tested on every change to the model or the API by the
[`observatorio-laboral-ec-modelo.yml`](../../.github/workflows/observatorio-laboral-ec-modelo.yml) workflow.
