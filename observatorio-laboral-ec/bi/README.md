🇺🇸 **English** · 🇪🇸 [Español](README.es.md)

# BI · Power BI and Looker Studio

Both dashboards read from **`marts.bi_mercado_laboral`** (a view with readable labels) and from
**`marts.indicadores_nacionales`**, on Neon, with a **read-only user** (`bi_lector`).

## Golden rule: populations, not rates
The view carries **expanded populations** (sum of the expansion factor). Rates are always computed as **sum ÷ sum** inside
the tool. Rates are never averaged: averaging province or month rates gives a wrong result.

## Representativeness (important)
The monthly ENEMDU survey is representative **at the national level**. By province, a single month has very few respondents
(Morona Santiago: 297 in May 2026), so **provincial figures are computed over a rolling 12 months** (about 6,000 respondents
per province) and the dashboard says so. For sex and area (urban/rural) one month is enough.

## DAX measures (Power BI)

Table `bi_mercado_laboral` (imported from PostgreSQL). Measure names are in Spanish, as in the report:

> The base measures are called `Total PEA`, `Total PET`, etc.: Power BI does not allow a measure to have the same name as a
> column (`pea`, `pet`…), case-insensitively. PEA = labor force, PET = working-age population.

```dax
Total PEA = SUM ( bi_mercado_laboral[pea] )
Total PET = SUM ( bi_mercado_laboral[pet] )
Total empleo = SUM ( bi_mercado_laboral[empleo] )
Total encuestados = SUM ( bi_mercado_laboral[encuestados] )

Tasa de participación global = DIVIDE ( [Total PEA], [Total PET] )
Tasa de empleo adecuado = DIVIDE ( SUM ( bi_mercado_laboral[empleo_adecuado] ), [Total PEA] )
Tasa de subempleo = DIVIDE ( SUM ( bi_mercado_laboral[subempleo] ), [Total PEA] )
Tasa de desempleo = DIVIDE ( SUM ( bi_mercado_laboral[desempleo] ), [Total PEA] )
Tasa de informalidad = DIVIDE ( SUM ( bi_mercado_laboral[empleo_informal] ), [Total empleo] )
Ingreso laboral medio = DIVIDE ( SUM ( bi_mercado_laboral[ingreso_laboral_total] ),
                                 SUM ( bi_mercado_laboral[empleo_con_ingreso] ) )

-- Latest-month cards (same pattern for participation, adequate employment, underemployment and informality)
Desempleo último mes =
    VAR fin = [Último periodo]
    RETURN CALCULATE ( [Tasa de desempleo], bi_mercado_laboral[fecha] = fin )

-- Latest month with data and year-over-year change (percentage points)
Último periodo = MAX ( bi_mercado_laboral[fecha] )
Desempleo hace un año =
    VAR fin = [Último periodo]
    RETURN CALCULATE ( [Tasa de desempleo], bi_mercado_laboral[fecha] = EDATE ( fin, -12 ) )
Variación interanual desempleo (pp) = ( [Desempleo último mes] - [Desempleo hace un año] ) * 100

-- Provinces: rolling total of the last 12 months (representativeness)
Informalidad 12 meses =
    VAR fin = [Último periodo]
    RETURN CALCULATE ( [Tasa de informalidad],
        bi_mercado_laboral[fecha] > EDATE ( fin, -12 ), bi_mercado_laboral[fecha] <= fin )
Desempleo 12 meses =
    VAR fin = [Último periodo]
    RETURN CALCULATE ( [Tasa de desempleo],
        bi_mercado_laboral[fecha] > EDATE ( fin, -12 ), bi_mercado_laboral[fecha] <= fin )
-- Same for "Ingreso medio 12 meses" (over [Ingreso laboral medio]) and "Encuestados 12 meses" (over [Total encuestados])
```

Format: rates as **Percentage with 1 decimal** (as INEC publishes them); income as **Currency, 0 decimals**.

## Built report: `observatorio_laboral.pbix`

The `.pbix` (7.3 MB) is not stored in Git: **[download it from the `artifacts-v1` release](https://github.com/GUAR-NIX/PORTAFOLIO-CLOUD/releases/download/artifacts-v1/observatorio-laboral-ec__bi__observatorio_laboral.pbix)**
(or with `python scripts/artifacts.py fetch --project observatorio-laboral-ec` from the repository root, which checks its
SHA-256) and open it with Power BI Desktop (free). On refresh it asks for the `bi_lector` password: the file **stores no
passwords**. It is also exported to [`observatorio_laboral.pdf`](observatorio_laboral.pdf).

| Page | Visuals |
|---|---|
| **1 · Summary** | 5 cards for the latest month (participation, adequate employment, underemployment, unemployment, informality); lines for unemployment, underemployment and adequate employment from January 2023 to the latest month |
| **2 · Gaps** | Columns by sex and by area (unemployment, adequate employment, informality for the latest month); average income over the last 12 months by education level and sex |
| **3 · Territory** | Bars by province with informality and unemployment **over a rolling 12 months**; a table with accumulated respondents (from 2,979 in Galápagos to 46,189 in Pichincha); representativeness warning in the title |
| **4 · Quality** | Monthly table of `indicadores_nacionales`; respondents per month; a note on the test against INEC's official figures and the dbt tests of the weekly pipeline |

![Summary](capturas/1_resumen.png)
![Gaps](capturas/2_brechas.png)
![Territory](capturas/3_territorio.png)
![Quality](capturas/4_calidad.png)

What the data show (latest cut): national informality of 52.8%, but 83% in Pastaza, Morona Santiago and Napo vs. 27% in
Pichincha; women have more unemployment and less adequate employment than men; and the average income of a man with higher
education (869 USD) is 116 USD above that of a woman with the same level (753 USD).

## Data Studio (formerly Looker Studio) · live public version

**👉 [Open the public dashboard](https://datastudio.google.com/reporting/a932a4c2-ecc6-4148-afd1-df75157ebdb0)** (no account
needed; data are read live from Neon). The dashboard itself is in Spanish.

Contents: cards for unemployment, adequate employment, underemployment, informality and participation; a monthly series since
January 2023; filters for period, sex and area; a source and representativeness note.

How it was connected:
- Google's **PostgreSQL** connector → Neon host, port 5432, database `neondb`, user **`bi_lector`** (read-only).
- **SSL enabled** with Neon's public root certificate (*ISRG Root X1*, from Let's Encrypt). Data Studio requires uploading the
  server certificate when SSL is enabled.
- **Custom query** `select … from marts.bi_mercado_laboral`: the connector's table picker only lists the `public` schema, and
  `bi_lector` can only read `marts`.
- Owner's credentials stored in the data source: whoever opens the link sees the dashboard, but not the connection details.

Calculated fields (type **Percent**; income in **USD**):

```
Tasa de desempleo            = SUM(desempleo) / SUM(pea)
Tasa de empleo adecuado      = SUM(empleo_adecuado) / SUM(pea)
Tasa de subempleo            = SUM(subempleo) / SUM(pea)
Tasa de informalidad         = SUM(empleo_informal) / SUM(empleo)
Tasa de participacion global = SUM(pea) / SUM(pet)
Ingreso laboral medio        = SUM(ingreso_laboral_total) / SUM(empleo_con_ingreso)
```

- *The date is used as "Year-month"*: with the Date (day) type the time series drew spikes down to zero between months.
- *"Access blocked: Error 400 invalid_scope"* when authorizing Data Studio from an application's embedded browser: Google only
  grants that permission in regular browsers (Chrome, Edge). It was done from Chrome.
